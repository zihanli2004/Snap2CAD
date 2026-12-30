"""Off-screen 2x2 engineering four-view & isometric thumbnail renderer.

Strategy:
1. Probe PyVista off-screen rendering once (with fast 6s timeout, cached process-wide) so
   desktop/EGL/OSMesa machines use GPU/VTK hardware rendering while headless servers without
   display/OSMesa never hang or crash FastAPI.
2. Fallback uses a fast, pixel-exact NumPy Z-buffered software CAD rasterizer with true
   hidden-line elimination on sharp crease edges, studio lighting, subtle ground grid,
   and XYZ triad — producing opaque, publication-grade 2x2 engineering views in <1s.
"""

from __future__ import annotations

import math
import os
import subprocess
import sys
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

import numpy as np
from PIL import Image, ImageDraw, ImageFont


@dataclass
class RenderResult:
    ok: bool
    backend_used: str  # "pyvista" | "software_zbuf" | "matplotlib"
    output_path: Path
    thumbnail_path: Path | None = None
    error: str = ""


_PROBE_LOCK = threading.Lock()
_PYVISTA_AVAILABLE: Optional[bool] = None
_PYVISTA_WINDOW_CLASS: str = ""


def _probe_pyvista_once() -> tuple[bool, str]:
    """Run a quick one-time isolated subprocess probe to check whether PyVista off-screen works."""
    global _PYVISTA_AVAILABLE, _PYVISTA_WINDOW_CLASS
    with _PROBE_LOCK:
        if _PYVISTA_AVAILABLE is not None:
            return _PYVISTA_AVAILABLE, _PYVISTA_WINDOW_CLASS

        # Fast-skip on headless Linux if DISPLAY is unset and libOSMesa is absent
        has_display = bool(os.environ.get("DISPLAY"))
        candidates: list[str] = []
        if has_display or os.name != "posix":
            candidates.append("")
        else:
            # Only test OSMesa if the shared library actually exists
            try:
                out = subprocess.run(["ldconfig", "-p"], capture_output=True, text=True, timeout=2).stdout
                if "libOSMesa" in out:
                    candidates.append("vtkOSOpenGLRenderWindow")
            except Exception:
                pass

        for win_cls in candidates:
            probe_code = (
                "import os, pyvista as pv\n"
                "pv.OFF_SCREEN = True\n"
                "pl = pv.Plotter(off_screen=True, window_size=[128, 128])\n"
                "pl.add_mesh(pv.Cube())\n"
                "arr = pl.screenshot(return_img=True)\n"
                "pl.close()\n"
                "assert arr is not None and arr.shape[0] == 128\n"
            )
            env = os.environ.copy()
            env["PYVISTA_OFF_SCREEN"] = "true"
            if win_cls:
                env["VTK_DEFAULT_OPENGL_WINDOW"] = win_cls
            try:
                res = subprocess.run(
                    [sys.executable, "-c", probe_code],
                    env=env,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=6,
                )
                if res.returncode == 0:
                    _PYVISTA_AVAILABLE = True
                    _PYVISTA_WINDOW_CLASS = win_cls
                    return True, win_cls
            except Exception:
                continue

        _PYVISTA_AVAILABLE = False
        _PYVISTA_WINDOW_CLASS = ""
        return False, ""


