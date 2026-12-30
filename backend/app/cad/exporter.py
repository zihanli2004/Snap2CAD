"""STL -> GLB conversion and AST-based PARAMS extraction & format-preserving write-back."""

from __future__ import annotations

import ast
import math
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np


# Friendly Chinese fallback labels for common CAD parameter names
PARAM_LABEL_MAP: dict[str, tuple[str, str]] = {
    "width": ("总宽度", "mm"),
    "total_width": ("总宽度", "mm"),
    "depth": ("总深度", "mm"),
    "base_depth": ("底座深度", "mm"),
    "length": ("总长度", "mm"),
    "base_length": ("底座长度", "mm"),
    "height": ("总高度", "mm"),
    "total_height": ("总高度", "mm"),
    "back_height": ("背板高度", "mm"),
    "vertical_height": ("竖直高度", "mm"),
    "diameter": ("直径", "mm"),
    "outer_diameter": ("外径", "mm"),
    "inner_diameter": ("内径", "mm"),
    "top_diameter": ("顶部直径", "mm"),
    "bottom_diameter": ("底部直径", "mm"),
    "radius": ("半径", "mm"),
    "wall_thickness": ("壁厚", "mm"),
    "thickness": ("板厚", "mm"),
    "bottom_thickness": ("底厚", "mm"),
    "base_thickness": ("底座厚度", "mm"),
    "fillet_radius": ("圆角半径", "mm"),
    "rim_fillet": ("边缘圆角", "mm"),
    "chamfer": ("倒角尺寸", "mm"),
    "tilt_angle": ("倾斜角度", "°"),
    "angle": ("角度", "°"),
    "hole_diameter": ("孔径", "mm"),
    "hole_spacing": ("孔距", "mm"),
    "hole_spacing_x": ("横向孔距", "mm"),
    "hole_spacing_y": ("纵向孔距", "mm"),
    "hole_count": ("孔数量", "个"),
    "slot_width": ("槽宽", "mm"),
    "slot_height": ("槽高", "mm"),
    "slot_depth": ("槽深", "mm"),
    "lip_depth": ("挡边深度", "mm"),
    "lip_height": ("挡边高度", "mm"),
    "flange_width": ("翼板宽度", "mm"),
    "gusset_thickness": ("加强筋厚度", "mm"),
    "gusset_size": ("加强筋尺寸", "mm"),
    "collar_height": ("阶梯环高度", "mm"),
    "collar_step": ("阶梯外扩", "mm"),
}


@dataclass
class ParamMeta:
    """Structured metadata for a single PARAMS entry, powering dynamic UI controls."""

    key: str
    value: float | int
    label: str
    unit: str
    is_int: bool
    min_val: float
    max_val: float
    step: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "value": self.value,
            "label": self.label,
            "unit": self.unit,
            "is_int": self.is_int,
            "min": self.min_val,
            "max": self.max_val,
            "step": self.step,
        }


def _eval_numeric_node(node: ast.AST) -> float | int | None:
    """Safely evaluate numeric AST literal (including unary +/-)."""
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
        return node.value
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
        inner = _eval_numeric_node(node.operand)
        if inner is not None:
            return +inner if isinstance(node.op, ast.UAdd) else -inner
    return None


def _find_params_dict_node(tree: ast.Module) -> ast.Dict | None:
    """Locate the top-level `PARAMS = { ... }` (or annotated `PARAMS: dict = { ... }`) node."""
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == "PARAMS" and isinstance(node.value, ast.Dict):
                    return node.value
        elif isinstance(node, ast.AnnAssign):
            if isinstance(node.target, ast.Name) and node.target.id == "PARAMS" and isinstance(node.value, ast.Dict):
                return node.value
    return None


def _parse_comment_label_unit(comment: str, key: str) -> tuple[str, str]:
    """Parse inline comment like `# 壁厚 (mm)` into `(label, unit)`."""
    clean = comment.strip().lstrip("#").strip()
    unit = ""
    if clean:
        m = re.search(r"[（(]\s*(mm|cm|deg|°|count|个|ratio|倍)\s*[）)]", clean, re.IGNORECASE)
        if m:
            raw_unit = m.group(1).lower()
            unit = "°" if raw_unit in ("deg", "°") else ("个" if raw_unit in ("count", "个") else raw_unit)
            clean = (clean[: m.start()] + clean[m.end() :]).strip()
        if clean:
            return clean, unit or _infer_unit(key)

    if key in PARAM_LABEL_MAP:
        return PARAM_LABEL_MAP[key]

    human = key.replace("_", " ").title()
    return human, _infer_unit(key)


def _infer_unit(key: str) -> str:
    k = key.lower()
    if any(tok in k for tok in ("angle", "deg", "tilt", "slope")):
        return "°"
    if any(tok in k for tok in ("count", "num", "rows", "cols", "n_", "_n")):
        return "个"
    if any(tok in k for tok in ("ratio", "scale", "factor")):
        return "倍"
    return "mm"


