"""Derivative-free numerical parameter optimizer & multi-candidate 3D geometric consensus utilities.

Provides two deterministic, zero-LLM-call algorithmic upgrades:
1. `optimize_cad_params_numerically`: Coordinate pattern search over top primary dimensional `PARAMS`
   using AST parameter patching + fast CadQuery sandbox execution + pose-matched Silhouette IoU evaluation,
   strictly guarded by non-regression topological & hard-dimension invariants.
2. `compute_candidate_geometric_consensus`: Verifier-free multi-candidate 3D geometric agreement
   (NeurIPS 2025 consensus selection inspired) via normalized ICP-aligned Chamfer similarity between
   compiled candidate STLs.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

import numpy as np
from scipy.spatial import cKDTree

from app.cad.exporter import update_params_in_code
from app.cad.renderer import render_pose_matched_comparison
from app.cad.sandbox import SandboxExecutionResult, run_cad_code
from app.cad.validator import ValidationResult, validate_geometry
from app.schemas.geometry import ObjectPlan


# Parameter key patterns considered primary geometric shape/proportion knobs (vs counts/fillets/angles)
_PRIMARY_DIM_TOKENS = (
    "width",
    "depth",
    "length",
    "height",
    "diameter",
    "dia",
    "radius",
    "thickness",
    "span",
    "size",
)
_EXCLUDED_OPT_TOKENS = (
    "count",
    "num",
    "fillet",
    "chamfer",
    "bevel",
    "angle",
    "deg",
    "tilt",
    "tol",
    "clearance",
    "step",
    "inlay",
)


@dataclass
class ParamOptOutcome:
    improved: bool
    code: str
    params: dict[str, float | int]
    sandbox_res: Optional[SandboxExecutionResult] = None
    validation: Optional[ValidationResult] = None
    objective_metrics: dict[str, Any] = field(default_factory=dict)
    baseline_iou: float = 0.0
    final_iou: float = 0.0
    evals_used: int = 0
    param_changes: dict[str, list[float]] = field(default_factory=dict)


def _select_optimizable_keys(
    params: dict[str, float | int],
    hard_dims: dict[str, float],
    max_keys: int = 3,
) -> list[str]:
    """Pick up to `max_keys` primary continuous dimension keys safe to optimize numerically."""
    hard_keys_low = {k.lower() for k in (hard_dims or {}).keys()}
    scored: list[tuple[float, str]] = []
    for k, v in params.items():
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            continue
        fv = float(v)
        if fv <= 1.0 or not math.isfinite(fv):
            continue
        kl = k.lower()
        if any(ex in kl for ex in _EXCLUDED_OPT_TOKENS):
            continue
        # Do not drift user-supplied hard dimensions
        if kl in hard_keys_low:
            continue
        if any(tok in kl for tok in _PRIMARY_DIM_TOKENS):
            # Prioritize macro body/plate/overall dimensions over micro features
            macro_bonus = 2.0 if any(m in kl for m in ("body", "main", "total", "overall", "plate", "base", "width", "height", "length", "depth", "diameter")) else 0.5
            # Slightly prefer larger dimensions (higher visual leverage)
            size_bonus = min(1.5, math.log10(max(fv, 1.0)) * 0.6)
            scored.append((macro_bonus + size_bonus, k))

    scored.sort(key=lambda item: item[0], reverse=True)
    return [k for _, k in scored[:max_keys]]


def optimize_cad_params_numerically(
    *,
    base_code: str,
    base_params: dict[str, float | int],
    base_val: ValidationResult,
    base_obj_metrics: dict[str, Any],
    plan: ObjectPlan,
    ref_image_path: Path,
    vision_geom: Any,
    work_dir: Path,
    max_evals: int = 6,
    timeout_seconds: int = 12,
) -> ParamOptOutcome:
    """
    Derivative-free coordinate pattern search over top primary continuous PARAMS
    to maximize pose-matched Silhouette IoU while strictly preserving B-rep & hole topology.
    """
    base_iou = base_obj_metrics.get("silhouette_iou")
    if (
        max_evals <= 0
        or base_iou is None
        or not base_val.is_valid_brep
        or base_val.disconnected_solids
        or vision_geom is None
        or not getattr(vision_geom, "ok", False)
        or getattr(vision_geom, "confidence", 0.0) < 0.55
        or float(base_iou) >= 0.91
    ):
        return ParamOptOutcome(
            improved=False,
            code=base_code,
            params=dict(base_params),
            baseline_iou=float(base_iou or 0.0),
            final_iou=float(base_iou or 0.0),
        )

    opt_keys = _select_optimizable_keys(base_params, plan.hard_dimensions_mm, max_keys=3)
    if not opt_keys:
        return ParamOptOutcome(
            improved=False,
            code=base_code,
            params=dict(base_params),
            baseline_iou=float(base_iou),
            final_iou=float(base_iou),
        )

    def _objective(iou_val: float, val: ValidationResult) -> float:
        err_pen = min(val.mean_rel_error, 0.5) * (0.45 if val.scale_mode == "hard" else 0.12)
        return float(iou_val) - err_pen

    best_code = base_code
    best_params = dict(base_params)
    best_val = base_val
    best_sb: Optional[SandboxExecutionResult] = None
    best_obj_metrics = dict(base_obj_metrics)
    best_iou = float(base_iou)
    best_score = _objective(best_iou, base_val)
    baseline_holes = max(base_val.max_face_inner_wires, int(base_obj_metrics.get("rendered_hole_count") or 0))

    opt_root = work_dir / "param_opt"
    opt_root.mkdir(parents=True, exist_ok=True)
    evals_used = 0
    step_frac = 0.14

    for key in opt_keys:
        if evals_used >= max_evals:
            break
        cur_val = float(best_params[key])
        key_improved = False

        for direction in (1.0, -1.0):
            if evals_used >= max_evals:
                break
            cand_val = round(cur_val * (1.0 + direction * step_frac), 2)
            if cand_val <= 0.8 or abs(cand_val - cur_val) < 0.2:
                continue

            try:
                cand_code, diffs = update_params_in_code(best_code, {key: cand_val})
            except Exception:
                continue
            if not diffs:
                continue

            evals_used += 1
            edir = opt_root / f"eval_{evals_used}_{key}"
            sb = run_cad_code(cand_code, edir, timeout_seconds=timeout_seconds, export_glb=False)
            if not sb.ok or not sb.stl_path:
                continue

            val = validate_geometry(
                sb.diagnostics,
                hard_dimensions_mm=plan.hard_dimensions_mm,
                estimated_dimensions_mm=plan.estimated_dimensions_mm,
                is_multi_part=plan.is_multi_part,
                params=sb.params,
                expected_through_holes=plan.expected_through_holes,
                modeling_paradigm=plan.modeling_paradigm,
            )
            # Strict topological non-regression guards
            if not val.is_valid_brep or val.disconnected_solids or len(val.noop_cuts) > 0:
                continue
            if plan.hard_dimensions_mm and not val.dimension_ok:
                continue

            try:
                obj_m = render_pose_matched_comparison(
                    sb.stl_path,
                    ref_image_path,
                    edir / "pose_cmp.png",
                    azimuth_deg=plan.camera_pose.azimuth_deg,
                    elevation_deg=plan.camera_pose.elevation_deg,
                    view_type=plan.camera_pose.view_type,
                    vision_geom=vision_geom,
                    tile_size=320,
                )
            except Exception:
                continue

            cand_iou = obj_m.get("silhouette_iou")
            if cand_iou is None:
                continue
            cand_holes = max(val.max_face_inner_wires, int(obj_m.get("rendered_hole_count") or 0))
            if baseline_holes > 0 and cand_holes < baseline_holes:
                continue

            cand_score = _objective(float(cand_iou), val)
            if cand_score > best_score + 0.012:
                best_score = cand_score
                best_iou = float(cand_iou)
                best_code = cand_code
                best_params = dict(sb.params or best_params)
                best_params[key] = cand_val
                best_val = val
                best_sb = sb
                best_obj_metrics = obj_m
                key_improved = True
                break  # Move to next coordinate once direction improves

        if not key_improved:
            continue

    improved = best_sb is not None and (best_iou >= float(base_iou) + 0.015)
    changes: dict[str, list[float]] = {}
    if improved:
        for k, v in best_params.items():
            if k in base_params and abs(float(v) - float(base_params[k])) > 1e-3:
                changes[k] = [round(float(base_params[k]), 2), round(float(v), 2)]

    return ParamOptOutcome(
        improved=improved,
        code=best_code if improved else base_code,
        params=best_params if improved else dict(base_params),
        sandbox_res=best_sb if improved else None,
        validation=best_val if improved else None,
        objective_metrics=best_obj_metrics if improved else dict(base_obj_metrics),
        baseline_iou=float(base_iou),
        final_iou=best_iou if improved else float(base_iou),
        evals_used=evals_used,
        param_changes=changes,
    )


def _sample_normalized_points(stl_path: Path, n_points: int = 1024) -> Optional[np.ndarray]:
    """Load STL and sample unit-radius centered surface point cloud for fast consensus matching."""
    import trimesh

    try:
        mesh = trimesh.load_mesh(str(stl_path), force="mesh")
        if isinstance(mesh, trimesh.Scene):
            geoms = list(mesh.geometry.values())
            if not geoms:
                return None
            mesh = trimesh.util.concatenate(geoms)
        if len(mesh.faces) == 0:
            return None
        pts, _ = trimesh.sample.sample_surface(mesh, n_points)
        pts = np.asarray(pts, dtype=np.float64)
        center = 0.5 * (pts.min(axis=0) + pts.max(axis=0))
        pts = pts - center
        scale = float(np.max(np.linalg.norm(pts, axis=1)))
        if scale < 1e-6:
            return None
        return pts / scale
    except Exception:
        return None


def _fast_sym_chamfer_l1(a: np.ndarray, b: np.ndarray) -> float:
    """Symmetric L1 Chamfer Distance over 4 Z-axis 90-deg rotations (fast consensus proxy)."""
    best = float("inf")
    tree_b = cKDTree(b)
    for k in range(4):
        if k == 0:
            ar = a
        elif k == 1:
            ar = np.column_stack([-a[:, 1], a[:, 0], a[:, 2]])
        elif k == 2:
            ar = np.column_stack([-a[:, 0], -a[:, 1], a[:, 2]])
        else:
            ar = np.column_stack([a[:, 1], -a[:, 0], a[:, 2]])
        d_ab, _ = tree_b.query(ar, k=1)
        tree_a = cKDTree(ar)
        d_ba, _ = tree_a.query(b, k=1)
        cd = 0.5 * (float(np.mean(d_ab)) + float(np.mean(d_ba)))
        if cd < best:
            best = cd
    return best


def compute_candidate_geometric_consensus(stl_paths: list[Path]) -> list[float]:
    """
    Compute Verifier-Free 3D Geometric Consensus score in [0, 1] for each candidate STL
    based on average normalized Chamfer agreement with all peer candidates.
    Higher score indicates stronger multi-sample geometric consensus.
    """
    n = len(stl_paths)
    if n < 2:
        return [1.0] * n

    clouds = [_sample_normalized_points(p, n_points=768) for p in stl_paths]
    sims = np.zeros((n, n), dtype=np.float64)
    for i in range(n):
        for j in range(i + 1, n):
            if clouds[i] is None or clouds[j] is None:
                continue
            cd = _fast_sym_chamfer_l1(clouds[i], clouds[j])  # type: ignore[arg-type]
            # Convert normalized L1 CD (~0.02..0.40) into smooth similarity in (0, 1]
            sim = math.exp(-3.5 * cd)
            sims[i, j] = sim
            sims[j, i] = sim

    scores: list[float] = []
    for i in range(n):
        peer_sims = [sims[i, j] for j in range(n) if j != i and sims[i, j] > 0.0]
        scores.append(round(float(np.mean(peer_sims)) if peer_sims else 0.5, 4))
    return scores
