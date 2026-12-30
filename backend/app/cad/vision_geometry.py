"""Deterministic 2D Vision-to-Geometry extractor (CAD-Assistant inspired Sketch Parameterizer).

Uses pure NumPy + SciPy + ContourPy + Pillow (zero fragile external binaries) to:
1. Segment the primary foreground object from tabletop photos while resisting cast shadows.
2. Extract sub-pixel closed outer contour and ALL interior through-holes / cutouts.
3. Align the object to its PCA principal axis, measure exact 2D aspect ratio & bilateral symmetry,
   and emit clean canonical normalized coordinates ([-0.5, 0.5]) for outer silhouette & holes.
4. Compute objective Silhouette IoU & projected hole-count comparison against rendered CAD views.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Optional

import numpy as np
from PIL import Image, ImageDraw
from scipy import ndimage


@dataclass
class DetectedHole2D:
    index: int
    shape_type: str  # "circle" | "slot" | "rounded_rect" | "freeform"
    center_norm: list[float]  # [nx, ny] normalized by major_length (major axis = Y in [-0.5, 0.5])
    size_norm: list[float]    # [nw, nh] normalized by major_length
    area_ratio: float         # hole_area / outer_filled_area
    circularity: float
    polygon_norm: list[list[float]]  # simplified closed polygon in canonical coords


@dataclass
class VisionGeometry2D:
    ok: bool
    confidence: float  # 0.0 ~ 1.0
    is_clean_isolated_object: bool
    aspect_ratio_lw: float  # major_length / minor_width (>= 1.0)
    principal_angle_deg: float
    bilateral_symmetry_iou: float
    is_bilaterally_symmetric: bool
    foreground_area_fraction: float
    border_touch_fraction: float
    outer_contour_norm: list[list[float]] = field(default_factory=list)
    symmetric_half_profile_norm: list[list[float]] = field(default_factory=list)  # [(half_w, y)] for x>=0
    holes: list[DetectedHole2D] = field(default_factory=list)
    mask_canonical: Optional[np.ndarray] = field(default=None, repr=False)
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "confidence": round(self.confidence, 3),
            "is_clean_isolated_object": self.is_clean_isolated_object,
            "aspect_ratio_lw": round(self.aspect_ratio_lw, 3),
            "principal_angle_deg": round(self.principal_angle_deg, 1),
            "bilateral_symmetry_iou": round(self.bilateral_symmetry_iou, 3),
            "is_bilaterally_symmetric": self.is_bilaterally_symmetric,
            "foreground_area_fraction": round(self.foreground_area_fraction, 3),
            "border_touch_fraction": round(self.border_touch_fraction, 3),
            "detected_hole_count": len(self.holes),
            "holes": [asdict(h) for h in self.holes],
            "outer_contour_norm": self.outer_contour_norm,
            "symmetric_half_profile_norm": self.symmetric_half_profile_norm,
            "notes": self.notes,
        }

    def format_for_prompt(
        self,
        target_major_mm: Optional[float] = None,
        *,
        include_2d_contours: bool = False,
    ) -> str:
        """Render concise, quantitative 2D geometric measurements.
        CRITICAL: Raw 2D contour/hole vertex arrays are ONLY emitted when `include_2d_contours=True`
        (i.e. confirmed top-down planar_2p5d parts) so perspective silhouettes NEVER pollute 3D shells/stands!
        """
        if not self.ok or self.confidence < 0.35:
            return (
                "（2D 视觉几何提取置信度较低——背景较复杂或物体贴边，请主要结合照片语义与三维常识建模，"
                "不要直接拉伸照片外轮廓。）"
            )

        lines = [
            f"- 前景分割置信度: {self.confidence:.2f}（干净桌面主体: {'是' if self.is_clean_isolated_object else '否'}）",
            f"- 实测 2D 主轴长宽比 (L/W): **{self.aspect_ratio_lw:.2f}**（拍照倾角约 {self.principal_angle_deg:.1f}°）",
            f"- 左右对称度 (Symmetry IoU): **{self.bilateral_symmetry_iou:.2f}**"
            + ("（高度左右对称，请严格保持左右对称建模！）" if self.is_bilaterally_symmetric else ""),
            f"- **自动检测到的内部贯通孔/镂空数量: {len(self.holes)} 个**",
        ]
        scale = float(target_major_mm) if (target_major_mm and target_major_mm > 1.0) else None

        if include_2d_contours:
            for h in self.holes:
                cx, cy = h.center_norm
                hw, hh = h.size_norm
                if scale:
                    pos_str = f"中心≈({cx*scale:.1f}, {cy*scale:.1f})mm, 尺寸≈{hw*scale:.1f}×{hh*scale:.1f}mm"
                else:
                    pos_str = f"归一化中心=({cx:+.3f}, {cy:+.3f}), 归一化尺寸={hw:.3f}×{hh:.3f}（相对总长 L=1.0）"
                lines.append(
                    f"  * 孔 #{h.index} [{h.shape_type}]: {pos_str}, 面积占比={h.area_ratio*100:.1f}%, 圆度={h.circularity:.2f}"
                )
                if h.shape_type in ("freeform", "rounded_rect", "slot") and h.polygon_norm:
                    pts_disp = (
                        [[round(px * scale, 1), round(py * scale, 1)] for px, py in h.polygon_norm]
                        if scale
                        else h.polygon_norm
                    )
                    unit = "mm" if scale else "归一化(×L)"
                    lines.append(f"    内孔轮廓点({unit}): {pts_disp}")

            if self.is_clean_isolated_object and self.symmetric_half_profile_norm and self.is_bilaterally_symmetric:
                if scale:
                    prof = [[round(w * scale, 1), round(y * scale, 1)] for w, y in self.symmetric_half_profile_norm]
                    lines.append(
                        f"- **俯拍 2.5D 扁平件实测对称半宽轮廓 [(半宽x, 位置y) 单位mm, 共{len(prof)}点]**：\n  {prof}"
                    )
                else:
                    lines.append(
                        f"- **俯拍 2.5D 扁平件实测对称归一化半宽轮廓 [(half_w, y) 乘以总长L即可得mm]**：\n"
                        f"  {self.symmetric_half_profile_norm}"
                    )
            elif self.is_clean_isolated_object and self.outer_contour_norm:
                if scale:
                    pts = [[round(x * scale, 1), round(y * scale, 1)] for x, y in self.outer_contour_norm]
                    lines.append(f"- **俯拍 2.5D 扁平件实测闭合外轮廓点 (mm, 共{len(pts)}点)**：\n  {pts}")
                else:
                    lines.append(
                        f"- **俯拍 2.5D 扁平件实测归一化闭合外轮廓点 (×总长L)**：\n  {self.outer_contour_norm}"
                    )
        else:
            lines.append(
                "- 【三维透视隔离模式】当前为三维斜拍/曲面/装配体，已自动屏蔽 2D 透视像素轮廓点，"
                "严禁把斜拍投影当成顶面轮廓或把透视高低差当成不对称孔位！请严格按三维局部坐标系与工业对称常识建模。"
            )

        if self.notes and include_2d_contours:
            lines.append("- 几何工具提示: " + "；".join(self.notes))
        return "\n".join(lines)


def _rdp(points: np.ndarray, epsilon: float) -> np.ndarray:
    """Ramer-Douglas-Peucker polyline simplification."""
    if len(points) < 3:
        return points
    start, end = points[0], points[-1]
    vec = end - start
    norm = float(np.hypot(vec[0], vec[1]))
    if norm < 1e-9:
        dists = np.hypot(points[:, 0] - start[0], points[:, 1] - start[1])
    else:
        dists = np.abs(vec[0] * (start[1] - points[:, 1]) - (start[0] - points[:, 0]) * vec[1]) / norm
    idx = int(np.argmax(dists))
    if dists[idx] > epsilon:
        left = _rdp(points[: idx + 1], epsilon)
        right = _rdp(points[idx:], epsilon)
        return np.vstack([left[:-1], right])
    return np.vstack([start, end])


def _simplify_closed_contour(pts: np.ndarray, target_max_pts: int = 24, min_pts: int = 8) -> np.ndarray:
    """Simplify a closed 2D contour while preserving key shape corners and curvatures."""
    if len(pts) <= min_pts:
        return pts
    # Remove duplicate closing point if present
    if np.hypot(*(pts[0] - pts[-1])) < 1e-6:
        pts = pts[:-1]
    if len(pts) <= min_pts:
        return pts

    # Split at the two farthest points so RDP works cleanly on closed loops
    p0 = pts[0]
    d0 = np.hypot(pts[:, 0] - p0[0], pts[:, 1] - p0[1])
    i1 = int(np.argmax(d0))
    d1 = np.hypot(pts[:, 0] - pts[i1, 0], pts[:, 1] - pts[i1, 1])
    i2 = int(np.argmax(d1))
    a, b = (i1, i2) if i1 < i2 else (i2, i1)
    arc1 = pts[a : b + 1]
    arc2 = np.vstack([pts[b:], pts[: a + 1]])

    span = float(max(np.ptp(pts[:, 0]), np.ptp(pts[:, 1]), 1e-4))
    eps = span * 0.008
    for _ in range(12):
        s1 = _rdp(arc1, eps)
        s2 = _rdp(arc2, eps)
        merged = np.vstack([s1[:-1], s2[:-1]])
        if len(merged) <= target_max_pts:
            break
        eps *= 1.35

    if len(merged) < min_pts:
        # Uniform arc-length resample as fallback
        merged = _resample_closed_contour(pts, min_pts)
    return merged


def _resample_closed_contour(pts: np.ndarray, n_samples: int) -> np.ndarray:
    closed = np.vstack([pts, pts[0]])
    seg = np.hypot(np.diff(closed[:, 0]), np.diff(closed[:, 1]))
    cum = np.concatenate([[0.0], np.cumsum(seg)])
    total = float(cum[-1])
    if total < 1e-6:
        return pts[:n_samples]
    targets = np.linspace(0.0, total, n_samples, endpoint=False)
    xs = np.interp(targets, cum, closed[:, 0])
    ys = np.interp(targets, cum, closed[:, 1])
    return np.column_stack([xs, ys])


def _extract_longest_contour(mask: np.ndarray) -> Optional[np.ndarray]:
    """Extract sub-pixel closed contour (x, y) of a binary mask via contourpy."""
    import contourpy

    padded = np.pad(mask.astype(np.float32), 1, mode="constant", constant_values=0.0)
    cg = contourpy.contour_generator(z=padded)
    lines = cg.lines(0.5)
    if not lines:
        return None
    best = max(lines, key=lambda arr: len(arr))
    # Remove padding offset; contourpy returns (x=col, y=row)
    pts = np.asarray(best, dtype=np.float64) - 1.0
    if len(pts) < 4:
        return None
    return pts


def _segment_tabletop_foreground(rgb: np.ndarray) -> tuple[np.ndarray, np.ndarray, float, float, float]:
    """
    Dual-regime foreground object segmentation with cast-shadow resistance & hole preservation:
    - Regime A (Clean / Studio / White Product Backgrounds, e.g. RealCADBench):
      Border-flood-fill connected background model + Sobel edge boundary preservation so white/metallic
      highlights on the object interior are NEVER eaten while outer studio background is cleanly removed.
    - Regime B (In-the-Wild Tabletop / Cluttered Backgrounds):
      Border RGB/chromaticity/luminance MAD thresholding + shadow suppression + centered component selection.
    Returns `(fg_mask_with_holes, filled_mask, confidence, border_touch_fraction, fg_chroma_median)`.
    """
    h, w, _ = rgb.shape
    f = rgb.astype(np.float32)

    # Border background statistics (outer 6% strips)
    m_h = max(6, int(h * 0.06))
    m_w = max(6, int(w * 0.06))
    border = np.concatenate(
        [
            f[:m_h, :, :].reshape(-1, 3),
            f[-m_h:, :, :].reshape(-1, 3),
            f[:, :m_w, :].reshape(-1, 3),
            f[:, -m_w:, :].reshape(-1, 3),
        ],
        axis=0,
    )
    bg_rgb = np.median(border, axis=0)
    bg_rgb_mad = float(np.median(np.linalg.norm(border - bg_rgb, axis=1))) + 1.0
    bg_luma = float(0.299 * bg_rgb[0] + 0.587 * bg_rgb[1] + 0.114 * bg_rgb[2])

    bg_sum = float(bg_rgb.sum()) + 1.0
    bg_chroma = bg_rgb / bg_sum
    border_chroma = border / (border.sum(axis=1, keepdims=True) + 1.0)
    bg_chroma_mad = float(np.median(np.linalg.norm(border_chroma - bg_chroma, axis=1)) * 255.0) + 0.5

    # Per-pixel color, chromaticity, luminance, and Sobel gradient magnitude
    rgb_dist = np.linalg.norm(f - bg_rgb, axis=2)
    pix_luma = 0.299 * f[:, :, 0] + 0.587 * f[:, :, 1] + 0.114 * f[:, :, 2]
    pix_chroma = f / (f.sum(axis=2, keepdims=True) + 1.0)
    chroma_dist = np.linalg.norm(pix_chroma - bg_chroma, axis=2) * 255.0

    # Regime A: Uniform studio / white / light-box background (very low border MAD)
    is_uniform_studio_bg = bg_rgb_mad <= 6.5 and bg_chroma_mad <= 3.5
    if is_uniform_studio_bg:
        # Tight color threshold + Sobel boundary barrier for crisp studio photos (preserves light silver/white parts!)
        gx = ndimage.sobel(pix_luma, axis=1)
        gy = ndimage.sobel(pix_luma, axis=0)
        grad_mag = np.hypot(gx, gy)
        bg_tol = max(14.0, bg_rgb_mad * 4.5 + 8.0)
        # Pixels clearly matching background color with low edge gradient
        bg_candidate = (rgb_dist <= bg_tol) & (chroma_dist <= max(8.0, bg_chroma_mad * 4.0 + 4.0)) & (grad_mag < 26.0)
        # Flood-fill outer background ONLY from image border so white interior surfaces stay foreground,
        # while pure-background interior holes are handled separately below!
        border_seed = np.zeros((h, w), dtype=bool)
        border_seed[0, :] = True
        border_seed[-1, :] = True
        border_seed[:, 0] = True
        border_seed[:, -1] = True
        outer_bg = ndimage.binary_propagation(border_seed & bg_candidate, mask=bg_candidate)
        raw_fg = ~outer_bg
        # Re-open genuine interior through-holes whose pixels strictly match uniform studio background
        strict_bg_hole = (rgb_dist <= max(10.0, bg_rgb_mad * 3.0 + 5.0)) & (grad_mag < 16.0)
        raw_fg = raw_fg & (~strict_bg_hole)
        raw_fg = ndimage.binary_opening(raw_fg, structure=np.ones((2, 2)))
        raw_fg = ndimage.binary_closing(raw_fg, structure=np.ones((3, 3)))
    else:
        # Regime B: In-the-wild tabletop / textured background with cast shadow suppression
        chroma_thr = max(16.0, min(30.0, bg_chroma_mad * 5.5 + 8.0))
        neutral_rgb_thr = max(62.0, min(102.0, bg_rgb_mad * 4.8 + 34.0))
        dark_thr = max(64.0, min(102.0, bg_luma * 0.46))

        raw_fg = (chroma_dist > chroma_thr) | (rgb_dist > neutral_rgb_thr) | ((bg_luma - pix_luma) > dark_thr)

        # Mild cleanup: open with 3x3 to sever 1-2px desk-wall seam bridges while keeping thin slots intact
        raw_fg = ndimage.binary_opening(raw_fg, structure=np.ones((3, 3)))
        raw_fg = ndimage.binary_closing(raw_fg, structure=np.ones((3, 3)))

    # Select best centered connected component (ignoring border-hugging clutter)
    labeled, num_feat = ndimage.label(raw_fg)
    if num_feat == 0:
        empty = np.zeros((h, w), dtype=bool)
        return empty, empty, 0.0, 1.0, 0.0

    cy_img, cx_img = h / 2.0, w / 2.0
    diag = math.hypot(h, w)
    best_label = 0
    best_score = -1.0

    for lbl in range(1, num_feat + 1):
        comp = labeled == lbl
        area = int(comp.sum())
        area_frac = area / float(h * w)
        if area_frac < 0.015:
            continue
        ys, xs = np.where(comp)
        cy, cx = float(ys.mean()), float(xs.mean())
        center_dist = math.hypot(cy - cy_img, cx - cx_img) / (diag * 0.5)
        touches_border = (
            comp[0, :].sum() + comp[-1, :].sum() + comp[:, 0].sum() + comp[:, -1].sum()
        ) / float(2 * (h + w))
        score = area_frac * max(0.15, 1.0 - 0.75 * center_dist) * max(0.1, 1.0 - 3.5 * touches_border)
        if score > best_score:
            best_score = score
            best_label = lbl

    if best_label == 0:
        empty = np.zeros((h, w), dtype=bool)
        return empty, empty, 0.0, 1.0, 0.0

    fg = labeled == best_label
    filled = ndimage.binary_fill_holes(fg)

    # Secondary hole refinement for vivid-color tabletop objects with shadowed small interior holes
    fg_chroma_med = float(np.median(chroma_dist[fg])) if fg.any() else 0.0
    fg_luma_med = float(np.median(pix_luma[fg])) if fg.any() else 128.0
    if (not is_uniform_studio_bg) and fg_chroma_med > 24.0:
        interior = ndimage.binary_erosion(filled, iterations=3)
        dark_shadow_hole = (
            interior
            & (pix_luma < min(fg_luma_med * 0.58, bg_luma * 0.36))
            & (chroma_dist < max(28.0, fg_chroma_med * 0.78))
        )
        if dark_shadow_hole.any():
            hlbl, hn = ndimage.label(dark_shadow_hole)
            filled_area = int(filled.sum())
            for i in range(1, hn + 1):
                hcomp = hlbl == i
                ha = int(hcomp.sum())
                if 0.004 * filled_area <= ha <= 0.08 * filled_area:
                    hys, hxs = np.where(hcomp)
                    bbox_a = (int(hys.max() - hys.min()) + 1) * (int(hxs.max() - hxs.min()) + 1)
                    if ha / max(bbox_a, 1) > 0.45:
                        fg = fg & (~hcomp)

        # Preserve brushed metallic inlays inside chromatic rims vs background cutouts
        holes_init = filled & (~fg)
        desk_rgb_thr = max(25.0, min(38.0, bg_rgb_mad * 2.8 + 10.0))
        metal_inlay_pixels = (
            holes_init
            & (pix_luma >= bg_luma * 0.45)
            & ((rgb_dist > desk_rgb_thr) | (pix_luma < bg_luma * 0.80))
        )
        fg = fg | metal_inlay_pixels
        fg = ndimage.binary_closing(fg, structure=np.ones((3, 3)))

    border_touch = float(
        filled[0, :].sum() + filled[-1, :].sum() + filled[:, 0].sum() + filled[:, -1].sum()
    ) / float(2 * (h + w))

    area_frac = float(filled.sum()) / float(h * w)
    conf = 0.94 if is_uniform_studio_bg else 0.88
    if border_touch > 0.02:
        conf -= min(0.55, border_touch * 3.0)
    if area_frac < 0.03 or area_frac > 0.78:
        conf -= 0.25
    if (not is_uniform_studio_bg) and bg_rgb_mad > 28.0:
        conf -= min(0.35, (bg_rgb_mad - 28.0) / 80.0)
    conf = max(0.05, min(0.98, conf))

    return fg, filled, conf, border_touch, fg_chroma_med


def _rotate_points(pts: np.ndarray, center: np.ndarray, angle_rad: float) -> np.ndarray:
    """Rotate 2D points around `center` by `angle_rad`."""
    c, s = math.cos(angle_rad), math.sin(angle_rad)
    rel = pts - center
    rx = rel[:, 0] * c - rel[:, 1] * s
    ry = rel[:, 0] * s + rel[:, 1] * c
    return np.column_stack([rx, ry])


def extract_2d_visual_geometry(
    image_path: Path,
    debug_overlay_path: Optional[Path] = None,
) -> VisionGeometry2D:
    """Extract canonical 2D outer contour, interior through-holes, symmetry, and aspect ratio from a photo."""
    try:
        img = Image.open(image_path).convert("RGB")
    except Exception as exc:
        return VisionGeometry2D(
            ok=False,
            confidence=0.0,
            is_clean_isolated_object=False,
            aspect_ratio_lw=1.0,
            principal_angle_deg=0.0,
            bilateral_symmetry_iou=0.0,
            is_bilaterally_symmetric=False,
            foreground_area_fraction=0.0,
            border_touch_fraction=1.0,
            notes=[f"无法读取图像: {exc}"],
        )

    orig_w, orig_h = img.size
    max_edge = 420
    scale = min(1.0, max_edge / float(max(orig_w, orig_h)))
    work_w = max(32, int(round(orig_w * scale)))
    work_h = max(32, int(round(orig_h * scale)))
    work_img = img.resize((work_w, work_h), Image.Resampling.BILINEAR)
    rgb = np.asarray(work_img, dtype=np.uint8)

    fg_mask, filled_mask, conf, border_touch, _ = _segment_tabletop_foreground(rgb)
    filled_area = int(filled_mask.sum())
    if filled_area < 80:
        return VisionGeometry2D(
            ok=False,
            confidence=0.0,
            is_clean_isolated_object=False,
            aspect_ratio_lw=1.0,
            principal_angle_deg=0.0,
            bilateral_symmetry_iou=0.0,
            is_bilaterally_symmetric=False,
            foreground_area_fraction=0.0,
            border_touch_fraction=border_touch,
            notes=["未检测到清晰独立前景主体"],
        )

    # PCA principal axis on filled mask (image coords: x right, y down -> flip y for math coords)
    ys, xs = np.where(filled_mask)
    pts_math = np.column_stack([xs.astype(np.float64), (work_h - 1 - ys).astype(np.float64)])
    mean_xy = pts_math.mean(axis=0)
    centered = pts_math - mean_xy
    cov = np.cov(centered.T)
    eigvals, eigvecs = np.linalg.eigh(cov)
    major_vec = eigvecs[:, 1]  # largest eigenvalue = major axis
    # Orient major axis to point upward (+Y in math coords) so top of photo stays +Y
    if major_vec[1] < 0 or (abs(major_vec[1]) < 1e-6 and major_vec[0] < 0):
        major_vec = -major_vec
    # Angle to rotate major_vec onto (0, 1)
    major_angle = math.atan2(major_vec[1], major_vec[0])
    rot_rad = (math.pi / 2.0) - major_angle
    angle_deg = math.degrees(rot_rad)

    rot_all = _rotate_points(pts_math, mean_xy, rot_rad)
    min_x, max_x = float(rot_all[:, 0].min()), float(rot_all[:, 0].max())
    min_y, max_y = float(rot_all[:, 1].min()), float(rot_all[:, 1].max())
    minor_w = max(max_x - min_x, 1.0)
    major_l = max(max_y - min_y, 1.0)
    aspect_lw = major_l / minor_w

    # Canonical origin = bbox center of rotated object, normalized by major_l (so Y in [-0.5, +0.5])
    canon_cx = 0.5 * (min_x + max_x)
    canon_cy = 0.5 * (min_y + max_y)

    def to_canon(raw_xy_img: np.ndarray) -> np.ndarray:
        math_pts = np.column_stack([raw_xy_img[:, 0], (work_h - 1.0) - raw_xy_img[:, 1]])
        rp = _rotate_points(math_pts, mean_xy, rot_rad)
        nx = (rp[:, 0] - canon_cx) / major_l
        ny = (rp[:, 1] - canon_cy) / major_l
        return np.column_stack([nx, ny])

    # Build canonical raster mask (128x128) for exact bilateral symmetry & Silhouette IoU
    grid_n = 128
    rot_fg_ys, rot_fg_xs = np.where(fg_mask)
    fg_canon = to_canon(np.column_stack([rot_fg_xs.astype(np.float64), rot_fg_ys.astype(np.float64)]))
    filled_canon = np.column_stack([(rot_all[:, 0] - canon_cx) / major_l, (rot_all[:, 1] - canon_cy) / major_l])

    def rasterize_canon(cpts: np.ndarray) -> np.ndarray:
        g = np.zeros((grid_n, grid_n), dtype=bool)
        gx = np.clip(np.round((cpts[:, 0] + 0.55) / 1.10 * (grid_n - 1)).astype(int), 0, grid_n - 1)
        gy = np.clip(np.round((cpts[:, 1] + 0.55) / 1.10 * (grid_n - 1)).astype(int), 0, grid_n - 1)
        g[gy, gx] = True
        g = ndimage.binary_closing(g, structure=np.ones((3, 3)))
        return g

    canon_filled_grid = ndimage.binary_fill_holes(rasterize_canon(filled_canon))
    canon_fg_grid = rasterize_canon(fg_canon)
    flipped_grid = np.fliplr(canon_filled_grid)
    inter = int((canon_filled_grid & flipped_grid).sum())
    union = int((canon_filled_grid | flipped_grid).sum())
    sym_iou = inter / float(max(union, 1))
    is_sym = sym_iou >= 0.85

    # Extract outer contour
    outer_raw = _extract_longest_contour(filled_mask)
    outer_norm_list: list[list[float]] = []
    sym_half_profile: list[list[float]] = []
    if outer_raw is not None:
        outer_c = to_canon(outer_raw)
        outer_simp = _simplify_closed_contour(outer_c, target_max_pts=24, min_pts=10)
        outer_norm_list = [[round(float(x), 4), round(float(y), 4)] for x, y in outer_simp]

        # Build clean bilaterally-symmetrical half-width profile (x>=0 vs y in [-0.5, 0.5])
        if is_sym:
            y_bins = np.linspace(-0.48, 0.48, 13)
            half_pts: list[list[float]] = []
            for yb in y_bins:
                band = filled_canon[np.abs(filled_canon[:, 1] - yb) <= 0.035]
                if len(band) >= 3:
                    hw = 0.5 * (float(band[:, 0].max()) - float(band[:, 0].min()))
                    half_pts.append([round(max(0.015, hw), 4), round(float(yb), 4)])
            sym_half_profile = half_pts

    # Extract interior through-holes
    holes_mask = filled_mask & (~fg_mask)
    # Remove 1-px noise specks
    holes_mask = ndimage.binary_opening(holes_mask, structure=np.ones((2, 2)))
    h_labeled, h_num = ndimage.label(holes_mask)
    detected_holes: list[DetectedHole2D] = []
    hole_contours_img: list[np.ndarray] = []

    hole_candidates: list[tuple[int, np.ndarray]] = []
    for hid in range(1, h_num + 1):
        hcomp = h_labeled == hid
        h_area = int(hcomp.sum())
        if h_area < max(28, int(filled_area * 0.0045)):
            continue
        hole_candidates.append((h_area, hcomp))

    # Sort largest holes first, keep up to 8
    hole_candidates.sort(key=lambda item: item[0], reverse=True)
    for idx, (h_area, hcomp) in enumerate(hole_candidates[:8], start=1):
        hc_raw = _extract_longest_contour(hcomp)
        if hc_raw is None:
            continue
        hole_contours_img.append(hc_raw)
        hc_canon = to_canon(hc_raw)
        h_xmin, h_xmax = float(hc_canon[:, 0].min()), float(hc_canon[:, 0].max())
        h_ymin, h_ymax = float(hc_canon[:, 1].min()), float(hc_canon[:, 1].max())
        h_cx = 0.5 * (h_xmin + h_xmax)
        h_cy = 0.5 * (h_ymin + h_ymax)
        # Snap near-centerline holes cleanly to x=0 when object is bilaterally symmetric
        if is_sym and abs(h_cx) < 0.045:
            h_cx = 0.0
        h_w = max(h_xmax - h_xmin, 0.01)
        h_h = max(h_ymax - h_ymin, 0.01)

        # Perimeter & circularity in pixel space
        perim = float(np.sum(np.hypot(np.diff(hc_raw[:, 0]), np.diff(hc_raw[:, 1]))))
        circularity = (4.0 * math.pi * h_area) / max(perim * perim, 1e-4)
        elong = max(h_w, h_h) / max(min(h_w, h_h), 1e-4)
        fill_rect = (h_area / float(major_l * major_l)) / max(h_w * h_h, 1e-5)

        if circularity >= 0.80 and elong <= 1.28:
            shape_type = "circle"
            poly_norm: list[list[float]] = []
        elif elong >= 2.2 and fill_rect >= 0.68:
            shape_type = "slot"
            simp = _simplify_closed_contour(hc_canon, target_max_pts=12, min_pts=6)
            poly_norm = [[round(float(x), 4), round(float(y), 4)] for x, y in simp]
        elif fill_rect >= 0.78 and circularity >= 0.65:
            shape_type = "rounded_rect"
            simp = _simplify_closed_contour(hc_canon, target_max_pts=12, min_pts=6)
            poly_norm = [[round(float(x), 4), round(float(y), 4)] for x, y in simp]
        else:
            shape_type = "freeform"
            simp = _simplify_closed_contour(hc_canon, target_max_pts=16, min_pts=8)
            poly_norm = [[round(float(x), 4), round(float(y), 4)] for x, y in simp]

        detected_holes.append(
            DetectedHole2D(
                index=idx,
                shape_type=shape_type,
                center_norm=[round(h_cx, 4), round(h_cy, 4)],
                size_norm=[round(h_w, 4), round(h_h, 4)],
                area_ratio=round(h_area / float(filled_area), 4),
                circularity=round(min(1.0, circularity), 3),
                polygon_norm=poly_norm,
            )
        )

    # Save debug visualization overlay if requested
    if debug_overlay_path is not None:
        overlay = work_img.copy()
        draw = ImageDraw.Draw(overlay)
        if outer_raw is not None and len(outer_raw) >= 3:
            pts_o = [(float(x), float(y)) for x, y in outer_raw]
            draw.line(pts_o + [pts_o[0]], fill=(34, 197, 94), width=2)
        for hc in hole_contours_img:
            if len(hc) >= 3:
                pts_h = [(float(x), float(y)) for x, y in hc]
                draw.line(pts_h + [pts_h[0]], fill=(6, 182, 212), width=2)
        debug_overlay_path.parent.mkdir(parents=True, exist_ok=True)
        overlay.save(debug_overlay_path)

    is_clean = conf >= 0.60 and border_touch < 0.05
    notes: list[str] = []
    if len(detected_holes) > 0:
        notes.append(f"主视角清晰检出 {len(detected_holes)} 个内部通孔/镂空，三维模型必须全部如实切穿且不可被后续 union 填死")
    if is_sym:
        notes.append("轮廓左右高度对称，建模请保持关于 X=0 严格对称")

    return VisionGeometry2D(
        ok=True,
        confidence=conf,
        is_clean_isolated_object=is_clean,
        aspect_ratio_lw=aspect_lw,
        principal_angle_deg=angle_deg,
        bilateral_symmetry_iou=sym_iou,
        is_bilaterally_symmetric=is_sym,
        foreground_area_fraction=filled_area / float(work_w * work_h),
        border_touch_fraction=border_touch,
        outer_contour_norm=outer_norm_list,
        symmetric_half_profile_norm=sym_half_profile,
        holes=detected_holes,
        mask_canonical=canon_fg_grid,
        notes=notes,
    )


def compute_rendered_silhouette_metrics(
    rendered_tile_rgb: np.ndarray,
    vision_geom: Optional[VisionGeometry2D],
    bg_rgb: tuple[int, int, int] = (244, 247, 251),
) -> dict[str, Any]:
    """
    Compute objective visual/topological metrics on a rendered CAD view:
    - `rendered_hole_count`: number of visible through-holes in the rendered silhouette
    - `silhouette_iou`: canonical PCA-aligned silhouette IoU vs reference photo foreground mask
    """
    f = rendered_tile_rgb.astype(np.float32)
    bg = np.array(bg_rgb, dtype=np.float32)
    dist = np.linalg.norm(f - bg, axis=2)
    # CAD rasterizer renders object in slate-gray/blue on bright (244,247,251) background;
    # ignore faint grid lines (~dist < 22) and UI pills at top-left
    fg = dist > 26.0
    fg[:42, :150] = False  # exclude title pill
    fg[-42:, -240:] = False  # exclude bbox badge if full grid

    fg = ndimage.binary_closing(fg, structure=np.ones((3, 3)))
    labeled, n = ndimage.label(fg)
    if n == 0:
        return {"rendered_hole_count": 0, "silhouette_iou": None}

    # Keep largest component
    sizes = [int((labeled == i).sum()) for i in range(1, n + 1)]
    main_lbl = int(np.argmax(sizes)) + 1
    main_fg = labeled == main_lbl
    filled = ndimage.binary_fill_holes(main_fg)
    filled_area = int(filled.sum())
    if filled_area < 50:
        return {"rendered_hole_count": 0, "silhouette_iou": None}

    # Count visible interior through-holes in the rendered projection
    holes = ndimage.binary_opening(filled & (~main_fg), structure=np.ones((2, 2)))
    hlbl, hn = ndimage.label(holes)
    hole_count = 0
    for i in range(1, hn + 1):
        if int((hlbl == i).sum()) >= max(14, int(filled_area * 0.002)):
            hole_count += 1

    iou: Optional[float] = None
    if vision_geom is not None and vision_geom.ok and vision_geom.mask_canonical is not None and vision_geom.confidence >= 0.55:
        h, w = main_fg.shape
        ys, xs = np.where(filled)
        pts_m = np.column_stack([xs.astype(np.float64), (h - 1 - ys).astype(np.float64)])
        mean_xy = pts_m.mean(axis=0)
        cov = np.cov((pts_m - mean_xy).T)
        _, eigvecs = np.linalg.eigh(cov)
        mv = eigvecs[:, 1]
        if mv[1] < 0 or (abs(mv[1]) < 1e-6 and mv[0] < 0):
            mv = -mv
        rot_rad = (math.pi / 2.0) - math.atan2(mv[1], mv[0])

        fg_ys, fg_xs = np.where(main_fg)
        fg_pts_m = np.column_stack([fg_xs.astype(np.float64), (h - 1 - fg_ys).astype(np.float64)])
        rp_fill = _rotate_points(pts_m, mean_xy, rot_rad)
        rp_fg = _rotate_points(fg_pts_m, mean_xy, rot_rad)

        min_x, max_x = float(rp_fill[:, 0].min()), float(rp_fill[:, 0].max())
        min_y, max_y = float(rp_fill[:, 1].min()), float(rp_fill[:, 1].max())
        major_l = max(max_y - min_y, 1.0)
        cx, cy = 0.5 * (min_x + max_x), 0.5 * (min_y + max_y)

        grid_n = vision_geom.mask_canonical.shape[0]
        # Try both 0 deg and 180 deg flip (PCA major axis sign ambiguity) and take max IoU
        best_iou = 0.0
        for sign in (1.0, -1.0):
            nx = sign * (rp_fg[:, 0] - cx) / major_l
            ny = sign * (rp_fg[:, 1] - cy) / major_l
            g = np.zeros((grid_n, grid_n), dtype=bool)
            gx = np.clip(np.round((nx + 0.55) / 1.10 * (grid_n - 1)).astype(int), 0, grid_n - 1)
            gy = np.clip(np.round((ny + 0.55) / 1.10 * (grid_n - 1)).astype(int), 0, grid_n - 1)
            g[gy, gx] = True
            g = ndimage.binary_closing(g, structure=np.ones((3, 3)))
            ref = vision_geom.mask_canonical
            inter = int((g & ref).sum())
            union = int((g | ref).sum())
            best_iou = max(best_iou, inter / float(max(union, 1)))
        iou = round(best_iou, 3)

    return {"rendered_hole_count": hole_count, "silhouette_iou": iou}


def extract_multiview_visual_geometry(
    image_paths: list[Path],
    debug_dir: Optional[Path] = None,
) -> tuple[Optional[VisionGeometry2D], list[VisionGeometry2D]]:
    """
    Extract 2D visual geometry across 1..N input views.
    Returns `(primary_vision_geom, all_view_geoms)` and enriches `primary.notes` with
    supplementary multi-view aspect/hole measurements when >1 photos are supplied.
    """
    valid = [p for p in image_paths if p and p.exists()]
    if not valid:
        return None, []

    geoms: list[VisionGeometry2D] = []
    for idx, img_p in enumerate(valid[:3]):
        overlay = (debug_dir / (f"vision_contour_debug.png" if idx == 0 else f"vision_contour_view{idx}.png")) if debug_dir else None
        geoms.append(extract_2d_visual_geometry(img_p, debug_overlay_path=overlay))

    primary = geoms[0]
    if len(geoms) > 1 and primary.ok:
        for idx, aux in enumerate(geoms[1:], start=2):
            if aux.ok and aux.confidence >= 0.45:
                primary.notes.append(
                    f"补充视角 #{idx}: 长宽比 L/W={aux.aspect_ratio_lw:.2f}, 对称度={aux.bilateral_symmetry_iou:.2f}, 检出孔数={len(aux.holes)}"
                )
    return primary, geoms