def _render_with_pyvista_subprocess(
    stl_path: Path,
    output_png: Path,
    thumbnail_png: Path | None,
    image_size: int,
    bbox_mm: list[float] | None,
    win_cls: str,
) -> bool:
    script = r"""
import os, sys
os.environ["PYVISTA_OFF_SCREEN"] = "true"
import pyvista as pv
from PIL import Image, ImageDraw

stl_path, out_png, thumb_png, img_size = sys.argv[1], sys.argv[2], sys.argv[3], int(sys.argv[4])
bbox_str = sys.argv[5]

pv.OFF_SCREEN = True
mesh = pv.read(stl_path)
if mesh.n_cells == 0:
    sys.exit(2)

edges = mesh.extract_feature_edges(
    boundary_edges=True,
    feature_edges=True,
    manifold_edges=False,
    non_manifold_edges=True,
    feature_angle=28.0,
)

bounds = mesh.bounds
cx = (bounds[0] + bounds[1]) / 2.0
cy = (bounds[2] + bounds[3]) / 2.0
cz = (bounds[4] + bounds[5]) / 2.0
span = max(bounds[1] - bounds[0], bounds[3] - bounds[2], bounds[5] - bounds[4], 1.0)
dist = span * 2.15

views = [
    ("Isometric", (cx + dist * 0.72, cy - dist * 0.78, cz + dist * 0.58), (0, 0, 1), False),
    ("Front", (cx, cy - dist * 1.15, cz), (0, 0, 1), True),
    ("Right", (cx + dist * 1.15, cy, cz), (0, 0, 1), True),
    ("Top", (cx, cy - 0.001 * dist, cz + dist * 1.15), (0, 1, 0), True),
]

half = img_size // 2
canvas = Image.new("RGB", (img_size, img_size), (244, 247, 251))
draw = ImageDraw.Draw(canvas)

pl = pv.Plotter(off_screen=True, window_size=[half, half])
pl.set_background("#F4F7FB")
pl.add_mesh(mesh, color="#C1CBD7", smooth_shading=False, specular=0.2, diffuse=0.8, ambient=0.25)
if edges.n_cells > 0:
    pl.add_mesh(edges, color="#2D3B4E", line_width=1.4)
pl.add_axes(line_width=2.0, color="#334155")

for idx, (label, cam_pos, up, ortho) in enumerate(views):
    pl.camera_position = [cam_pos, (cx, cy, cz), up]
    if ortho:
        pl.enable_parallel_projection()
        pl.camera.parallel_scale = span * 0.68
    else:
        pl.disable_parallel_projection()
        pl.reset_camera_clipping_range()
    img_arr = pl.screenshot(return_img=True)
    tile = Image.fromarray(img_arr[:, :, :3])
    if idx == 0 and thumb_png:
        tile.save(thumb_png)

    tdraw = ImageDraw.Draw(tile)
    tdraw.rounded_rectangle([12, 12, 118, 36], radius=6, fill=(255, 255, 255), outline=(203, 213, 225))
    tdraw.text((22, 18), label, fill=(30, 41, 59))
    canvas.paste(tile, ((idx % 2) * half, (idx // 2) * half))

pl.close()
draw.line([(half, 0), (half, img_size)], fill=(203, 213, 225), width=2)
draw.line([(0, half), (img_size, half)], fill=(203, 213, 225), width=2)
if bbox_str:
    bw = 248
    draw.rounded_rectangle([img_size - bw - 12, img_size - 36, img_size - 12, img_size - 10], radius=6, fill=(255, 255, 255), outline=(203, 213, 225))
    draw.text((img_size - bw - 2, img_size - 29), bbox_str, fill=(51, 65, 85))
canvas.save(out_png)
"""
    bbox_str = ""
    if bbox_mm and len(bbox_mm) == 3:
        bbox_str = f"BBox: {bbox_mm[0]:.1f} x {bbox_mm[1]:.1f} x {bbox_mm[2]:.1f} mm"
    env = os.environ.copy()
    if win_cls:
        env["VTK_DEFAULT_OPENGL_WINDOW"] = win_cls
    try:
        proc = subprocess.run(
            [
                sys.executable,
                "-c",
                script,
                str(stl_path),
                str(output_png),
                str(thumbnail_png or ""),
                str(image_size),
                bbox_str,
            ],
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=12,
            text=True,
        )
        return proc.returncode == 0 and output_png.exists() and output_png.stat().st_size > 1000
    except Exception:
        return False


# ==================== True Z-Buffered Software CAD Rasterizer ====================


def _extract_feature_edges(mesh: Any, angle_deg: float = 28.0) -> np.ndarray:
    """Extract sharp crease edges (dihedral angle > angle_deg) + open boundary edges."""
    cos_thresh = math.cos(math.radians(angle_deg))
    adj = mesh.face_adjacency
    edges_idx = mesh.face_adjacency_edges
    if len(adj) == 0:
        return np.empty((0, 2, 3), dtype=np.float64)

    n0 = mesh.face_normals[adj[:, 0]]
    n1 = mesh.face_normals[adj[:, 1]]
    dots = np.einsum("ij,ij->i", n0, n1)
    sharp_edges = edges_idx[dots < cos_thresh]
    if len(sharp_edges) == 0:
        return np.empty((0, 2, 3), dtype=np.float64)
    return np.asarray(mesh.vertices[sharp_edges], dtype=np.float64)


