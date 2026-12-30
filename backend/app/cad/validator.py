"""Multi-dimensional OCCT B-rep geometry, connectivity, and dimension/ratio validator."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


OUTER_DIM_ALIASES = {
    "width": "x_or_y",
    "w": "x_or_y",
    "x": "x",
    "depth": "x_or_y",
    "length": "x_or_y",
    "d": "x_or_y",
    "l": "x_or_y",
    "y": "y",
    "height": "z",
    "h": "z",
    "z": "z",
    "diameter": "diameter",
    "outer_diameter": "diameter",
    "dia": "diameter",
}

WALL_THICKNESS_KEYS = ("wall_thickness", "thickness", "shell_thickness")


@dataclass
class DimensionCheckItem:
    name: str
    target_mm: float
    actual_mm: float
    rel_error: float
    passed: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "target_mm": round(self.target_mm, 2),
            "actual_mm": round(self.actual_mm, 2),
            "rel_error": round(self.rel_error, 4),
            "rel_error_pct": round(self.rel_error * 100.0, 2),
            "passed": self.passed,
        }


@dataclass
class ValidationResult:
    passed: bool
    is_valid_brep: bool
    solid_count: int
    disconnected_solids: bool
    volume_mm3: float
    surface_area_mm2: float
    bbox_mm: list[float]
    scale_mode: str  # "hard" | "soft"
    mean_rel_error: float
    max_rel_error: float
    dimension_ok: bool
    dimension_checks: list[DimensionCheckItem] = field(default_factory=list)
    issues: list[str] = field(default_factory=list)
    suggestions: list[str] = field(default_factory=list)
    solids_detail: list[dict[str, Any]] = field(default_factory=list)
    noop_cuts: list[dict[str, Any]] = field(default_factory=list)
    max_face_inner_wires: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "passed": self.passed,
            "is_valid_brep": self.is_valid_brep,
            "solid_count": self.solid_count,
            "disconnected_solids": self.disconnected_solids,
            "volume_mm3": round(self.volume_mm3, 3),
            "surface_area_mm2": round(self.surface_area_mm2, 3),
            "bbox_mm": [round(v, 2) for v in self.bbox_mm],
            "scale_mode": self.scale_mode,
            "mean_rel_error": round(self.mean_rel_error, 4),
            "mean_rel_error_pct": round(self.mean_rel_error * 100.0, 2),
            "max_rel_error": round(self.max_rel_error, 4),
            "max_rel_error_pct": round(self.max_rel_error * 100.0, 2),
            "dimension_ok": self.dimension_ok,
            "dimension_checks": [item.to_dict() for item in self.dimension_checks],
            "max_face_inner_wires": self.max_face_inner_wires,
            "noop_cuts_count": len(self.noop_cuts),
            "issues": self.issues,
            "suggestions": self.suggestions,
        }

    def format_feedback(self) -> str:
        """Build a concise, numerical repair report for the LLM inner compile/geometry loop."""
        lines = [
            f"- B-rep 合法性: {'通过' if self.is_valid_brep else '失败'}",
            f"- 独立实体数 (solid_count): {self.solid_count}"
            + (" [异常断裂]" if self.disconnected_solids else ""),
            f"- 体积: {self.volume_mm3:.2f} mm³, 包围盒 (X × Y × Z): "
            f"{self.bbox_mm[0]:.2f} × {self.bbox_mm[1]:.2f} × {self.bbox_mm[2]:.2f} mm",
            f"- 尺度校验模式: {'用户实测硬约束' if self.scale_mode == 'hard' else 'AI 估算比例软约束'} "
            f"(平均误差 {self.mean_rel_error * 100:.2f}%, 最大误差 {self.max_rel_error * 100:.2f}%)",
        ]
        if self.dimension_checks:
            lines.append("- 各维度比对明细:")
            for c in self.dimension_checks:
                status = "OK" if c.passed else "超差"
                lines.append(
                    f"  * {c.name}: 目标 {c.target_mm:.2f} mm vs 实际 {c.actual_mm:.2f} mm "
                    f"(误差 {c.rel_error * 100:.2f}%, {status})"
                )
        if self.disconnected_solids and self.solids_detail:
            lines.append("- 分离实体空间坐标诊断（按体积从大到小，请据此精准定位悬空小部件）：")
            for idx, sd in enumerate(self.solids_detail[:6]):
                role_tag = "主体" if idx == 0 else "悬空/脱离部件"
                bmin = sd.get("bbox_min_mm", [0, 0, 0])
                bmax = sd.get("bbox_max_mm", [0, 0, 0])
                sz = sd.get("size_mm", [0, 0, 0])
                lines.append(
                    f"  * solid[{idx}] ({role_tag}): 体积={sd.get('volume_mm3', 0):.1f}mm³, "
                    f"尺寸={sz[0]:.1f}×{sz[1]:.1f}×{sz[2]:.1f}mm, "
                    f"X[{bmin[0]:.1f}..{bmax[0]:.1f}], Y[{bmin[1]:.1f}..{bmax[1]:.1f}], Z[{bmin[2]:.1f}..{bmax[2]:.1f}]"
                )
        if self.issues:
            lines.append("- 存在问题:")
            for issue in self.issues:
                lines.append(f"  * {issue}")
        if self.suggestions:
            lines.append("- 修复建议:")
            for sug in self.suggestions:
                lines.append(f"  * {sug}")
        return "\n".join(lines)


def _clean_dim_dict(raw: dict[str, Any] | None) -> dict[str, float]:
    if not raw:
        return {}
    out: dict[str, float] = {}
    for k, v in raw.items():
        if v is None or v == "":
            continue
        try:
            fv = float(v)
            if fv > 0:
                out[k.strip().lower()] = fv
        except (TypeError, ValueError):
            continue
    return out


def _evaluate_hard_dimensions(
    bbox: list[float],
    hard_dims: dict[str, float],
    threshold: float,
    params: dict[str, float | int] | None = None,
) -> tuple[list[DimensionCheckItem], list[str], list[str]]:
    """
    Compare outer bounding-box targets against actual OCCT bbox with rotation-aware XY matching,
    and cross-check wall_thickness against PARAMS when provided.
    """
    bx, by, bz = bbox
    checks: list[DimensionCheckItem] = []
    issues: list[str] = []
    suggestions: list[str] = []

    # Separate XY, Z, diameter, and feature dimensions
    z_target: tuple[str, float] | None = None
    dia_target: tuple[str, float] | None = None
    xy_targets: list[tuple[str, float]] = []
    wall_target: float | None = None

    for k, val in hard_dims.items():
        if k in WALL_THICKNESS_KEYS:
            wall_target = val
            continue
        role = OUTER_DIM_ALIASES.get(k)
        if role == "z":
            z_target = (k, val)
        elif role == "diameter":
            dia_target = (k, val)
        elif role in ("x", "y", "x_or_y"):
            xy_targets.append((k, val))

    # 1. Height / Z axis
    if z_target is not None:
        name, target = z_target
        err = abs(bz - target) / target
        passed = err <= threshold
        checks.append(DimensionCheckItem(name=f"{name} (Z)", target_mm=target, actual_mm=bz, rel_error=err, passed=passed))
        if not passed:
            issues.append(f"高度 {name} 超差: 目标 {target:.1f}mm，实际 Z={bz:.1f}mm（误差 {err*100:.1f}%）")
            suggestions.append(f"请将 Z 方向总高度调整至 {target:.1f}mm 左右")

    # 2. Diameter -> both X and Y
    if dia_target is not None:
        name, target = dia_target
        actual_xy = (bx + by) / 2.0
        err_x = abs(bx - target) / target
        err_y = abs(by - target) / target
        err = max(err_x, err_y)
        passed = err <= threshold
        checks.append(
            DimensionCheckItem(name=f"{name} (XY均值)", target_mm=target, actual_mm=actual_xy, rel_error=err, passed=passed)
        )
        if not passed:
            issues.append(
                f"直径 {name} 超差: 目标 {target:.1f}mm，实际 X={bx:.1f}mm, Y={by:.1f}mm（最大误差 {err*100:.1f}%）"
            )
            suggestions.append(f"请将回转/圆形外径调整至 {target:.1f}mm")

    # 3. Width / Depth -> optimal permutation against (bx, by) so 90-deg Z rotation never penalizes
    if len(xy_targets) == 1:
        name, target = xy_targets[0]
        # Match against closer of bx/by (or bx if key explicitly says x/width and ambiguity is small)
        if abs(bx - target) <= abs(by - target):
            actual, axis = bx, "X"
        else:
            actual, axis = by, "Y"
        err = abs(actual - target) / target
        passed = err <= threshold
        checks.append(DimensionCheckItem(name=f"{name} ({axis})", target_mm=target, actual_mm=actual, rel_error=err, passed=passed))
        if not passed:
            issues.append(f"尺寸 {name} 超差: 目标 {target:.1f}mm，实际 {axis}={actual:.1f}mm（误差 {err*100:.1f}%）")
            suggestions.append(f"请将 {name} 对应主轴尺寸修正为 {target:.1f}mm")
    elif len(xy_targets) >= 2:
        (n1, t1), (n2, t2) = xy_targets[0], xy_targets[1]
        err_direct = (abs(bx - t1) / t1 + abs(by - t2) / t2) / 2.0
        err_swapped = (abs(by - t1) / t1 + abs(bx - t2) / t2) / 2.0
        if err_direct <= err_swapped:
            pairs = [(f"{n1} (X)", t1, bx), (f"{n2} (Y)", t2, by)]
        else:
            pairs = [(f"{n1} (Y)", t1, by), (f"{n2} (X)", t2, bx)]
        for label, target, actual in pairs:
            err = abs(actual - target) / target
            passed = err <= threshold
            checks.append(DimensionCheckItem(name=label, target_mm=target, actual_mm=actual, rel_error=err, passed=passed))
            if not passed:
                issues.append(f"尺寸 {label} 超差: 目标 {target:.1f}mm，实际 {actual:.1f}mm（误差 {err*100:.1f}%）")
                suggestions.append(f"请修正 {label} 至目标值 {target:.1f}mm")

    # 4. Wall thickness cross-check against PARAMS if available
    if wall_target is not None and params:
        matched_val = None
        matched_key = None
        for pk, pv in params.items():
            if any(tok in pk.lower() for tok in ("wall", "thick")):
                matched_key = pk
                matched_val = float(pv)
                break
        if matched_val is not None and matched_key is not None:
            err = abs(matched_val - wall_target) / wall_target
            passed = err <= max(threshold, 0.08)
            checks.append(
                DimensionCheckItem(
                    name=f"壁厚 ({matched_key})",
                    target_mm=wall_target,
                    actual_mm=matched_val,
                    rel_error=err,
                    passed=passed,
                )
            )
            if not passed:
                issues.append(
                    f"参数壁厚 {matched_key}={matched_val:.2f}mm 与用户输入壁厚 {wall_target:.2f}mm 不符"
                )
                suggestions.append(f"请将 PARAMS['{matched_key}'] 设置为 {wall_target:.2f}")

    return checks, issues, suggestions


def _evaluate_soft_ratios(
    bbox: list[float],
    est_dims: dict[str, float],
    threshold: float,
) -> tuple[list[DimensionCheckItem], list[str], list[str]]:
    """
    Soft prior mode (photo-only without user measurements):
    Compare normalized aspect ratios against ParserAgent's estimated dimensions
    and verify physical sanity bounds (5mm ~ 2000mm).
    """
    checks: list[DimensionCheckItem] = []
    issues: list[str] = []
    suggestions: list[str] = []

    max_actual = max(bbox)
    if max_actual < 5.0 or max_actual > 2000.0:
        issues.append(f"模型物理尺度异常（最大边长 {max_actual:.2f} mm，超出日常器物 5~2000 mm 合理区间）")
        suggestions.append("请统一使用毫米 (mm) 建模，确保模型最大边长位于合理日常实物尺度")

    # Build target 3-vector if available (support common VLM alias prefixes like overall_/total_)
    tx = (
        est_dims.get("width")
        or est_dims.get("overall_width")
        or est_dims.get("total_width")
        or est_dims.get("x")
        or est_dims.get("diameter")
        or est_dims.get("overall_diameter")
        or est_dims.get("outer_diameter")
    )
    ty = (
        est_dims.get("depth")
        or est_dims.get("overall_depth")
        or est_dims.get("length")
        or est_dims.get("overall_length")
        or est_dims.get("total_length")
        or est_dims.get("y")
        or est_dims.get("diameter")
        or est_dims.get("overall_diameter")
        or est_dims.get("outer_diameter")
    )
    tz = (
        est_dims.get("height")
        or est_dims.get("overall_height")
        or est_dims.get("total_height")
        or est_dims.get("z")
    )
    target_vec = [v for v in (tx, ty, tz) if v is not None and v > 0]

    if len(target_vec) == 3:
        # Compare sorted normalized proportions to avoid axis-swap false alarms
        t_sorted = sorted(target_vec, reverse=True)
        a_sorted = sorted(bbox, reverse=True)
        t_max = t_sorted[0]
        a_max = max(a_sorted[0], 1e-6)
        labels = ["长边比例", "中边比例", "短边比例"]
        for lbl, tv, av in zip(labels, t_sorted, a_sorted):
            t_ratio = tv / t_max
            a_ratio = av / a_max
            err = abs(a_ratio - t_ratio) / max(t_ratio, 0.1)
            passed = err <= threshold
            checks.append(
                DimensionCheckItem(
                    name=lbl,
                    target_mm=round(tv, 2),
                    actual_mm=round(av, 2),
                    rel_error=err,
                    passed=passed,
                )
            )
            if not passed:
                issues.append(
                    f"三轴比例 {lbl} 偏差过大: 预期占比 {t_ratio:.2f} vs 实际占比 {a_ratio:.2f}（误差 {err*100:.1f}%）"
                )
        if issues:
            suggestions.append(
                f"请按估算包围盒比例 ({tx:.0f} × {ty:.0f} × {tz:.0f} mm) 调整模型长宽高比例"
            )

    return checks, issues, suggestions


def validate_geometry(
    diagnostics: dict[str, Any],
    *,
    hard_dimensions_mm: dict[str, Any] | None = None,
    estimated_dimensions_mm: dict[str, Any] | None = None,
    is_multi_part: bool = False,
    hard_threshold: float = 0.05,
    soft_threshold: float = 0.15,
    params: dict[str, float | int] | None = None,
    expected_through_holes: int = 0,
    modeling_paradigm: str = "",
) -> ValidationResult:
    """Run full OCCT B-rep, solid connectivity, no-op cut, through-hole topology, and dimension checks."""
    is_valid_brep = bool(diagnostics.get("is_valid_brep", False))
    solid_count = int(diagnostics.get("solid_count", 0))
    volume_mm3 = float(diagnostics.get("volume_mm3", 0.0))
    surface_area_mm2 = float(diagnostics.get("surface_area_mm2", 0.0))
    max_face_inner_wires = int(diagnostics.get("max_face_inner_wires", 0))
    noop_cuts = list(diagnostics.get("noop_cuts") or [])
    bbox = [float(x) for x in diagnostics.get("bbox_mm", [0.0, 0.0, 0.0])]
    if len(bbox) != 3:
        bbox = [0.0, 0.0, 0.0]

    issues: list[str] = []
    suggestions: list[str] = []

    if not is_valid_brep:
        issues.append("OCCT B-rep 几何拓扑校验未通过（可能存在自交面、退化边或非封闭壳体）")
        suggestions.append("请避免共面布尔切割（切割体适当延长超出被切面），并减小或移除易失败的全局 fillet 倒角")

    if volume_mm3 <= 1e-2:
        issues.append(f"实体体积过小或为空 ({volume_mm3:.4f} mm³)")
        suggestions.append("请检查布尔切割是否将主体完全切空，并确保草图闭合拉伸")

    disconnected_solids = (not is_multi_part) and (solid_count > 1)
    solids_detail = diagnostics.get("solids_detail") or []
    if disconnected_solids:
        issues.append(f"单构件模型意外产生 {solid_count} 个分离实体（Disconnected Solids）")
        suggestions.append(
            "请查看上方各分离实体的精确 X/Y/Z 坐标，修正悬空小部件（如按键/滚轮/提手）的位置使其自然嵌入主体 1~3mm 后再 .union()；"
            "【严禁】为了凑单实体而在模型下方添加原图不存在的矩形底板、托盘或连接垫块！"
        )

    if solid_count == 0:
        issues.append("未生成任何三维实体 (solid_count == 0)")

    has_noop_cuts = len(noop_cuts) > 0
    if has_noop_cuts:
        line_counts: dict[int, int] = {}
        for nc in noop_cuts:
            ln = int(nc.get("line") or 0)
            line_counts[ln] = line_counts.get(ln, 0) + 1
        for ln, cnt in list(line_counts.items())[:4]:
            if ln:
                issues.append(
                    f"第 {ln} 行检测到 {cnt} 次 `.cut()` 切除了 0.00 mm³（切刀完全悬空未与目标实体相交！）"
                )
            else:
                issues.append(f"检测到 {cnt} 次 `.cut()` 切除了 0.00 mm³（切刀悬空未接触主体！）")
        suggestions.append(
            "【关键修复】检测到布尔切割切空！严禁先把平板旋转倾斜后再在世界坐标试探性切孔；"
            "必须先在零件平坦局部坐标系（XY/XZ）完成全部开孔/镂空/折弯，最后一步再统一 .rotate().translate() 装配！"
        )

    missing_holes = False
    if (
        expected_through_holes > 0
        and modeling_paradigm in ("planar_2p5d", "sheet_metal_assembly")
        and max_face_inner_wires < expected_through_holes
    ):
        missing_holes = True
        issues.append(
            f"通孔拓扑缺失：预期主体板面至少包含 {expected_through_holes} 个贯通孔/镂空，"
            f"但当前三维实体单一板面最多仅检出 {max_face_inner_wires} 个内环孔洞！"
        )
        suggestions.append(
            "请确认所有贯通孔/镂空槽均已完整穿透板厚，且【绝不要】在切孔后又把另一块实心体 .union() 叠在孔位上把通孔填死！"
            "最稳健做法：先将主体全部实心结构 .union() 完毕，或在同一零件平坦局部平面一次性把全部通孔切穿。"
        )

    runtime_warnings = [str(w).strip() for w in (diagnostics.get("runtime_warnings") or []) if str(w).strip()]
    has_silent_feature_drop = False
    if runtime_warnings:
        has_silent_feature_drop = True
        for rw in runtime_warnings[:3]:
            issues.append(f"核心特征疑似静默失败或被跳过：{rw}")
        suggestions.append("严禁使用 try/except 吞掉主体或附件（如提手、烟囱、滚轮、挡边）的建模报错，请修复根因错误后再执行")

    hard_clean = _clean_dim_dict(hard_dimensions_mm)
    est_clean = _clean_dim_dict(estimated_dimensions_mm)

    # Check if user provided any outer or feature hard constraints
    if hard_clean:
        scale_mode = "hard"
        checks, dim_issues, dim_sugs = _evaluate_hard_dimensions(
            bbox, hard_clean, hard_threshold, params=params
        )
    else:
        scale_mode = "soft"
        checks, dim_issues, dim_sugs = _evaluate_soft_ratios(bbox, est_clean, soft_threshold)

    issues.extend(dim_issues)
    suggestions.extend(dim_sugs)

    if checks:
        mean_err = sum(c.rel_error for c in checks) / len(checks)
        max_err = max(c.rel_error for c in checks)
        dim_ok = all(c.passed for c in checks) and len(dim_issues) == 0
    else:
        mean_err = 0.0
        max_err = 0.0
        dim_ok = len(dim_issues) == 0

    passed = (
        is_valid_brep
        and (not disconnected_solids)
        and (not has_noop_cuts)
        and (not missing_holes)
        and (not has_silent_feature_drop)
        and (volume_mm3 > 1e-2)
        and dim_ok
    )

    return ValidationResult(
        passed=passed,
        is_valid_brep=is_valid_brep,
        solid_count=solid_count,
        disconnected_solids=disconnected_solids,
        volume_mm3=volume_mm3,
        surface_area_mm2=surface_area_mm2,
        bbox_mm=bbox,
        scale_mode=scale_mode,
        mean_rel_error=mean_err,
        max_rel_error=max_err,
        dimension_ok=dim_ok,
        dimension_checks=checks,
        issues=issues,
        suggestions=suggestions,
        solids_detail=solids_detail,
        noop_cuts=noop_cuts,
        max_face_inner_wires=max_face_inner_wires,
    )
