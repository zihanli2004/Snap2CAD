"""Isolated subprocess worker that executes CadQuery code, inspects OCCT B-rep, and exports STEP/STL."""

from __future__ import annotations

import argparse
import builtins
import contextlib
import io
import json
import math
import os
import sys
import traceback
from pathlib import Path
from typing import Any


SAFE_BUILTIN_NAMES = (
    "abs",
    "all",
    "any",
    "bool",
    "dict",
    "divmod",
    "enumerate",
    "filter",
    "float",
    "frozenset",
    "int",
    "isinstance",
    "len",
    "list",
    "map",
    "max",
    "min",
    "pow",
    "print",
    "range",
    "reversed",
    "round",
    "set",
    "slice",
    "sorted",
    "str",
    "sum",
    "tuple",
    "zip",
    "Exception",
    "ValueError",
    "TypeError",
    "RuntimeError",
    "ArithmeticError",
    "ZeroDivisionError",
    "IndexError",
    "KeyError",
)

ALLOWED_IMPORT_ROOTS = frozenset({"cadquery", "math", "numpy"})


def _safe_import(name: str, globals_dict: Any = None, locals_dict: Any = None, fromlist: Any = (), level: int = 0) -> Any:
    if level != 0:
        raise ImportError("Relative imports are disallowed in CAD sandbox")
    root = name.split(".")[0]
    if root not in ALLOWED_IMPORT_ROOTS:
        raise ImportError(f"Import of '{name}' is disallowed in CAD sandbox")
    return builtins.__import__(name, globals_dict, locals_dict, fromlist, level)


def _build_restricted_builtins() -> dict[str, Any]:
    safe: dict[str, Any] = {"__import__": _safe_import}
    for name in SAFE_BUILTIN_NAMES:
        if hasattr(builtins, name):
            safe[name] = getattr(builtins, name)
    return safe


def _apply_cpu_limit(cpu_limit_seconds: int) -> None:
    if os.name != "posix":
        return
    try:
        import resource

        resource.setrlimit(resource.RLIMIT_CPU, (cpu_limit_seconds, cpu_limit_seconds + 2))
    except Exception:
        pass


def _normalize_result(raw_result: Any) -> Any:
    """Normalize cq.Workplane / cq.Solid / cq.Compound / cq.Shape / cq.Assembly into a Shape/Compound."""
    import cadquery as cq

    if raw_result is None:
        raise ValueError("变量 `result` 为 None")

    if isinstance(raw_result, cq.Assembly):
        return raw_result.toCompound()

    if isinstance(raw_result, cq.Workplane):
        vals = raw_result.vals()
        if not vals:
            raise ValueError("`result` Workplane 不包含任何几何实体")
        if len(vals) == 1:
            return vals[0]
        return cq.Compound.makeCompound(vals)

    if isinstance(raw_result, cq.Shape):
        return raw_result

    raise TypeError(
        f"`result` 类型不受支持 ({type(raw_result).__name__})，需为 Workplane / Solid / Compound / Assembly"
    )