def _camera_basis(cam_pos: np.ndarray, target: np.ndarray, up_hint: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    forward = target - cam_pos
    forward = forward / (np.linalg.norm(forward) + 1e-12)
    right = np.cross(forward, up_hint)
    rn = np.linalg.norm(right)
    if rn < 1e-6:
        right = np.cross(forward, np.array([0.0, 1.0, 0.0]))
        rn = np.linalg.norm(right)
    right = right / (rn + 1e-12)
    up = np.cross(right, forward)
    return right, up, forward


def _project_points(
    pts: np.ndarray,
    cam_pos: np.ndarray,
    right: np.ndarray,
    up: np.ndarray,
    forward: np.ndarray,
    size: int,
    half_span: float,
    perspective: bool,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Project 3D world points into (px, py, depth) pixel coordinates."""
    rel = pts - cam_pos[None, :]
    cx = rel @ right
    cy = rel @ up
    cz = rel @ forward  # positive in front of camera

    if perspective:
        fov_scale = 2.05 * half_span
        denom = np.maximum(cz, 1e-4)
        nx = (cx / denom) * (fov_scale / (half_span * 1.28))
        ny = (cy / denom) * (fov_scale / (half_span * 1.28))
    else:
        scale = 1.0 / (half_span * 1.32)
        nx = cx * scale
        ny = cy * scale

    px = (nx * 0.5 + 0.5) * (size - 1)
    py = (0.5 - ny * 0.5) * (size - 1)
    return px, py, cz


def _compute_crease_aware_corner_normals(
    faces: np.ndarray,
    face_normals: np.ndarray,
    vertex_normals: Optional[np.ndarray],
    crease_cos: float = 0.84,
) -> np.ndarray:
    """
    Return per-face-corner normals `(F, 3, 3)`: use smooth vertex normals on curved surfaces
    (angle < ~33 deg) and preserve crisp face normals along sharp mechanical creases.
    """
    f_norm_exp = np.broadcast_to(face_normals[:, None, :], (len(faces), 3, 3)).copy()
    if vertex_normals is None or len(vertex_normals) == 0:
        return f_norm_exp
    v_norm_tri = vertex_normals[faces]  # (F, 3, 3)
    dots = np.sum(v_norm_tri * f_norm_exp, axis=2)  # (F, 3)
    smooth_mask = dots >= crease_cos
    out = np.where(smooth_mask[:, :, None], v_norm_tri, f_norm_exp)
    norms = np.linalg.norm(out, axis=2, keepdims=True)
    return out / np.maximum(norms, 1e-12)


def _choose_ruler_step(half_span: float) -> float:
    span = half_span * 2.4
    for step in (5.0, 10.0, 20.0, 25.0, 50.0, 100.0, 200.0):
        if span / step <= 8.0:
            return step
    return 250.0


def _draw_ortho_rulers(
    tile: Image.Image,
    *,
    center: np.ndarray,
    half_span: float,
    cam_pos: np.ndarray,
    right: np.ndarray,
    up: np.ndarray,
    forward: np.ndarray,
    h_axis: int,
    v_axis: int,
    h_label: str,
    v_label: str,
) -> None:
    """Draw crisp millimeter coordinate grid lines, numeric ticks, and axis labels on orthographic views."""
    size = tile.size[0]
    draw = ImageDraw.Draw(tile)
    font = ImageFont.load_default()
    step = _choose_ruler_step(half_span)

    # Horizontal axis ticks (along bottom edge)
    h_min = math.floor((center[h_axis] - half_span * 1.25) / step) * step
    h_max = math.ceil((center[h_axis] + half_span * 1.25) / step) * step
    h_vals = np.arange(h_min, h_max + 0.1 * step, step)
    for val in h_vals:
        pt = center.copy()
        pt[h_axis] = val
        px, _, _ = _project_points(pt[None, :], cam_pos, right, up, forward, size, half_span, False)
        x_i = int(round(float(px[0])))
        if 38 <= x_i <= size - 34:
            is_zero = abs(val) < 1e-3
            tick_col = (148, 163, 184) if is_zero else (196, 208, 222)
            draw.line([(x_i, size - 18), (x_i, size - 12)], fill=tick_col, width=2 if is_zero else 1)
            lbl = "0" if is_zero else f"{int(round(val))}"
            draw.text((x_i - len(lbl) * 3, size - 11), lbl, fill=(71, 85, 105), font=font)

    # Vertical axis ticks (along left edge)
    v_min = math.floor((center[v_axis] - half_span * 1.25) / step) * step
    v_max = math.ceil((center[v_axis] + half_span * 1.25) / step) * step
    v_vals = np.arange(v_min, v_max + 0.1 * step, step)
    for val in v_vals:
        pt = center.copy()
        pt[v_axis] = val
        _, py, _ = _project_points(pt[None, :], cam_pos, right, up, forward, size, half_span, False)
        y_i = int(round(float(py[0])))
        if 44 <= y_i <= size - 26:
            is_zero = abs(val) < 1e-3
            tick_col = (148, 163, 184) if is_zero else (196, 208, 222)
            draw.line([(26, y_i), (32, y_i)], fill=tick_col, width=2 if is_zero else 1)
            lbl = "0" if is_zero else f"{int(round(val))}"
            draw.text((3, y_i - 5), lbl, fill=(71, 85, 105), font=font)

    # Axis name indicators
    draw.text((size - 44, size - 24), f"{h_label}->", fill=(37, 99, 235), font=font)
    draw.text((4, 42), f"^{v_label}", fill=(22, 163, 74), font=font)


def _rasterize_view(
    verts: np.ndarray,
    faces: np.ndarray,
    face_normals: np.ndarray,
    crease_segs: np.ndarray,
    center: np.ndarray,
    half_span: float,
    cam_offset_dir: np.ndarray,
    up_hint: np.ndarray,
    *,
    vertex_normals: Optional[np.ndarray] = None,
    size: int = 512,
    perspective: bool = False,
    draw_grid: bool = False,
    ortho_ruler_axes: Optional[tuple[int, int, str, str]] = None,
    z_floor: float = 0.0,
) -> Image.Image:
    """Render a crisp, smooth-shaded Z-buffered CAD image with hidden-line-removed sharp edges."""
    bg_color = np.array([244, 247, 251], dtype=np.uint8)
    img = np.empty((size, size, 3), dtype=np.uint8)
    img[:, :] = bg_color
    zbuf = np.full((size, size), np.inf, dtype=np.float64)

    cam_dir = cam_offset_dir / (np.linalg.norm(cam_offset_dir) + 1e-12)
    cam_dist = half_span * 3.8
    cam_pos = center + cam_dir * cam_dist
    right, up, forward = _camera_basis(cam_pos, center, up_hint)

    # Optional subtle CAD floor grid OR ortho millimeter coordinate grid (drawn behind solid)
    if draw_grid:
        pil_bg = Image.fromarray(img)
        gdraw = ImageDraw.Draw(pil_bg)
        grid_extent = half_span * 1.7
        steps = 8
        vals = np.linspace(-grid_extent, grid_extent, steps + 1)
        for v in vals:
            p1 = np.array([[center[0] + v, center[1] - grid_extent, z_floor], [center[0] + v, center[1] + grid_extent, z_floor]])
            gx, gy, _ = _project_points(p1, cam_pos, right, up, forward, size, half_span, perspective)
            gdraw.line([(float(gx[0]), float(gy[0])), (float(gx[1]), float(gy[1]))], fill=(224, 231, 240), width=1)
            p2 = np.array([[center[0] - grid_extent, center[1] + v, z_floor], [center[0] + grid_extent, center[1] + v, z_floor]])
            gx2, gy2, _ = _project_points(p2, cam_pos, right, up, forward, size, half_span, perspective)
            gdraw.line([(float(gx2[0]), float(gy2[0])), (float(gx2[1]), float(gy2[1]))], fill=(224, 231, 240), width=1)
        img = np.asarray(pil_bg).copy()
    elif ortho_ruler_axes is not None and not perspective:
        h_axis, v_axis, _, _ = ortho_ruler_axes
        pil_bg = Image.fromarray(img)
        gdraw = ImageDraw.Draw(pil_bg)
        step = _choose_ruler_step(half_span)
        for ax_idx, is_horiz in ((h_axis, True), (v_axis, False)):
            amin = math.floor((center[ax_idx] - half_span * 1.25) / step) * step
            amax = math.ceil((center[ax_idx] + half_span * 1.25) / step) * step
            for val in np.arange(amin, amax + 0.1 * step, step):
                pt = center.copy()
                pt[ax_idx] = val
                px, py, _ = _project_points(pt[None, :], cam_pos, right, up, forward, size, half_span, False)
                col = (212, 222, 235) if abs(val) < 1e-3 else (232, 237, 244)
                if is_horiz:
                    xi = int(round(float(px[0])))
                    if 0 <= xi < size:
                        gdraw.line([(xi, 0), (xi, size)], fill=col, width=1)
                else:
                    yi = int(round(float(py[0])))
                    if 0 <= yi < size:
                        gdraw.line([(0, yi), (size, yi)], fill=col, width=1)
        img = np.asarray(pil_bg).copy()

    # Project all vertices once
    vx, vy, vz = _project_points(verts, cam_pos, right, up, forward, size, half_span, perspective)

    # Studio 3-point CAD lighting in camera/world space
    key_light = cam_dir * 0.62 + right * 0.35 + up * 0.55
    key_light /= np.linalg.norm(key_light) + 1e-12
    fill_light = -right * 0.65 + up * 0.35 + cam_dir * 0.25
    fill_light /= np.linalg.norm(fill_light) + 1e-12

    tri_x = vx[faces]  # (F, 3)
    tri_y = vy[faces]  # (F, 3)
    tri_z = vz[faces]  # (F, 3)

    e1x = tri_x[:, 1] - tri_x[:, 0]
    e1y = tri_y[:, 1] - tri_y[:, 0]
    e2x = tri_x[:, 2] - tri_x[:, 0]
    e2y = tri_y[:, 2] - tri_y[:, 0]
    area2 = e1x * e2y - e1y * e2x

    valid_mask = np.abs(area2) > 1e-3
    view_dots = face_normals @ cam_dir
    front_mask = valid_mask & (view_dots > -0.15)
    if np.count_nonzero(front_mask) < max(4, int(0.1 * len(faces))):
        front_mask = valid_mask

    f_idx = np.nonzero(front_mask)[0]
    if len(f_idx) == 0:
        return Image.fromarray(img)

    # Adaptive triangle cap for ultra-dense scanned/CAD GT STLs (e.g., 150k+ faces) so CPU Z-buffer stays <2s
    max_raster_tris = 45000
    if len(f_idx) > max_raster_tris:
        # Keep largest screen-space area triangles + uniform stride so silhouette and smooth surfaces stay crisp
        tri_areas = np.abs(area2[f_idx])
        top_k = max_raster_tris // 2
        top_pos = np.argpartition(tri_areas, -top_k)[-top_k:]
        stride_pos = np.linspace(0, len(f_idx) - 1, max_raster_tris - top_k, dtype=np.int64)
        sel = np.unique(np.concatenate([top_pos, stride_pos]))
        f_idx = f_idx[sel]

    # Smooth crease-preserving Gouraud per-corner shading (eliminates low-poly faceting on curved CAD faces!)
    corner_normals = _compute_crease_aware_corner_normals(faces[f_idx], face_normals[f_idx], vertex_normals)
    ndotl1 = np.clip(np.abs(np.einsum("fci,i->fc", corner_normals, key_light)), 0.0, 1.0)
    ndotl2 = np.clip(np.abs(np.einsum("fci,i->fc", corner_normals, fill_light)), 0.0, 1.0)
    corner_lum = np.clip(0.36 + 0.48 * ndotl1 + 0.16 * ndotl2, 0.30, 0.96)  # (F_vis, 3)
    base_rgb = np.array([190.0, 202.0, 216.0], dtype=np.float64)

    tx = tri_x[f_idx]
    ty = tri_y[f_idx]
    tz = tri_z[f_idx]
    a2 = area2[f_idx]

    min_x = np.maximum(0, np.floor(tx.min(axis=1)).astype(np.int32))
    max_x = np.minimum(size - 1, np.ceil(tx.max(axis=1)).astype(np.int32))
    min_y = np.maximum(0, np.floor(ty.min(axis=1)).astype(np.int32))
    max_y = np.minimum(size - 1, np.ceil(ty.max(axis=1)).astype(np.int32))

    # Rasterize triangles with smooth barycentric Gouraud interpolation into exact Z-buffer
    for i in range(len(f_idx)):
        x0, x1 = int(min_x[i]), int(max_x[i])
        y0, y1 = int(min_y[i]), int(max_y[i])
        if x0 > x1 or y0 > y1:
            continue

        ax_p, ay_p, az_p = tx[i, 0], ty[i, 0], tz[i, 0]
        bx_p, by_p, bz_p = tx[i, 1], ty[i, 1], tz[i, 1]
        cx_p, cy_p, cz_p = tx[i, 2], ty[i, 2], tz[i, 2]
        inv_a = 1.0 / a2[i]

        xs = np.arange(x0, x1 + 1, dtype=np.float64)[None, :] + 0.5
        ys = np.arange(y0, y1 + 1, dtype=np.float64)[:, None] + 0.5

        w0 = ((bx_p - xs) * (cy_p - ys) - (by_p - ys) * (cx_p - xs)) * inv_a
        w1 = ((cx_p - xs) * (ay_p - ys) - (cy_p - ys) * (ax_p - xs)) * inv_a
        w2 = 1.0 - w0 - w1

        inside = (w0 >= -1e-4) & (w1 >= -1e-4) & (w2 >= -1e-4)
        if not inside.any():
            continue

        z_interp = w0 * az_p + w1 * bz_p + w2 * cz_p
        sub_z = zbuf[y0 : y1 + 1, x0 : x1 + 1]
        update = inside & (z_interp < sub_z)
        if update.any():
            sub_z[update] = z_interp[update]
            l_pix = w0[update] * corner_lum[i, 0] + w1[update] * corner_lum[i, 1] + w2[update] * corner_lum[i, 2]
            rgb_pix = np.clip(l_pix[:, None] * base_rgb[None, :] + 18.0, 0, 255).astype(np.uint8)
            img[y0 : y1 + 1, x0 : x1 + 1][update] = rgb_pix

    # Depth-tested sharp feature edges (TRUE hidden-line elimination!)
    if len(crease_segs) > 0:
        segs = crease_segs[:5000] if len(crease_segs) > 5000 else crease_segs
        p0 = segs[:, 0, :]
        p1 = segs[:, 1, :]
        x0s, y0s, z0s = _project_points(p0, cam_pos, right, up, forward, size, half_span, perspective)
        x1s, y1s, z1s = _project_points(p1, cam_pos, right, up, forward, size, half_span, perspective)

        depth_bias = half_span * 0.025
        edge_rgb = np.array([45, 62, 82], dtype=np.uint8)

        lengths = np.hypot(x1s - x0s, y1s - y0s)
        for i in range(len(segs)):
            n_steps = int(math.ceil(lengths[i] * 1.4))
            if n_steps < 1:
                continue
            t = np.linspace(0.0, 1.0, n_steps + 1)
            px = np.rint(x0s[i] + (x1s[i] - x0s[i]) * t).astype(np.int32)
            py = np.rint(y0s[i] + (y1s[i] - y0s[i]) * t).astype(np.int32)
            pz = z0s[i] + (z1s[i] - z0s[i]) * t

            in_bounds = (px >= 0) & (px < size) & (py >= 0) & (py < size)
            px, py, pz = px[in_bounds], py[in_bounds], pz[in_bounds]
            if len(px) == 0:
                continue

            visible = pz <= (zbuf[py, px] + depth_bias)
            if visible.any():
                vx_vis = px[visible]
                vy_vis = py[visible]
                img[vy_vis, vx_vis] = edge_rgb

    tile = Image.fromarray(img)
    if ortho_ruler_axes is not None and not perspective:
        h_axis, v_axis, h_lbl, v_lbl = ortho_ruler_axes
        _draw_ortho_rulers(
            tile,
            center=center,
            half_span=half_span,
            cam_pos=cam_pos,
            right=right,
            up=up,
            forward=forward,
            h_axis=h_axis,
            v_axis=v_axis,
            h_label=h_lbl,
            v_label=v_lbl,
        )
    return tile


def _draw_triad(draw: ImageDraw.ImageDraw, cx: int, cy: int, right: np.ndarray, up: np.ndarray, length: float = 24.0) -> None:
    axes = [
        (np.array([1.0, 0.0, 0.0]), (220, 38, 38), "X"),
        (np.array([0.0, 1.0, 0.0]), (22, 163, 74), "Y"),
        (np.array([0.0, 0.0, 1.0]), (37, 99, 235), "Z"),
    ]
    for vec, color, label in axes:
        dx = float(vec @ right) * length
        dy = -float(vec @ up) * length
        ex, ey = cx + dx, cy + dy
        draw.line([(cx, cy), (ex, ey)], fill=color, width=2)
        draw.text((ex + (3 if dx >= 0 else -10), ey + (2 if dy >= 0 else -12)), label, fill=color)


def _render_with_software_zbuf(
    stl_path: Path,
    output_png: Path,
    thumbnail_png: Path | None,
    image_size: int,
    bbox_mm: list[float] | None,
) -> RenderResult:
    """Fast, opaque, pixel-exact Z-buffered software CAD quad-view renderer."""
    import trimesh

    mesh = trimesh.load_mesh(str(stl_path), force="mesh")
    if isinstance(mesh, trimesh.Scene):
        mesh = trimesh.util.concatenate(list(mesh.geometry.values()))

    verts = np.asarray(mesh.vertices, dtype=np.float64)
    faces = np.asarray(mesh.faces, dtype=np.int64)
    normals = np.asarray(mesh.face_normals, dtype=np.float64)
    try:
        v_normals = np.asarray(mesh.vertex_normals, dtype=np.float64)
    except Exception:
        v_normals = None
    crease_segs = _extract_feature_edges(mesh, angle_deg=28.0)

    bmin = verts.min(axis=0)
    bmax = verts.max(axis=0)
    center = (bmin + bmax) / 2.0
    half_span = max(float(np.max(bmax - bmin)) / 2.0, 1.0)
    z_floor = float(bmin[2])

    half = image_size // 2
    canvas = Image.new("RGB", (image_size, image_size), (244, 247, 251))
    font = ImageFont.load_default()

    # Each view: (label, cam_dir, up_hint, perspective, draw_grid, ortho_ruler_axes)
    views = [
        ("Isometric", np.array([0.75, -0.82, 0.56]), np.array([0.0, 0.0, 1.0]), True, True, None),
        ("Front (+Y)", np.array([0.0, -1.0, 0.0]), np.array([0.0, 0.0, 1.0]), False, False, (0, 2, "X", "Z")),
        ("Right (-X)", np.array([1.0, 0.0, 0.0]), np.array([0.0, 0.0, 1.0]), False, False, (1, 2, "Y", "Z")),
        ("Top (-Z)", np.array([0.0, -0.001, 1.0]), np.array([0.0, 1.0, 0.0]), False, False, (0, 1, "X", "Y")),
    ]

    saved_thumb: Path | None = None
    for idx, (label, cam_dir, up_hint, persp, show_grid, ruler_axes) in enumerate(views):
        tile = _rasterize_view(
            verts,
            faces,
            normals,
            crease_segs,
            center,
            half_span,
            cam_dir,
            up_hint,
            vertex_normals=v_normals,
            size=half,
            perspective=persp,
            draw_grid=show_grid,
            ortho_ruler_axes=ruler_axes,
            z_floor=z_floor,
        )

        # Save clean label-free isometric thumbnail for HistoryView cards
        if idx == 0 and thumbnail_png is not None:
            thumbnail_png.parent.mkdir(parents=True, exist_ok=True)
            tile.save(thumbnail_png)
            saved_thumb = thumbnail_png

        tdraw = ImageDraw.Draw(tile)
        # View title pill
        pill_w = 24 + len(label) * 7
        tdraw.rounded_rectangle([12, 12, 12 + pill_w, 36], radius=6, fill=(255, 255, 255), outline=(203, 213, 225))
        tdraw.text((22, 19), label, fill=(30, 41, 59), font=font)

        # Orientation triad on Isometric view
        if idx == 0:
            cd = cam_dir / np.linalg.norm(cam_dir)
            r_vec, u_vec, _ = _camera_basis(center + cd * half_span * 3.8, center, up_hint)
            _draw_triad(tdraw, half - 44, 48, r_vec, u_vec, length=22.0)

        gx = (idx % 2) * half
        gy = (idx // 2) * half
        canvas.paste(tile, (gx, gy))

    cdraw = ImageDraw.Draw(canvas)
    cdraw.line([(half, 0), (half, image_size)], fill=(203, 213, 225), width=2)
    cdraw.line([(0, half), (image_size, half)], fill=(203, 213, 225), width=2)

    dims = bbox_mm if (bbox_mm and len(bbox_mm) == 3) else list(bmax - bmin)
    bbox_str = f"BBox: {dims[0]:.1f} x {dims[1]:.1f} x {dims[2]:.1f} mm"
    bw = 20 + len(bbox_str) * 6 + 16
    cdraw.rounded_rectangle(
        [image_size - bw - 12, image_size - 36, image_size - 12, image_size - 10],
        radius=6,
        fill=(255, 255, 255),
        outline=(203, 213, 225),
    )
    cdraw.text((image_size - bw, image_size - 28), bbox_str, fill=(51, 65, 85), font=font)

    output_png.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(output_png)

    return RenderResult(
        ok=True,
        backend_used="software_zbuf",
        output_path=output_png,
        thumbnail_path=saved_thumb,
    )


def render_four_view(
    stl_path: Path,
    output_png: Path,
    *,
    thumbnail_png: Path | None = None,
    image_size: int = 1024,
    prefer_pyvista: bool = True,
    bbox_mm: list[float] | None = None,
) -> RenderResult:
    """
    Render a 1024x1024 2x2 four-view engineering drawing (+ optional isometric thumbnail).
    Uses PyVista when headless rendering is supported, otherwise uses the pixel-exact
    NumPy Z-buffered software CAD rasterizer with zero OpenGL dependency.
    """
    stl_path = Path(stl_path)
    output_png = Path(output_png)
    output_png.parent.mkdir(parents=True, exist_ok=True)

    if prefer_pyvista:
        pv_ok, win_cls = _probe_pyvista_once()
        if pv_ok:
            if _render_with_pyvista_subprocess(stl_path, output_png, thumbnail_png, image_size, bbox_mm, win_cls):
                return RenderResult(
                    ok=True,
                    backend_used="pyvista",
                    output_path=output_png,
                    thumbnail_path=thumbnail_png if (thumbnail_png and thumbnail_png.exists()) else None,
                )

    try:
        return _render_with_software_zbuf(stl_path, output_png, thumbnail_png, image_size, bbox_mm)
    except Exception as exc:
        return RenderResult(
            ok=False,
            backend_used="software_zbuf",
            output_path=output_png,
            error=str(exc),
        )


def render_pose_matched_comparison(
    stl_path: Path,
    ref_image_path: Path,
    output_png: Path,
    *,
    azimuth_deg: float = 35.0,
    elevation_deg: float = 28.0,
    view_type: str = "three_quarter",
    vision_geom: Any = None,
    tile_size: int = 512,
) -> dict[str, Any]:
    """
    Render the CAD model from the estimated reference photo camera pose, compute objective
    Silhouette IoU & visible projected through-hole count, and save a side-by-side comparison PNG.
    """
    import trimesh

    from app.cad.vision_geometry import compute_rendered_silhouette_metrics

    stl_path = Path(stl_path)
    ref_image_path = Path(ref_image_path)
    output_png = Path(output_png)
    output_png.parent.mkdir(parents=True, exist_ok=True)

    mesh = trimesh.load_mesh(str(stl_path), force="mesh")
    if isinstance(mesh, trimesh.Scene):
        mesh = trimesh.util.concatenate(list(mesh.geometry.values()))

    verts = np.asarray(mesh.vertices, dtype=np.float64)
    faces = np.asarray(mesh.faces, dtype=np.int64)
    normals = np.asarray(mesh.face_normals, dtype=np.float64)
    try:
        v_normals = np.asarray(mesh.vertex_normals, dtype=np.float64)
    except Exception:
        v_normals = None
    crease_segs = _extract_feature_edges(mesh, angle_deg=28.0)

    bmin = verts.min(axis=0)
    bmax = verts.max(axis=0)
    center = (bmin + bmax) / 2.0
    half_span = max(float(np.max(bmax - bmin)) / 2.0, 1.0)
    z_floor = float(bmin[2])

    if view_type == "top_down" or elevation_deg >= 78.0:
        cam_dir = np.array([0.0, -0.001, 1.0], dtype=np.float64)
        up_hint = np.array([0.0, 1.0, 0.0], dtype=np.float64)
        use_persp = False
    else:
        az = math.radians(azimuth_deg)
        el = math.radians(max(5.0, min(75.0, elevation_deg)))
        # Convention: azimuth=0 looks from -Y (front); +azimuth rotates toward +X
        cam_dir = np.array(
            [math.cos(el) * math.sin(az), -math.cos(el) * math.cos(az), math.sin(el)],
            dtype=np.float64,
        )
        up_hint = np.array([0.0, 0.0, 1.0], dtype=np.float64)
        use_persp = True

    render_tile = _rasterize_view(
        verts,
        faces,
        normals,
        crease_segs,
        center,
        half_span,
        cam_dir,
        up_hint,
        vertex_normals=v_normals,
        size=tile_size,
        perspective=use_persp,
        draw_grid=(not (view_type == "top_down" or elevation_deg >= 78.0)),
        z_floor=z_floor,
    )

    metrics = compute_rendered_silhouette_metrics(np.asarray(render_tile, dtype=np.uint8), vision_geom)

    # Build clean side-by-side comparison canvas (Left: Reference Photo, Right: Pose-Matched CAD Render)
    canvas = Image.new("RGB", (tile_size * 2, tile_size), (244, 247, 251))
    font = ImageFont.load_default()
    if ref_image_path.exists():
        ref_img = Image.open(ref_image_path).convert("RGB")
        rw, rh = ref_img.size
        s = min(tile_size / float(max(rw, 1)), tile_size / float(max(rh, 1)))
        nw, nh = max(1, int(round(rw * s))), max(1, int(round(rh * s)))
        ref_resized = ref_img.resize((nw, nh), Image.Resampling.LANCZOS)
        ox, oy = (tile_size - nw) // 2, (tile_size - nh) // 2
        canvas.paste(ref_resized, (ox, oy))

    canvas.paste(render_tile, (tile_size, 0))
    draw = ImageDraw.Draw(canvas)
    draw.line([(tile_size, 0), (tile_size, tile_size)], fill=(148, 163, 184), width=2)

    draw.rounded_rectangle([12, 12, 168, 36], radius=6, fill=(255, 255, 255), outline=(203, 213, 225))
    draw.text((20, 19), "Reference Photo", fill=(30, 41, 59), font=font)

    pose_lbl = f"CAD ({view_type}, el={elevation_deg:.0f}deg)"
    pw = 20 + len(pose_lbl) * 6 + 10
    draw.rounded_rectangle([tile_size + 12, 12, tile_size + 12 + pw, 36], radius=6, fill=(255, 255, 255), outline=(203, 213, 225))
    draw.text((tile_size + 20, 19), pose_lbl, fill=(30, 41, 59), font=font)

    iou_val = metrics.get("silhouette_iou")
    hole_cnt = metrics.get("rendered_hole_count", 0)
    stat_str = f"Holes:{hole_cnt}" + (f" | IoU:{iou_val:.2f}" if iou_val is not None else "")
    sw = 20 + len(stat_str) * 6 + 10
    draw.rounded_rectangle(
        [tile_size * 2 - sw - 12, tile_size - 36, tile_size * 2 - 12, tile_size - 10],
        radius=6,
        fill=(255, 255, 255),
        outline=(203, 213, 225),
    )
    draw.text((tile_size * 2 - sw, tile_size - 28), stat_str, fill=(51, 65, 85), font=font)

    canvas.save(output_png)
    metrics["comparison_path"] = str(output_png)
    return metrics


def render_step_filmstrip(
    step_items: list[dict[str, Any]],
    output_png: Path,
    *,
    tile_size: int = 256,
) -> Optional[Path]:
    """
    Seek-CAD inspired Step-wise Visual Feedback (SVF) filmstrip:
    Render up to 4 intermediate construction steps side-by-side with smooth shading and exact bbox labels.
    """
    import trimesh

    valid_steps = [it for it in step_items if it.get("stl_path") and Path(it["stl_path"]).exists()]
    if len(valid_steps) < 2:
        return None
    chosen = valid_steps[:4]
    n = len(chosen)
    canvas = Image.new("RGB", (tile_size * n, tile_size), (244, 247, 251))
    font = ImageFont.load_default()
    cam_dir = np.array([0.75, -0.82, 0.56], dtype=np.float64)
    up_hint = np.array([0.0, 0.0, 1.0], dtype=np.float64)

    for idx, item in enumerate(chosen):
        mesh = trimesh.load_mesh(str(item["stl_path"]), force="mesh")
        if isinstance(mesh, trimesh.Scene):
            mesh = trimesh.util.concatenate(list(mesh.geometry.values()))
        verts = np.asarray(mesh.vertices, dtype=np.float64)
        faces = np.asarray(mesh.faces, dtype=np.int64)
        normals = np.asarray(mesh.face_normals, dtype=np.float64)
        try:
            v_normals = np.asarray(mesh.vertex_normals, dtype=np.float64)
        except Exception:
            v_normals = None
        crease_segs = _extract_feature_edges(mesh, angle_deg=28.0)
        bmin, bmax = verts.min(axis=0), verts.max(axis=0)
        center = (bmin + bmax) / 2.0
        half_span = max(float(np.max(bmax - bmin)) / 2.0, 1.0)
        tile = _rasterize_view(
            verts,
            faces,
            normals,
            crease_segs,
            center,
            half_span,
            cam_dir,
            up_hint,
            vertex_normals=v_normals,
            size=tile_size,
            perspective=True,
            draw_grid=True,
            z_floor=float(bmin[2]),
        )
        td = ImageDraw.Draw(tile)
        lbl = f"Step {idx+1}: {str(item.get('name', ''))[:16]}"
        pw = min(tile_size - 16, 18 + len(lbl) * 6)
        td.rounded_rectangle([8, 8, 8 + pw, 28], radius=5, fill=(255, 255, 255), outline=(203, 213, 225))
        td.text((14, 13), lbl, fill=(30, 41, 59), font=font)

        sz = item.get("size_mm") or list(bmax - bmin)
        sz_txt = f"{sz[0]:.0f}x{sz[1]:.0f}x{sz[2]:.0f}mm"
        td.rounded_rectangle([8, tile_size - 26, 18 + len(sz_txt) * 6, tile_size - 6], radius=4, fill=(255, 255, 255), outline=(203, 213, 225))
        td.text((13, tile_size - 21), sz_txt, fill=(71, 85, 105), font=font)
        canvas.paste(tile, (idx * tile_size, 0))

    draw = ImageDraw.Draw(canvas)
    for i in range(1, n):
        draw.line([(i * tile_size, 0), (i * tile_size, tile_size)], fill=(148, 163, 184), width=2)
    output_png.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(output_png)
    return output_png


def render_pairwise_tournament_canvas(
    ref_image_path: Path,
    cand_a_image: Path,
    cand_b_image: Path,
    output_png: Path,
    *,
    label_a: str = "Candidate A",
    label_b: str = "Candidate B",
    tile_size: int = 440,
) -> Optional[Path]:
    """
    BlenderGym (CVPR 2025) inspired 3-panel Pairwise Tournament canvas:
    [Reference Photo | Candidate A | Candidate B] for direct side-by-side VLM comparison.
    """
    if not (ref_image_path.exists() and cand_a_image.exists() and cand_b_image.exists()):
        return None
    canvas = Image.new("RGB", (tile_size * 3, tile_size), (244, 247, 251))
    font = ImageFont.load_default()

    def _fit_paste(img_p: Path, slot_idx: int, label: str, accent: tuple[int, int, int]) -> None:
        im = Image.open(img_p).convert("RGB")
        # If img is a 2-panel pose_cmp (width == 2*height), crop the right CAD panel so A/B are crisp single panels
        if slot_idx > 0 and im.size[0] >= im.size[1] * 1.8:
            im = im.crop((im.size[0] // 2, 0, im.size[0], im.size[1]))
        w, h = im.size
        s = min(tile_size / float(max(w, 1)), tile_size / float(max(h, 1)))
        nw, nh = max(1, int(round(w * s))), max(1, int(round(h * s)))
        im_r = im.resize((nw, nh), Image.Resampling.LANCZOS)
        ox = slot_idx * tile_size + (tile_size - nw) // 2
        oy = (tile_size - nh) // 2
        canvas.paste(im_r, (ox, oy))
        draw = ImageDraw.Draw(canvas)
        pw = 20 + len(label) * 7
        draw.rounded_rectangle(
            [slot_idx * tile_size + 10, 10, slot_idx * tile_size + 10 + pw, 34],
            radius=6,
            fill=(255, 255, 255),
            outline=accent,
            width=2,
        )
        draw.text((slot_idx * tile_size + 18, 17), label, fill=accent, font=font)

    _fit_paste(ref_image_path, 0, "Reference Photo", (30, 41, 59))
    _fit_paste(cand_a_image, 1, label_a, (37, 99, 235))
    _fit_paste(cand_b_image, 2, label_b, (217, 119, 6))

    draw = ImageDraw.Draw(canvas)
    draw.line([(tile_size, 0), (tile_size, tile_size)], fill=(148, 163, 184), width=2)
    draw.line([(tile_size * 2, 0), (tile_size * 2, tile_size)], fill=(148, 163, 184), width=2)

    output_png.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(output_png)
    return output_png