def _infer_bounds(key: str, value: float | int, unit: str, is_int: bool) -> tuple[float, float, float]:
    """Infer sensible UI slider min/max/step bounds for a CAD parameter."""
    k = key.lower()
    v = float(value)
    if is_int and unit == "个":
        lo = max(1, int(v // 2))
        hi = max(int(v * 2) + 2, lo + 4)
        return float(lo), float(hi), 1.0
    if unit == "°":
        lo = max(5.0, round(v - 35.0, 1)) if v > 0 else round(v - 45.0, 1)
        hi = min(175.0, round(v + 35.0, 1)) if v < 180 else round(v + 45.0, 1)
        return lo, hi, 1.0
    if any(tok in k for tok in ("fillet", "chamfer", "bevel")):
        lo = 0.0
        hi = round(max(v * 3.0, 5.0), 1)
        return lo, hi, 0.2
    if any(tok in k for tok in ("wall", "thick")):
        lo = round(max(0.8, v * 0.4), 1)
        hi = round(max(v * 2.5, 10.0), 1)
        return lo, hi, 0.5
    if v <= 0:
        span = max(abs(v), 10.0)
        return round(v - span, 1), round(v + span, 1), 1.0
    lo = round(max(0.5, v * 0.4), 1)
    hi = round(max(v * 2.2, v + 20.0), 1)
    step = 0.5 if v < 20.0 else 1.0
    return lo, hi, step


def extract_params(code: str) -> dict[str, float | int]:
    """Extract top-level numeric `PARAMS` dictionary via AST."""
    tree = ast.parse(code)
    dict_node = _find_params_dict_node(tree)
    if dict_node is None:
        return {}

    params: dict[str, float | int] = {}
    for k_node, v_node in zip(dict_node.keys, dict_node.values):
        if isinstance(k_node, ast.Constant) and isinstance(k_node.value, str):
            val = _eval_numeric_node(v_node)
            if val is not None and math.isfinite(float(val)):
                params[k_node.value] = val
    return params


def extract_params_metadata(code: str) -> list[dict[str, Any]]:
    """Extract PARAMS along with Chinese labels, units, and UI slider bounds."""
    tree = ast.parse(code)
    dict_node = _find_params_dict_node(tree)
    if dict_node is None:
        return []

    lines = code.splitlines()
    result: list[dict[str, Any]] = []
    for k_node, v_node in zip(dict_node.keys, dict_node.values):
        if not (isinstance(k_node, ast.Constant) and isinstance(k_node.value, str)):
            continue
        val = _eval_numeric_node(v_node)
        if val is None or not math.isfinite(float(val)):
            continue

        key = k_node.value
        is_int = isinstance(val, int) and not isinstance(val, bool)
        comment = ""
        line_idx = (v_node.end_lineno or k_node.lineno) - 1
        if 0 <= line_idx < len(lines):
            line = lines[line_idx]
            # Extract trailing `#` comment after the value column
            after_col = v_node.end_col_offset or 0
            tail = line[after_col:]
            if "#" in tail:
                comment = tail[tail.index("#") :]

        label, unit = _parse_comment_label_unit(comment, key)
        lo, hi, step = _infer_bounds(key, val, unit, is_int)
        result.append(
            ParamMeta(
                key=key,
                value=val,
                label=label,
                unit=unit,
                is_int=is_int,
                min_val=lo,
                max_val=hi,
                step=step,
            ).to_dict()
        )
    return result


def update_params_in_code(
    code: str,
    updates: dict[str, float | int],
) -> tuple[str, dict[str, tuple[float | int, float | int]]]:
    """
    Replace target values inside top-level `PARAMS = { ... }` while preserving
    all comments, formatting, and surrounding code via exact AST source spans.
    """
    tree = ast.parse(code)
    dict_node = _find_params_dict_node(tree)
    if dict_node is None:
        raise ValueError("源码中未找到顶层 PARAMS 字典，无法执行参数直改。")

    # Compute byte/char line offsets for exact span replacement
    lines_with_ends = code.splitlines(keepends=True)
    line_starts: list[int] = []
    pos = 0
    for ln in lines_with_ends:
        line_starts.append(pos)
        pos += len(ln)

    def _to_abs_offset(lineno: int, col_offset: int) -> int:
        # AST col_offset is UTF-8 byte offset within the line
        line_bytes = lines_with_ends[lineno - 1].encode("utf-8")
        char_col = len(line_bytes[:col_offset].decode("utf-8"))
        return line_starts[lineno - 1] + char_col

    existing_keys: dict[str, tuple[ast.AST, float | int]] = {}
    for k_node, v_node in zip(dict_node.keys, dict_node.values):
        if isinstance(k_node, ast.Constant) and isinstance(k_node.value, str):
            val = _eval_numeric_node(v_node)
            if val is not None:
                existing_keys[k_node.value] = (v_node, val)

    unknown = [k for k in updates if k not in existing_keys]
    if unknown:
        raise ValueError(f"未知参数名: {', '.join(unknown)}")

    replacements: list[tuple[int, int, str]] = []
    diffs: dict[str, tuple[float | int, float | int]] = {}

    for key, raw_new in updates.items():
        if isinstance(raw_new, bool) or not isinstance(raw_new, (int, float)):
            raise ValueError(f"参数 {key} 必须为数值类型，收到: {type(raw_new).__name__}")
        fval = float(raw_new)
        if not math.isfinite(fval):
            raise ValueError(f"参数 {key} 必须为有限实数")

        v_node, old_val = existing_keys[key]
        # Disallow negative values for physical dimensions/counts unless original was negative or angle
        if fval < 0 and float(old_val) >= 0 and "angle" not in key.lower():
            raise ValueError(f"物理尺寸参数 {key} 不能为负数 ({fval})")
        if fval == 0 and float(old_val) > 0 and not any(t in key.lower() for t in ("fillet", "chamfer", "offset", "angle")):
            raise ValueError(f"关键结构尺寸参数 {key} 必须大于 0")

        was_int = isinstance(old_val, int) and not isinstance(old_val, bool)
        if was_int and float(fval).is_integer():
            new_val: float | int = int(round(fval))
            literal_str = str(new_val)
        else:
            new_val = round(fval, 4)
            literal_str = f"{new_val:.4f}".rstrip("0").rstrip(".")
            if "." not in literal_str:
                literal_str += ".0"

        if float(new_val) != float(old_val):
            diffs[key] = (old_val, new_val)
            start = _to_abs_offset(v_node.lineno, v_node.col_offset)
            end = _to_abs_offset(v_node.end_lineno, v_node.end_col_offset)  # type: ignore[arg-type]
            replacements.append((start, end, literal_str))

    if not replacements:
        return code, diffs

    # Apply replacements from end to start so earlier offsets remain valid
    new_code = code
    for start, end, text in sorted(replacements, key=lambda x: x[0], reverse=True):
        new_code = new_code[:start] + text + new_code[end:]

    # Sanity check the resulting code parses cleanly
    ast.parse(new_code)
    return new_code, diffs


def stl_to_glb(stl_path: Path, glb_path: Path) -> Path:
    """
    Convert an OCCT Z-up millimeter STL mesh into a clean Y-up meter GLB file
    optimized for `@google/model-viewer` with crisp anodized engineering shading.
    """
    import trimesh
    from trimesh.visual.material import PBRMaterial

    mesh = trimesh.load_mesh(str(stl_path), force="mesh")
    if isinstance(mesh, trimesh.Scene):
        geoms = list(mesh.geometry.values())
        if not geoms:
            raise ValueError("STL 网格为空，无法导出 GLB")
        mesh = trimesh.util.concatenate(geoms)

    if len(mesh.faces) == 0:
        raise ValueError("STL 网格不含任何三角面片")

    # 1. Convert mm -> meters (glTF standard units prevent model-viewer camera clipping)
    mesh.apply_scale(0.001)

    # 2. Rotate -90 deg around X axis: OCCT Z-up (X, Y, Z) -> glTF Y-up (X, Z, -Y)
    rot = trimesh.transformations.rotation_matrix(-math.pi / 2.0, [1.0, 0.0, 0.0])
    mesh.apply_transform(rot)

    # 3. Center on X/Z and place bottom strictly on Y = 0 ground plane
    bounds = mesh.bounds
    cx = (bounds[0][0] + bounds[1][0]) / 2.0
    cz = (bounds[0][2] + bounds[1][2]) / 2.0
    min_y = bounds[0][1]
    mesh.apply_translation([-cx, -min_y, -cz])

    # 4. Split vertices by sharp edges so planar CAD faces stay crisp without blobby shading
    mesh.unmerge_vertices()
    mesh.fix_normals()

    # 5. Apply clean industrial anodized cool-grey PBR material
    material = PBRMaterial(
        name="Snap2CAD_Anodized",
        baseColorFactor=[0.75, 0.79, 0.84, 1.0],
        metallicFactor=0.16,
        roughnessFactor=0.44,
        doubleSided=True,
    )
    mesh.visual = trimesh.visual.TextureVisuals(material=material)

    glb_path.parent.mkdir(parents=True, exist_ok=True)
    scene = trimesh.Scene(mesh)
    glb_bytes = scene.export(file_type="glb")
    glb_path.write_bytes(glb_bytes)
    return glb_path