def _inspect_shape(shape: Any) -> dict[str, Any]:
    """Extract comprehensive OCCT B-rep validity, topology, volume, and bounding-box diagnostics."""
    import cadquery as cq

    solids = shape.Solids() if hasattr(shape, "Solids") else []
    if not solids and isinstance(shape, cq.Solid):
        solids = [shape]

    solid_count = len(solids)
    invalid_solid_indices: list[int] = []
    total_volume = 0.0
    total_area = 0.0
    solids_detail: list[dict[str, Any]] = []

    for idx, s in enumerate(solids):
        s_vol = 0.0
        try:
            if not s.isValid():
                invalid_solid_indices.append(idx)
        except Exception:
            invalid_solid_indices.append(idx)
        try:
            s_vol = float(s.Volume())
            total_volume += s_vol
        except Exception:
            pass
        try:
            total_area += float(s.Area())
        except Exception:
            pass
        if solid_count > 1:
            try:
                sbb = s.BoundingBox()
                solids_detail.append(
                    {
                        "volume_mm3": round(s_vol, 2) if math.isfinite(s_vol) else 0.0,
                        "bbox_min_mm": [round(float(sbb.xmin), 2), round(float(sbb.ymin), 2), round(float(sbb.zmin), 2)],
                        "bbox_max_mm": [round(float(sbb.xmax), 2), round(float(sbb.ymax), 2), round(float(sbb.zmax), 2)],
                        "size_mm": [round(float(sbb.xlen), 2), round(float(sbb.ylen), 2), round(float(sbb.zlen), 2)],
                    }
                )
            except Exception:
                pass

    if solids_detail:
        solids_detail.sort(key=lambda item: item["volume_mm3"], reverse=True)

    shape_valid = False
    try:
        shape_valid = bool(shape.isValid())
    except Exception:
        shape_valid = False

    # Deeper OCCT BRepCheck_Analyzer check when available
    brep_analyzer_ok = shape_valid
    try:
        from OCP.BRepCheck import BRepCheck_Analyzer

        analyzer = BRepCheck_Analyzer(shape.wrapped)
        brep_analyzer_ok = bool(analyzer.IsValid())
    except Exception:
        pass

    bb = shape.BoundingBox()
    bbox_x = float(bb.xlen)
    bbox_y = float(bb.ylen)
    bbox_z = float(bb.zlen)

    if total_volume <= 0.0 and hasattr(shape, "Volume"):
        try:
            total_volume = float(shape.Volume())
        except Exception:
            pass

    if total_area <= 0.0 and hasattr(shape, "Area"):
        try:
            total_area = float(shape.Area())
        except Exception:
            pass

    com = [0.0, 0.0, 0.0]
    try:
        c = shape.CenterOfMass() if hasattr(shape, "CenterOfMass") else shape.Center()
        com = [round(float(c.x), 3), round(float(c.y), 3), round(float(c.z), 3)]
    except Exception:
        pass

    face_count = len(shape.Faces()) if hasattr(shape, "Faces") else 0
    edge_count = len(shape.Edges()) if hasattr(shape, "Edges") else 0
    shell_count = len(shape.Shells()) if hasattr(shape, "Shells") else 0

    # Topological through-hole / cutout loop inspection on B-rep faces
    max_face_inner_wires = 0
    total_face_inner_wires = 0
    if hasattr(shape, "Faces"):
        for f in shape.Faces():
            try:
                iw_count = len(f.innerWires())
                if iw_count > 0:
                    total_face_inner_wires += iw_count
                    if iw_count > max_face_inner_wires:
                        max_face_inner_wires = iw_count
            except Exception:
                pass

    is_valid_brep = (
        solid_count >= 1
        and len(invalid_solid_indices) == 0
        and shape_valid
        and brep_analyzer_ok
        and math.isfinite(total_volume)
        and total_volume > 1e-2
    )

    info: dict[str, Any] = {
        "is_valid_brep": is_valid_brep,
        "shape_valid": shape_valid,
        "brep_analyzer_ok": brep_analyzer_ok,
        "solid_count": solid_count,
        "invalid_solid_count": len(invalid_solid_indices),
        "face_count": face_count,
        "edge_count": edge_count,
        "shell_count": shell_count,
        "max_face_inner_wires": max_face_inner_wires,
        "total_face_inner_wires": total_face_inner_wires,
        "volume_mm3": round(total_volume, 3) if math.isfinite(total_volume) else 0.0,
        "surface_area_mm2": round(total_area, 3) if math.isfinite(total_area) else 0.0,
        "bbox_mm": [round(bbox_x, 3), round(bbox_y, 3), round(bbox_z, 3)],
        "bbox_min_mm": [round(float(bb.xmin), 3), round(float(bb.ymin), 3), round(float(bb.zmin), 3)],
        "bbox_max_mm": [round(float(bb.xmax), 3), round(float(bb.ymax), 3), round(float(bb.zmax), 3)],
        "center_of_mass_mm": com,
    }
    if solids_detail:
        info["solids_detail"] = solids_detail[:8]
    return info


def _format_short_traceback(exc: BaseException, script_name: str = "model.py") -> str:
    tb_lines = traceback.format_exception(type(exc), exc, exc.__traceback__)
    filtered = [ln for ln in tb_lines if "runner_worker.py" not in ln]
    text = "".join(filtered if len(filtered) > 1 else tb_lines).strip()
    if len(text) > 1600:
        text = text[-1600:]
    return text


def _install_boolean_auditor(script_filename: str) -> list[dict[str, Any]]:
    """
    Instrument cq.Workplane.cut to detect silent zero-volume cuts (e.g., cutters floating in empty air
    after a rotated plate coordinate mistake). Zero overhead on valid geometry.
    """
    import cadquery as cq

    noop_cuts: list[dict[str, Any]] = []
    orig_cut = cq.Workplane.cut
    state = {"active": False}

    def _safe_wp_volume(wp: Any) -> float | None:
        try:
            solids = wp.solids().vals()
            if not solids:
                return None
            return float(sum(s.Volume() for s in solids))
        except Exception:
            return None

    def _find_script_line() -> int:
        try:
            frame = sys._getframe(1)
            while frame is not None:
                if frame.f_code.co_filename == script_filename:
                    return int(frame.f_lineno)
                frame = frame.f_back
        except Exception:
            pass
        return 0

    def audited_cut(self: Any, toCut: Any, *args: Any, **kwargs: Any) -> Any:
        if state["active"]:
            return orig_cut(self, toCut, *args, **kwargs)
        state["active"] = True
        try:
            v_before = _safe_wp_volume(self)
            res = orig_cut(self, toCut, *args, **kwargs)
            if v_before is not None and v_before > 1.0:
                v_after = _safe_wp_volume(res)
                if v_after is not None and abs(v_before - v_after) < 1e-2:
                    lineno = _find_script_line()
                    noop_cuts.append(
                        {
                            "line": lineno,
                            "vol_before_mm3": round(v_before, 2),
                            "vol_removed_mm3": 0.0,
                            "message": (
                                f"第 {lineno} 行 `.cut()` 切除了 0.00 mm³（切刀完全悬空未与目标实体相交！"
                                "请检查切刀平面法向、坐标偏移，或先在平坦局部平面切孔再统一旋转装配）"
                                if lineno
                                else "检测到一次 `.cut()` 切除了 0.00 mm³（切刀悬空未接触主体）"
                            ),
                        }
                    )
            return res
        finally:
            state["active"] = False

    cq.Workplane.cut = audited_cut
    return noop_cuts


def _make_geometry_query_tools() -> dict[str, Any]:
    """
    CAD-Assistant inspired deterministic OCCT geometry query toolkit injected into sandbox:
    - `surface_z_at(shape, x, y, side='top')` -> exact B-rep Z coordinate at (x, y)
    - `bbox_of(shape)` -> dict with xmin/xmax/ymin/ymax/zmin/zmax/xlen/ylen/zlen
    - `center_of(shape)` -> (cx, cy, cz) bounding-box center tuple
    - `measure_clearance(shape_a, shape_b)` -> exact OCCT minimum distance in mm (0.0 if intersecting/touching)
    """
    import cadquery as cq

    def surface_z_at(shape_or_wp: Any, x: float, y: float, side: str = "top") -> float:
        shape = _normalize_result(shape_or_wp)
        bb = shape.BoundingBox()
        z_lo = float(bb.zmin) - 5.0
        z_hi = float(bb.zmax) + 5.0
        probe = (
            cq.Workplane("XY")
            .workplane(offset=z_lo)
            .center(float(x), float(y))
            .circle(0.35)
            .extrude(max(z_hi - z_lo, 10.0))
        )
        inter = cq.Workplane(obj=shape).intersect(probe)
        vals = inter.vals()
        if not vals:
            return float(bb.zmax if side == "top" else bb.zmin)
        ibb = inter.val().BoundingBox()
        return float(ibb.zmax if side == "top" else ibb.zmin)

    def bbox_of(shape_or_wp: Any) -> dict[str, float]:
        shape = _normalize_result(shape_or_wp)
        bb = shape.BoundingBox()
        return {
            "xmin": round(float(bb.xmin), 3),
            "xmax": round(float(bb.xmax), 3),
            "ymin": round(float(bb.ymin), 3),
            "ymax": round(float(bb.ymax), 3),
            "zmin": round(float(bb.zmin), 3),
            "zmax": round(float(bb.zmax), 3),
            "xlen": round(float(bb.xlen), 3),
            "ylen": round(float(bb.ylen), 3),
            "zlen": round(float(bb.zlen), 3),
        }

    def center_of(shape_or_wp: Any) -> tuple[float, float, float]:
        shape = _normalize_result(shape_or_wp)
        bb = shape.BoundingBox()
        return (
            round(0.5 * (float(bb.xmin) + float(bb.xmax)), 3),
            round(0.5 * (float(bb.ymin) + float(bb.ymax)), 3),
            round(0.5 * (float(bb.zmin) + float(bb.zmax)), 3),
        )

    def measure_clearance(shape_a: Any, shape_b: Any) -> float:
        sa = _normalize_result(shape_a)
        sb = _normalize_result(shape_b)
        try:
            from OCP.BRepExtrema import BRepExtrema_DistShapeShape

            dist_tool = BRepExtrema_DistShapeShape(sa.wrapped, sb.wrapped)
            dist_tool.Perform()
            if dist_tool.IsDone():
                return round(float(dist_tool.Value()), 4)
        except Exception:
            pass
        # Fallback: bounding-box gap estimate
        ba, bb = sa.BoundingBox(), sb.BoundingBox()
        dx = max(0.0, max(ba.xmin - bb.xmax, bb.xmin - ba.xmax))
        dy = max(0.0, max(ba.ymin - bb.ymax, bb.ymin - ba.ymax))
        dz = max(0.0, max(ba.zmin - bb.zmax, bb.zmin - ba.zmax))
        return round(math.sqrt(dx * dx + dy * dy + dz * dz), 4)

    return {
        "surface_z_at": surface_z_at,
        "bbox_of": bbox_of,
        "center_of": center_of,
        "measure_clearance": measure_clearance,
    }


def _extract_parts_and_svf_steps(
    exec_globals: dict[str, Any],
    final_shape: Any,
    out_dir: Path,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """
    CAD-Assistant `solid_recognizer` + Seek-CAD `SVF` intermediate checkpoint extractor:
    Inspects named intermediate Workplane/Shape variables in execution order, serializes their
    exact 3D BBox/volume/holes to JSON (`parts_report`), and exports up to 4 milestone STLs.
    """
    import cadquery as cq

    ignore_tokens = ("cut", "tool", "hole", "slot", "probe", "tmp", "temp", "dummy")
    parts_report: list[dict[str, Any]] = []
    milestone_candidates: list[tuple[str, Any, dict[str, Any]]] = []
    seen_sigs: set[tuple[float, float, float, float]] = set()

    final_vol = 0.0
    final_sz = (0.0, 0.0, 0.0)
    try:
        fbb = final_shape.BoundingBox()
        final_vol = float(final_shape.Volume()) if hasattr(final_shape, "Volume") else 0.0
        final_sz = (round(float(fbb.xlen), 0), round(float(fbb.ylen), 0), round(float(fbb.zlen), 0))
    except Exception:
        pass
    final_sig = (round(final_vol, -1), final_sz[0], final_sz[1], final_sz[2])

    for var_name, val in exec_globals.items():
        if var_name.startswith("_") or var_name == "result":
            continue
        low = var_name.lower()
        if any(tok in low for tok in ignore_tokens):
            continue
        if not isinstance(val, (cq.Workplane, cq.Solid, cq.Compound, cq.Assembly)):
            continue
        try:
            shp = _normalize_result(val)
            solids = shp.Solids() if hasattr(shp, "Solids") else ([shp] if isinstance(shp, cq.Solid) else [])
            if not solids:
                continue
            vol = float(sum(s.Volume() for s in solids))
            if not math.isfinite(vol) or vol < 1.0:
                continue
            bb = shp.BoundingBox()
            max_iw = 0
            if hasattr(shp, "Faces"):
                for f in shp.Faces():
                    try:
                        iw = len(f.innerWires())
                        if iw > max_iw:
                            max_iw = iw
                    except Exception:
                        pass
            info = {
                "name": var_name,
                "solid_count": len(solids),
                "volume_mm3": round(vol, 1),
                "size_mm": [round(float(bb.xlen), 1), round(float(bb.ylen), 1), round(float(bb.zlen), 1)],
                "bbox_min_mm": [round(float(bb.xmin), 1), round(float(bb.ymin), 1), round(float(bb.zmin), 1)],
                "bbox_max_mm": [round(float(bb.xmax), 1), round(float(bb.ymax), 1), round(float(bb.zmax), 1)],
                "max_face_inner_wires": max_iw,
            }
            parts_report.append(info)
            sig = (round(vol, -1), round(float(bb.xlen), 0), round(float(bb.ylen), 0), round(float(bb.zlen), 0))
            if sig not in seen_sigs and sig != final_sig:
                seen_sigs.add(sig)
                milestone_candidates.append((var_name, shp, info))
        except Exception:
            continue

    # Select up to 3 intermediate milestones + final result = up to 4 SVF filmstrip stages
    svf_steps: list[dict[str, Any]] = []
    if len(milestone_candidates) >= 1:
        picked = milestone_candidates[:2] + (milestone_candidates[-1:] if len(milestone_candidates) > 2 else [])
        # Deduplicate while preserving order
        unique_picked: list[tuple[str, Any, dict[str, Any]]] = []
        seen_names: set[str] = set()
        for nm, shp, inf in picked:
            if nm not in seen_names:
                seen_names.add(nm)
                unique_picked.append((nm, shp, inf))

        svf_dir = out_dir / "svf_steps"
        svf_dir.mkdir(parents=True, exist_ok=True)
        for idx, (nm, shp, inf) in enumerate(unique_picked[:3], start=1):
            step_stl = svf_dir / f"step_{idx}_{nm}.stl"
            try:
                max_d = max(inf["size_mm"]) if inf["size_mm"] else 100.0
                cq.exporters.export(
                    shp,
                    str(step_stl),
                    exportType="STL",
                    tolerance=max(0.08, min(0.45, max_d / 350.0)),
                    angularTolerance=0.18,
                )
                svf_steps.append({"name": nm, "stl_path": str(step_stl), "size_mm": inf["size_mm"]})
            except Exception:
                pass

    return parts_report[:10], svf_steps


def main() -> int:
    parser = argparse.ArgumentParser(description="Isolated CadQuery execution worker")
    parser.add_argument("--script", required=True, type=Path)
    parser.add_argument("--out-dir", required=True, type=Path)
    parser.add_argument("--cpu-limit", type=int, default=17)
    args = parser.parse_args()

    out_dir: Path = args.out_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    diag_path = out_dir / "diagnostics.json"

    _apply_cpu_limit(args.cpu_limit)

    payload: dict[str, Any] = {"ok": False}
    try:
        code = args.script.read_text(encoding="utf-8")
        noop_cuts = _install_boolean_auditor(str(args.script.name))
        exec_globals: dict[str, Any] = {
            "__builtins__": _build_restricted_builtins(),
            "__name__": "__main__",
            **_make_geometry_query_tools(),
        }
        compiled = compile(code, str(args.script.name), "exec")
        stdout_buf = io.StringIO()
        with contextlib.redirect_stdout(stdout_buf):
            exec(compiled, exec_globals, exec_globals)
        script_stdout = stdout_buf.getvalue().strip()

        if "result" not in exec_globals:
            raise ValueError("脚本执行完毕后未定义全局变量 `result`")

        import cadquery as cq

        shape = _normalize_result(exec_globals["result"])
        diagnostics = _inspect_shape(shape)
        if noop_cuts:
            diagnostics["noop_cuts"] = noop_cuts[:6]
        parts_report, svf_steps = _extract_parts_and_svf_steps(exec_globals, shape, out_dir)
        if parts_report:
            diagnostics["parts_report"] = parts_report
        if script_stdout:
            diagnostics["script_stdout"] = script_stdout[-1000:]
            warn_lines = [
                ln.strip()
                for ln in script_stdout.splitlines()
                if any(
                    tok in ln.lower()
                    for tok in ("fail", "error", "exception", "fallback", "skip", "失败", "报错", "异常", "跳过")
                )
            ]
            if warn_lines:
                diagnostics["runtime_warnings"] = warn_lines[:5]

        if diagnostics["solid_count"] < 1:
            raise ValueError("建模结果未生成有效实体 (solid_count == 0)")

        step_path = out_dir / "model.step"
        stl_path = out_dir / "model.stl"

        cq.exporters.export(shape, str(step_path), exportType="STEP")
        # Crisp adaptive tessellation for smooth curved shells (mice/bowls) & clean fillets
        max_dim = max(diagnostics["bbox_mm"]) if diagnostics["bbox_mm"] else 100.0
        lin_tol = max(0.03, min(0.22, max_dim / 900.0))
        cq.exporters.export(
            shape,
            str(stl_path),
            exportType="STL",
            tolerance=lin_tol,
            angularTolerance=0.09,
        )
        if svf_steps:
            svf_steps.append({"name": "final_result", "stl_path": str(stl_path), "size_mm": diagnostics["bbox_mm"]})
            diagnostics["svf_steps"] = svf_steps

        payload = {
            "ok": True,
            "diagnostics": diagnostics,
        }
        diag_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        return 0

    except Exception as exc:
        payload = {
            "ok": False,
            "error_type": type(exc).__name__,
            "error_message": str(exc),
            "traceback_short": _format_short_traceback(exc),
        }
        diag_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        return 1


if __name__ == "__main__":
    sys.exit(main())
