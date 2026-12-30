"""VerifierAgent: Best-of-N + Pairwise Tournament + Contrastive Memory + SVF + Param-Only Calibration."""

from __future__ import annotations

import hashlib
import json
import shutil
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional

from app.agents.llm_client import MultimodalLLMClient
from app.cad.exporter import extract_params, update_params_in_code
from app.cad.param_optimizer import compute_candidate_geometric_consensus, optimize_cad_params_numerically
from app.cad.renderer import (
    render_four_view,
    render_pairwise_tournament_canvas,
    render_pose_matched_comparison,
    render_step_filmstrip,
)
from app.cad.sandbox import SandboxExecutionResult, diagnose_cad_error_hint, run_cad_code
from app.cad.validator import ValidationResult, validate_geometry
from app.config import Settings, get_settings
from app.schemas.geometry import ObjectPlan, VQGAItemResult, VQGAReport


def _code_fingerprint(code: str) -> str:
    """Compute a normalized fingerprint ignoring blank lines and pure comments to detect no-op edits."""
    effective_lines = [
        ln.rstrip()
        for ln in (code or "").splitlines()
        if ln.strip() and not ln.lstrip().startswith("#")
    ]
    return hashlib.sha256("\n".join(effective_lines).encode("utf-8")).hexdigest()


def _format_parts_report(parts_report: list[dict[str, Any]] | None) -> str:
    """Format CAD-Assistant solid_recognizer intermediate part bboxes for VLM & Code LLM."""
    if not parts_report:
        return ""
    lines = ["各中间构件 OCCT 精确三维坐标（solid_recognizer 实测）："]
    for p in parts_report[:8]:
        bmin = p.get("bbox_min_mm", [0, 0, 0])
        bmax = p.get("bbox_max_mm", [0, 0, 0])
        sz = p.get("size_mm", [0, 0, 0])
        lines.append(
            f"  - `{p.get('name', '?')}`: 尺寸={sz[0]:.1f}×{sz[1]:.1f}×{sz[2]:.1f}mm, "
            f"X[{bmin[0]:.1f}..{bmax[0]:.1f}], Y[{bmin[1]:.1f}..{bmax[1]:.1f}], Z[{bmin[2]:.1f}..{bmax[2]:.1f}], "
            f"内孔={p.get('max_face_inner_wires', 0)}, 实体数={p.get('solid_count', 1)}"
        )
    return "\n".join(lines)


class TaskCancelledError(RuntimeError):
    """Raised when user cancels an in-flight verification loop."""


@dataclass
class CandidateSnapshot:
    outer_round: int
    inner_attempt: int
    code: str
    params: dict[str, float | int]
    sandbox_res: SandboxExecutionResult
    validation: ValidationResult
    vqga_report: Optional[VQGAReport]
    composite_score: float
    work_dir: Path
    preview_4view_path: Optional[Path] = None
    thumbnail_path: Optional[Path] = None
    pose_cmp_path: Optional[Path] = None
    svf_filmstrip_path: Optional[Path] = None
    objective_metrics: dict[str, Any] = field(default_factory=dict)
    branch_id: str = "b1"


@dataclass
class VerificationOutcome:
    ok: bool
    best_candidate: Optional[CandidateSnapshot]
    iterations: list[dict[str, Any]] = field(default_factory=list)
    compile_attempts_total: int = 0
    visual_rounds_total: int = 0
    error_message: str = ""
    quality_warnings: list[str] = field(default_factory=list)


ProgressCallback = Callable[[dict[str, Any]], None]


class VerifierAgent:
    """Stage 3: Best-of-N + Pairwise Tournament + SVF Filmstrip + Contrastive Memory + Param-Only Calibration."""

    def __init__(
        self,
        llm_client: MultimodalLLMClient,
        settings: Optional[Settings] = None,
    ) -> None:
        self.llm = llm_client
        self.settings = settings or get_settings()
        self.vqga_system_prompt = (self.settings.prompts_dir / "vqga_eval_system.txt").read_text(encoding="utf-8")
        self.refine_system_prompt = (self.settings.prompts_dir / "refine_system.txt").read_text(encoding="utf-8")

    @staticmethod
    def _check_cancel(cancel_event: Optional[threading.Event]) -> None:
        if cancel_event is not None and cancel_event.is_set():
            raise TaskCancelledError("任务已被用户取消")

    @staticmethod
    def _compute_provisional_geom_score(val: ValidationResult) -> float:
        clipped_err = min(max(val.mean_rel_error, 0.0), 1.0)
        topo_ok = val.is_valid_brep and (not val.disconnected_solids) and (len(val.noop_cuts) == 0)
        if not topo_ok:
            return round(18.0 * (1.0 if val.is_valid_brep else 0.0) + 12.0 * (1.0 - clipped_err), 2)
        base = 25.0 if val.passed else 18.0
        return round(base + 15.0 * (1.0 - clipped_err), 2)

    @staticmethod
    def _compute_composite_score(
        *,
        val: ValidationResult,
        vqga: VQGAReport,
        plan: ObjectPlan,
        objective_metrics: dict[str, Any],
    ) -> float:
        """
        Visual- and topology-dominant scoring:
        - Geometry & proportion: 25 pts (15 pts if soft/dim checks had warnings)
        - Objective hole topology & silhouette IoU: 15 pts
        - VQGA visual_score (0..10): 35 pts
        - VQGA yes_ratio (0..1): 25 pts
        - Hard cap at <= 48.0 if invalid B-rep, disconnected solids, or zero-volume no-op cuts!
        """
        clipped_err = min(max(val.mean_rel_error, 0.0), 1.0)
        topo_ok = val.is_valid_brep and (not val.disconnected_solids) and (len(val.noop_cuts) == 0)

        geom_pts = (25.0 if val.passed else 15.0) * (1.0 - clipped_err)

        iou = objective_metrics.get("silhouette_iou")
        rendered_holes = int(objective_metrics.get("rendered_hole_count") or 0)
        effective_holes = max(val.max_face_inner_wires, rendered_holes)

        obj_pts = 10.0
        if plan.expected_through_holes > 0 and plan.modeling_paradigm in ("planar_2p5d", "sheet_metal_assembly"):
            hole_ratio = min(1.0, effective_holes / float(plan.expected_through_holes))
            hole_pts = 9.0 * (hole_ratio ** 1.5)
            iou_pts = (6.0 * float(iou)) if (iou is not None) else 4.0
            obj_pts = hole_pts + iou_pts
        elif iou is not None:
            obj_pts = 15.0 * float(iou)

        vqga_pts = 35.0 * (vqga.visual_score / 10.0) + 25.0 * vqga.yes_ratio
        total = geom_pts + obj_pts + vqga_pts

        if not topo_ok:
            total = min(total, 48.0)
        elif (
            plan.expected_through_holes > 0
            and plan.modeling_paradigm in ("planar_2p5d", "sheet_metal_assembly")
            and effective_holes < plan.expected_through_holes
        ):
            total = min(total, 68.0)

        return round(max(0.0, min(100.0, total)), 2)

    @staticmethod
    def _is_better_candidate(cand: CandidateSnapshot, best: Optional[CandidateSnapshot], plan: ObjectPlan) -> bool:
        """Non-regression selector: prevents hole-loss or visual-score drop from overriding a better candidate."""
        if best is None:
            return True
        if plan.expected_through_holes > 0 and plan.modeling_paradigm in ("planar_2p5d", "sheet_metal_assembly"):
            c_holes = max(cand.validation.max_face_inner_wires, int(cand.objective_metrics.get("rendered_hole_count") or 0))
            b_holes = max(best.validation.max_face_inner_wires, int(best.objective_metrics.get("rendered_hole_count") or 0))
            if b_holes >= plan.expected_through_holes and c_holes < plan.expected_through_holes:
                return False
            if b_holes > 0 and c_holes == 0:
                return False

        if cand.vqga_report is not None and best.vqga_report is not None:
            if (
                best.validation.passed
                and cand.vqga_report.visual_score <= best.vqga_report.visual_score - 0.8
                and cand.vqga_report.yes_count <= best.vqga_report.yes_count
            ):
                return False

        return cand.composite_score > best.composite_score

    def _run_inner_compile_loop(
        self,
        *,
        start_code: str,
        branch_label: str,
        outer_round: int,
        compile_budget: int,
        plan: ObjectPlan,
        image_paths: list[Path],
        attempts_dir: Path,
        enable_repair: bool,
        pending_visual_feedback: str,
        vision_geom_text: str,
        fallback_anchor_code: Optional[str],
        cancel_event: Optional[threading.Event],
        emit: Callable[[dict[str, Any]], None],
    ) -> tuple[Optional[CandidateSnapshot], Optional[CandidateSnapshot], list[dict[str, Any]], int, str]:
        """Run inner compile + OCCT/topology repair loop with tree-search anchor reset on repeated crashes."""
        current_code = start_code
        round_exec_candidate: Optional[CandidateSnapshot] = None
        round_best_fallback: Optional[CandidateSnapshot] = None
        local_iters: list[dict[str, Any]] = []
        compile_used = 0
        last_err = ""
        consecutive_crashes = 0
        used_anchor_reset = False

        for inner_attempt in range(1, compile_budget + 1):
            self._check_cancel(cancel_event)
            compile_used += 1
            dir_name = (
                f"r{outer_round}_{branch_label}_c{inner_attempt}"
                if branch_label
                else f"r{outer_round}_c{inner_attempt}"
            )
            attempt_dir = attempts_dir / dir_name
            attempt_dir.mkdir(parents=True, exist_ok=True)
            (attempt_dir / "model.py").write_text(current_code, encoding="utf-8")

            emit(
                {
                    "stage": "verifying",
                    "stage_index": 3,
                    "outer_round": outer_round,
                    "inner_attempt": inner_attempt,
                    "message": f"第 {outer_round} 轮{f' [{branch_label}]' if branch_label else ''} · 沙箱编译与拓扑审计 ({inner_attempt}/{compile_budget})",
                    "event_text": f"执行第 {outer_round} 轮{f'分支 {branch_label} ' if branch_label else ''}第 {inner_attempt} 次编译与 OCCT/空切/分件坐标审计",
                    "level": "info",
                }
            )

            sb_res = run_cad_code(
                current_code,
                attempt_dir,
                timeout_seconds=self.settings.cad_exec_timeout_seconds,
            )

            if not sb_res.ok:
                consecutive_crashes += 1
                last_err = f"{sb_res.error_type}: {sb_res.error_message}"
                rec = {
                    "outer_round": outer_round,
                    "inner_attempt": inner_attempt,
                    "branch": branch_label or "b1",
                    "phase": "compile",
                    "ok": False,
                    "error_summary": last_err,
                    "duration_s": round(sb_res.duration_s, 3),
                    "validation": {},
                    "code_file": f"attempts/{dir_name}/model.py",
                }
                local_iters.append(rec)
                (attempt_dir / "attempt_log.json").write_text(
                    json.dumps(rec, ensure_ascii=False, indent=2), encoding="utf-8"
                )
                emit(
                    {
                        "stage": "verifying",
                        "stage_index": 3,
                        "outer_round": outer_round,
                        "inner_attempt": inner_attempt,
                        "message": f"第 {outer_round} 轮 · 编译修复 ({inner_attempt}/{compile_budget})",
                        "event_text": f"沙箱执行报错（{sb_res.error_type}），正在自动定向修复源码",
                        "level": "warning",
                    }
                )

                if enable_repair and inner_attempt < compile_budget:
                    self._check_cancel(cancel_event)
                    api_hint = diagnose_cad_error_hint(sb_res.error_type, sb_res.error_message, sb_res.traceback_short)
                    err_report = (
                        f"错误类型: {sb_res.error_type}\n"
                        f"错误信息: {sb_res.error_message}\n"
                        f"精简堆栈:\n{sb_res.traceback_short}"
                    )
                    if api_hint:
                        err_report += f"\n\n{api_hint}"

                    if consecutive_crashes >= 2 and fallback_anchor_code and not used_anchor_reset:
                        used_anchor_reset = True
                        emit(
                            {
                                "stage": "verifying",
                                "stage_index": 3,
                                "outer_round": outer_round,
                                "inner_attempt": inner_attempt,
                                "message": f"第 {outer_round} 轮 · 触发树搜索回退至上一合法锚点重试",
                                "event_text": "连续 2 次编译崩溃，自动回退至上一合法实体代码执行最小增量补丁",
                                "level": "warning",
                            }
                        )
                        err_report = (
                            "【树搜索死胡同逃逸】前两次大改导致反复编译崩溃（"
                            + last_err
                            + "）。现已回退到下方「已验证可编译通过的基准代码」。"
                            "请严禁推倒重写整个文件！只在这份合法基准代码上做稳健、最小化的增量修改以完成本轮视觉修正目标。\n"
                            + (api_hint or "")
                        )
                        current_code = self._repair_compile_or_geometry(
                            code=fallback_anchor_code,
                            plan=plan,
                            error_report=err_report,
                            visual_goal=pending_visual_feedback,
                            vision_geom_text=vision_geom_text,
                            image_paths=image_paths,
                            temperature=0.3,
                        )
                    else:
                        current_code = self._repair_compile_or_geometry(
                            code=current_code,
                            plan=plan,
                            error_report=err_report,
                            visual_goal=pending_visual_feedback,
                            vision_geom_text=vision_geom_text,
                            image_paths=image_paths,
                        )
                continue

            consecutive_crashes = 0
            val = validate_geometry(
                sb_res.diagnostics,
                hard_dimensions_mm=plan.hard_dimensions_mm,
                estimated_dimensions_mm=plan.estimated_dimensions_mm,
                is_multi_part=plan.is_multi_part,
                hard_threshold=self.settings.hard_dim_error_threshold,
                soft_threshold=self.settings.soft_ratio_error_threshold,
                params=sb_res.params,
                expected_through_holes=plan.expected_through_holes,
                modeling_paradigm=plan.modeling_paradigm,
            )

            geom_score = self._compute_provisional_geom_score(val)
            cand = CandidateSnapshot(
                outer_round=outer_round,
                inner_attempt=inner_attempt,
                code=current_code,
                params=sb_res.params or extract_params(current_code),
                sandbox_res=sb_res,
                validation=val,
                vqga_report=None,
                composite_score=geom_score,
                work_dir=attempt_dir,
                branch_id=branch_label or "b1",
            )

            if round_best_fallback is None or cand.composite_score > round_best_fallback.composite_score:
                round_best_fallback = cand

            rec = {
                "outer_round": outer_round,
                "inner_attempt": inner_attempt,
                "branch": branch_label or "b1",
                "phase": "compile",
                "ok": val.passed,
                "error_summary": "; ".join(val.issues) if not val.passed else "",
                "duration_s": round(sb_res.duration_s, 3),
                "validation": val.to_dict(),
                "composite_score": geom_score,
                "code_file": f"attempts/{dir_name}/model.py",
            }
            local_iters.append(rec)
            (attempt_dir / "attempt_log.json").write_text(
                json.dumps(rec, ensure_ascii=False, indent=2), encoding="utf-8"
            )

            if val.passed:
                round_exec_candidate = cand
                emit(
                    {
                        "stage": "verifying",
                        "stage_index": 3,
                        "outer_round": outer_round,
                        "inner_attempt": inner_attempt,
                        "message": f"第 {outer_round} 轮{f' [{branch_label}]' if branch_label else ''} · B-rep 与拓扑校验通过",
                        "event_text": (
                            f"B-rep 合法通过（包围盒 {val.bbox_mm[0]:.1f}×{val.bbox_mm[1]:.1f}×{val.bbox_mm[2]:.1f} mm，"
                            f"空切=0，单面内孔={val.max_face_inner_wires}）"
                        ),
                        "level": "success",
                    }
                )
                break

            last_err = "; ".join(val.issues)
            emit(
                {
                    "stage": "verifying",
                    "stage_index": 3,
                    "outer_round": outer_round,
                    "inner_attempt": inner_attempt,
                    "message": f"第 {outer_round} 轮 · 几何/拓扑/空切修复 ({inner_attempt}/{compile_budget})",
                    "event_text": f"几何拓扑未通过：{val.issues[0] if val.issues else '尺寸/拓扑偏差'}",
                    "level": "warning",
                }
            )

            if enable_repair and inner_attempt < compile_budget:
                self._check_cancel(cancel_event)
                parts_txt = _format_parts_report(sb_res.diagnostics.get("parts_report"))
                err_fb = val.format_feedback() + (f"\n\n{parts_txt}" if parts_txt else "")
                current_code = self._repair_compile_or_geometry(
                    code=current_code,
                    plan=plan,
                    error_report=err_fb,
                    visual_goal=pending_visual_feedback,
                    vision_geom_text=vision_geom_text,
                    image_paths=image_paths,
                )
            else:
                if sb_res.ok and val.solid_count >= 1:
                    round_exec_candidate = cand

        if round_exec_candidate is None and round_best_fallback is not None:
            round_exec_candidate = round_best_fallback

        return round_exec_candidate, round_best_fallback, local_iters, compile_used, last_err

    def _render_and_score_candidate(
        self,
        *,
        cand: CandidateSnapshot,
        outer_round: int,
        file_prefix: str,
        plan: ObjectPlan,
        image_paths: list[Path],
        attempts_dir: Path,
        run_vqga: bool,
        vision_geom: Any,
        to_url: Optional[Callable[[Path], Optional[str]]],
    ) -> tuple[Optional[dict[str, Any]], Optional[str]]:
        """Render ruler-annotated 4-view + pose comparison + SVF step filmstrip, then run VQGA."""
        assert cand.sandbox_res.stl_path is not None
        preview_4view = attempts_dir / f"{file_prefix}_4view.png"
        thumb_path = attempts_dir / f"{file_prefix}_thumb.png"
        pose_cmp_path = attempts_dir / f"{file_prefix}_pose_cmp.png"
        svf_filmstrip_path = attempts_dir / f"{file_prefix}_svf_steps.png"

        render_res = render_four_view(
            cand.sandbox_res.stl_path,
            preview_4view,
            thumbnail_png=thumb_path,
            image_size=self.settings.render_image_size,
            prefer_pyvista=self.settings.render_prefer_pyvista,
            bbox_mm=cand.validation.bbox_mm,
        )
        if render_res.ok:
            cand.preview_4view_path = preview_4view
            cand.thumbnail_path = render_res.thumbnail_path

        preview_url = to_url(preview_4view) if (to_url and render_res.ok) else None

        # Render Seek-CAD SVF intermediate step filmstrip if available
        svf_steps = cand.sandbox_res.diagnostics.get("svf_steps") or []
        if len(svf_steps) >= 2:
            try:
                fp = render_step_filmstrip(svf_steps, svf_filmstrip_path)
                if fp and fp.exists():
                    cand.svf_filmstrip_path = fp
            except Exception:
                pass

        # Pose-matched side-by-side comparison + objective Silhouette IoU & visible hole count
        obj_metrics: dict[str, Any] = {}
        if render_res.ok and image_paths:
            try:
                obj_metrics = render_pose_matched_comparison(
                    cand.sandbox_res.stl_path,
                    image_paths[0],
                    pose_cmp_path,
                    azimuth_deg=plan.camera_pose.azimuth_deg,
                    elevation_deg=plan.camera_pose.elevation_deg,
                    view_type=plan.camera_pose.view_type,
                    vision_geom=vision_geom,
                )
                if pose_cmp_path.exists():
                    cand.pose_cmp_path = pose_cmp_path
            except Exception:
                obj_metrics = {}
        cand.objective_metrics = obj_metrics

        if not run_vqga or not render_res.ok:
            return None, preview_url

        t_vqga = time.perf_counter()
        vqga_report = self._evaluate_vqga(
            plan=plan,
            image_paths=image_paths,
            four_view_path=preview_4view,
            pose_cmp_path=cand.pose_cmp_path,
            svf_filmstrip_path=cand.svf_filmstrip_path,
            round_idx=outer_round,
            val=cand.validation,
            objective_metrics=obj_metrics,
            parts_report=cand.sandbox_res.diagnostics.get("parts_report"),
        )
        vqga_dur = time.perf_counter() - t_vqga
        cand.vqga_report = vqga_report
        cand.composite_score = self._compute_composite_score(
            val=cand.validation,
            vqga=vqga_report,
            plan=plan,
            objective_metrics=obj_metrics,
        )

        visual_rec = {
            "outer_round": outer_round,
            "inner_attempt": cand.inner_attempt,
            "branch": cand.branch_id,
            "phase": "visual",
            "ok": vqga_report.passed,
            "error_summary": "" if vqga_report.passed else vqga_report.overall_feedback,
            "duration_s": round(vqga_dur, 3),
            "validation": cand.validation.to_dict(),
            "objective_metrics": {k: v for k, v in obj_metrics.items() if k != "comparison_path"},
            "vqga_report": vqga_report.model_dump(),
            "composite_score": cand.composite_score,
            "preview_url": preview_url,
            "code_file": f"attempts/{cand.work_dir.name}/model.py",
        }
        (attempts_dir / f"{file_prefix}_vqga.json").write_text(
            json.dumps(visual_rec, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        return visual_rec, preview_url

    def _run_pairwise_tournament(
        self,
        *,
        cand_a: CandidateSnapshot,
        cand_b: CandidateSnapshot,
        plan: ObjectPlan,
        image_paths: list[Path],
        attempts_dir: Path,
    ) -> tuple[CandidateSnapshot, str]:
        """
        BlenderGym (CVPR 2025) Pairwise Tournament + 3DrawAgent (CVPR 2026) Contrastive Experience Distillation:
        Directly compare Candidate A vs B side-by-side against the reference photo to pick the winner
        AND distill what to KEEP from A, what to ADOPT from B, and what BOTH must fix!
        """
        img_a = cand_a.pose_cmp_path or cand_a.preview_4view_path
        img_b = cand_b.pose_cmp_path or cand_b.preview_4view_path
        if not (image_paths and img_a and img_b):
            winner = cand_a if self._is_better_candidate(cand_a, cand_b, plan) else cand_b
            return winner, ""

        tourney_png = attempts_dir / "r1_pairwise_tournament.png"
        built = render_pairwise_tournament_canvas(
            image_paths[0],
            img_a,
            img_b,
            tourney_png,
            label_a=f"Candidate A ({cand_a.branch_id})",
            label_b=f"Candidate B ({cand_b.branch_id})",
        )
        if not built:
            winner = cand_a if self._is_better_candidate(cand_a, cand_b, plan) else cand_b
            return winner, ""

        sys_p = (
            "你是 3D CAD 多候选成对对比评审专家（BlenderGym Pairwise Tournament + 3DrawAgent Contrastive Critic）。"
            "你会看到一张三联图：左侧是真实参考照片，中间是候选模型 A，右侧是候选模型 B（以及各自客观几何数据）。"
            "请客观、严格地横向对比 A 和 B，选出更接近参考照片本体结构的一方，并提炼【跨分支对比合成经验】（保留A的优点、吸收B的优点、列出共同缺陷）。"
            "只输出合法 JSON：{\"winner\":\"A或B\", \"winner_reason\":\"...\", \"keep_from_a\":\"...\", \"adopt_from_b\":\"...\", \"shared_defects\":\"...\"}。"
        )
        u_txt = (
            f"目标器物：{plan.object_name}（范式：{plan.modeling_paradigm}，预期通孔：{plan.expected_through_holes}）\n"
            f"结构摘要：{plan.object_summary}\n\n"
            f"【Candidate A ({cand_a.branch_id})】BBox={cand_a.validation.bbox_mm}, "
            f"单面内孔={cand_a.validation.max_face_inner_wires}, VQGA={cand_a.vqga_report.yes_count if cand_a.vqga_report else '?'}/"
            f"{cand_a.vqga_report.total_count if cand_a.vqga_report else '?'} "
            f"(视觉分 {cand_a.vqga_report.visual_score if cand_a.vqga_report else '?'}), obj={cand_a.objective_metrics}\n"
            f"【Candidate B ({cand_b.branch_id})】BBox={cand_b.validation.bbox_mm}, "
            f"单面内孔={cand_b.validation.max_face_inner_wires}, VQGA={cand_b.vqga_report.yes_count if cand_b.vqga_report else '?'}/"
            f"{cand_b.vqga_report.total_count if cand_b.vqga_report else '?'} "
            f"(视觉分 {cand_b.vqga_report.visual_score if cand_b.vqga_report else '?'}), obj={cand_b.objective_metrics}\n\n"
            "请结合三联图与客观几何共识/轮廓 IoU 直接横向对比 A 与 B 的轮廓、板厚/轴径比例、通孔数量与形态以及核心子部件完整度，输出 JSON。"
        )
        try:
            res = self.llm.chat_json(
                system_prompt=sys_p,
                user_text=u_txt,
                image_paths=[tourney_png],
                role="vlm",
                temperature=0.1,
            )
            (attempts_dir / "r1_pairwise_tournament.json").write_text(
                json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            win_tag = str(res.get("winner", "A")).strip().upper()
            winner = cand_b if win_tag.startswith("B") else cand_a
            # Never override hard hole-preservation constraint
            if winner is cand_b and not self._is_better_candidate(cand_b, cand_a, plan):
                # Allow tournament winner only if it didn't drop mandatory holes
                if plan.expected_through_holes > 0 and cand_b.validation.max_face_inner_wires < plan.expected_through_holes <= cand_a.validation.max_face_inner_wires:
                    winner = cand_a
            winner.composite_score = round(min(100.0, winner.composite_score + 4.0), 2)

            lesson_parts = []
            if res.get("winner_reason"):
                lesson_parts.append(f"横向对比胜出理由（{win_tag}胜）：{res['winner_reason']}")
            if res.get("keep_from_a"):
                lesson_parts.append(f"需保留分支 A 的优点：{res['keep_from_a']}")
            if res.get("adopt_from_b"):
                lesson_parts.append(f"需吸收分支 B 的优点：{res['adopt_from_b']}")
            if res.get("shared_defects"):
                lesson_parts.append(f"两分支共同缺陷（下一轮首要根治）：{res['shared_defects']}")
            return winner, "\n".join(lesson_parts)
        except Exception:
            winner = cand_a if self._is_better_candidate(cand_a, cand_b, plan) else cand_b
            return winner, ""

    def _try_param_only_calibration(
        self,
        *,
        base_cand: CandidateSnapshot,
        plan: ObjectPlan,
        feedback: str,
        experience_memory: list[str],
    ) -> Optional[str]:
        """
        CAD-Factory (SIGGRAPH 2026) Topology-vs-Parameter Decoupling:
        When VQGA confirms topology is already valid and only dimensions/positions/ratios need tuning,
        adjust ONLY numeric keys in `PARAMS` via deterministic AST rewriting (0% syntax-break risk!).
        """
        if not base_cand.params or len(base_cand.params) < 2:
            return None
        sys_p = (
            "你是参数化 CAD 连续参数校准器（Param-Only Calibrator）。"
            "当前模型的拓扑结构已经正确，只需精准微调顶层 `PARAMS` 字典中的数值参数即可提升还原度。"
            "请只返回需要修改的既有参数键名与新数值，严禁发明不存在的键名，只输出 JSON：{\"param_updates\": {\"key\": 12.5}}。"
        )
        mem_txt = ("\n".join(f"- {m}" for m in experience_memory[-4:])) if experience_memory else "无"
        u_txt = (
            f"目标器物：{plan.object_name}（{plan.object_summary}）\n"
            f"当前 PARAMS 字典：\n```json\n{json.dumps(base_cand.params, ensure_ascii=False, indent=2)}\n```\n\n"
            f"{_format_parts_report(base_cand.sandbox_res.diagnostics.get('parts_report'))}\n\n"
            f"历史对比经验：\n{mem_txt}\n\n"
            f"视觉评审反馈：\n{feedback}\n\n"
            "请输出 JSON `{\"param_updates\": {...}}`（仅包含确实需要改动的已有 PARAMS 键）。"
        )
        try:
            raw = self.llm.chat_json(system_prompt=sys_p, user_text=u_txt, role="code", temperature=0.1)
            updates_raw = raw.get("param_updates")
            if not isinstance(updates_raw, dict) or not updates_raw:
                return None
            valid_updates: dict[str, float | int] = {}
            for k, v in updates_raw.items():
                if k in base_cand.params:
                    try:
                        fv = float(v)
                        if fv > 0 and abs(fv - float(base_cand.params[k])) > 1e-3:
                            valid_updates[k] = round(fv, 3)
                    except (TypeError, ValueError):
                        pass
            if not valid_updates:
                return None
            new_code, diffs = update_params_in_code(base_cand.code, valid_updates)
            return new_code if diffs else None
        except Exception:
            return None

    def run_dual_loop(
        self,
        *,
        initial_code: str,
        plan: ObjectPlan,
        image_paths: list[Path],
        attempts_dir: Path,
        final_version_dir: Path,
        extra_initial_codes: list[str] | None = None,
        vision_geom: Any = None,
        vision_geom_text: str = "",
        max_compile_retries: Optional[int] = None,
        max_visual_rounds: Optional[int] = None,
        enable_repair: bool = True,
        run_vqga: bool = True,
        cancel_event: Optional[threading.Event] = None,
        on_progress: Optional[ProgressCallback] = None,
        to_url: Optional[Callable[[Path], Optional[str]]] = None,
    ) -> VerificationOutcome:
        """
        Execute Parallel Best-of-N + Pairwise Tournament + Contrastive Memory + SVF + Param-Only Calibration.
        """
        compile_budget = max_compile_retries if max_compile_retries is not None else self.settings.max_compile_retries
        visual_budget = max_visual_rounds if max_visual_rounds is not None else self.settings.max_visual_rounds
        if not enable_repair:
            compile_budget = 1
            visual_budget = 1

        attempts_dir.mkdir(parents=True, exist_ok=True)
        final_version_dir.mkdir(parents=True, exist_ok=True)

        emit_lock = threading.Lock()

        def _emit(payload: dict[str, Any]) -> None:
            if on_progress:
                with emit_lock:
                    on_progress(payload)

        initial_branches = [initial_code] + [c for c in (extra_initial_codes or []) if c and c.strip()]
        best_candidate: Optional[CandidateSnapshot] = None
        best_fallback_exec: Optional[CandidateSnapshot] = None
        iterations: list[dict[str, Any]] = []
        experience_memory: list[str] = []
        compile_total = 0
        visual_total = 0
        last_error_msg = ""
        pending_visual_feedback = ""
        current_code = initial_code

        for outer_round in range(1, visual_budget + 1):
            self._check_cancel(cancel_event)
            round_winner: Optional[CandidateSnapshot] = None
            round_preview_url: Optional[str] = None
            contrastive_lesson = ""

            # ================= ROUND 1 PARALLEL BEST-OF-N + PAIRWISE TOURNAMENT =================
            if outer_round == 1 and len(initial_branches) > 1:
                _emit(
                    {
                        "stage": "verifying",
                        "stage_index": 3,
                        "outer_round": 1,
                        "inner_attempt": 1,
                        "message": f"第 1/{visual_budget} 轮 · 并行 Best-of-{len(initial_branches)} 候选编译与成对锦标赛",
                        "event_text": f"测试时推理扩展：并行验证 {len(initial_branches)} 路不同建模假设，随后执行成对锦标赛择优",
                        "level": "info",
                    }
                )

                def _eval_branch(b_idx: int, b_code: str) -> dict[str, Any]:
                    b_lbl = f"b{b_idx}"
                    cand, fb, b_iters, b_comp, b_err = self._run_inner_compile_loop(
                        start_code=b_code,
                        branch_label=b_lbl,
                        outer_round=1,
                        compile_budget=compile_budget,
                        plan=plan,
                        image_paths=image_paths,
                        attempts_dir=attempts_dir,
                        enable_repair=enable_repair,
                        pending_visual_feedback="",
                        vision_geom_text=vision_geom_text,
                        fallback_anchor_code=None,
                        cancel_event=cancel_event,
                        emit=_emit,
                    )
                    vis_rec = None
                    p_url = None
                    if cand is not None:
                        vis_rec, p_url = self._render_and_score_candidate(
                            cand=cand,
                            outer_round=1,
                            file_prefix=f"r1_{b_lbl}",
                            plan=plan,
                            image_paths=image_paths,
                            attempts_dir=attempts_dir,
                            run_vqga=run_vqga,
                            vision_geom=vision_geom,
                            to_url=to_url,
                        )
                    return {
                        "branch": b_lbl,
                        "cand": cand,
                        "fb": fb,
                        "iters": b_iters,
                        "comp": b_comp,
                        "err": b_err,
                        "vis_rec": vis_rec,
                        "preview_url": p_url,
                    }

                branch_results: list[dict[str, Any]] = []
                with ThreadPoolExecutor(max_workers=min(len(initial_branches), 3)) as ex:
                    futs = {ex.submit(_eval_branch, i + 1, c): i for i, c in enumerate(initial_branches)}
                    for fut in as_completed(futs):
                        branch_results.append(fut.result())

                branch_results.sort(key=lambda r: r["branch"])
                valid_cands: list[tuple[CandidateSnapshot, Optional[str]]] = []
                for br in branch_results:
                    compile_total += br["comp"]
                    iterations.extend(br["iters"])
                    if br["err"]:
                        last_error_msg = br["err"]
                    if br["fb"] is not None:
                        if best_fallback_exec is None or br["fb"].composite_score > best_fallback_exec.composite_score:
                            best_fallback_exec = br["fb"]
                    if br["vis_rec"] is not None:
                        visual_total += 1
                        iterations.append(br["vis_rec"])
                    if br["cand"] is not None:
                        valid_cands.append((br["cand"], br["preview_url"]))

                # NeurIPS 2025 inspired Verifier-Free 3D Geometric Consensus across compiled branches
                if self.settings.enable_geometric_consensus and len(valid_cands) >= 2:
                    stl_list = [c.sandbox_res.stl_path for c, _ in valid_cands if c.sandbox_res.stl_path and c.sandbox_res.stl_path.exists()]
                    if len(stl_list) == len(valid_cands):
                        cons_scores = compute_candidate_geometric_consensus(stl_list)
                        for (c_obj, _), cs in zip(valid_cands, cons_scores):
                            c_obj.objective_metrics["geometric_consensus"] = cs

                # BlenderGym Pairwise Tournament + 3DrawAgent Contrastive Experience Distillation
                if len(valid_cands) >= 2 and run_vqga:
                    # For N>=3 branches, select top-2 finalists ranked by composite + consensus agreement
                    if len(valid_cands) > 2:
                        valid_cands.sort(
                            key=lambda item: item[0].composite_score + 6.0 * float(item[0].objective_metrics.get("geometric_consensus", 0.5)),
                            reverse=True,
                        )
                    _emit(
                        {
                            "stage": "verifying",
                            "stage_index": 4,
                            "outer_round": 1,
                            "inner_attempt": 1,
                            "message": "第 1 轮 · 执行成对视觉锦标赛（Pairwise Tournament）并提炼对比经验",
                            "event_text": "VLM 正在结合 3D 几何共识度与三联图横向对比胜出分支，提炼对比合成经验",
                            "level": "info",
                        }
                    )
                    ca, pa = valid_cands[0]
                    cb, pb = valid_cands[1]
                    round_winner, contrastive_lesson = self._run_pairwise_tournament(
                        cand_a=ca,
                        cand_b=cb,
                        plan=plan,
                        image_paths=image_paths,
                        attempts_dir=attempts_dir,
                    )
                    round_preview_url = pa if round_winner is ca else pb
                    if contrastive_lesson:
                        experience_memory.append(f"Round 1 成对对比经验:\n{contrastive_lesson}")
                elif len(valid_cands) == 1:
                    round_winner, round_preview_url = valid_cands[0]

                if round_winner is not None:
                    if round_winner.preview_4view_path and round_winner.preview_4view_path.exists():
                        shutil.copy2(round_winner.preview_4view_path, attempts_dir / "r1_4view.png")
                    if round_winner.thumbnail_path and round_winner.thumbnail_path.exists():
                        shutil.copy2(round_winner.thumbnail_path, attempts_dir / "r1_thumb.png")
                    if self._is_better_candidate(round_winner, best_candidate, plan):
                        best_candidate = round_winner
            else:
                # ================= STANDARD / SUBSEQUENT ROUND =================
                anchor_code = best_candidate.code if (outer_round >= 2 and best_candidate is not None) else None
                cand, fb, r_iters, r_comp, r_err = self._run_inner_compile_loop(
                    start_code=current_code,
                    branch_label="",
                    outer_round=outer_round,
                    compile_budget=compile_budget,
                    plan=plan,
                    image_paths=image_paths,
                    attempts_dir=attempts_dir,
                    enable_repair=enable_repair,
                    pending_visual_feedback=pending_visual_feedback,
                    vision_geom_text=vision_geom_text,
                    fallback_anchor_code=anchor_code,
                    cancel_event=cancel_event,
                    emit=_emit,
                )
                compile_total += r_comp
                iterations.extend(r_iters)
                if r_err:
                    last_error_msg = r_err
                if fb is not None:
                    if best_fallback_exec is None or fb.composite_score > best_fallback_exec.composite_score:
                        best_fallback_exec = fb

                if cand is None:
                    break

                _emit(
                    {
                        "stage": "verifying",
                        "stage_index": 4,
                        "outer_round": outer_round,
                        "inner_attempt": cand.inner_attempt,
                        "message": f"第 {outer_round}/{visual_budget} 轮 · 渲染标尺四视图、同视角图与分步 SVF 胶片",
                        "event_text": f"正在渲染第 {outer_round} 轮光滑标尺四视图、同视角对比图及中间分步 SVF 图",
                        "level": "info",
                    }
                )
                vis_rec, round_preview_url = self._render_and_score_candidate(
                    cand=cand,
                    outer_round=outer_round,
                    file_prefix=f"r{outer_round}",
                    plan=plan,
                    image_paths=image_paths,
                    attempts_dir=attempts_dir,
                    run_vqga=run_vqga,
                    vision_geom=vision_geom,
                    to_url=to_url,
                )
                if vis_rec is not None:
                    visual_total += 1
                    iterations.append(vis_rec)
                round_winner = cand
                if self._is_better_candidate(round_winner, best_candidate, plan):
                    best_candidate = round_winner

            if round_winner is None or not run_vqga or round_winner.vqga_report is None:
                break

            vqga_report = round_winner.vqga_report
            val = round_winner.validation
            iou_val = round_winner.objective_metrics.get("silhouette_iou")
            iou_txt = f"，轮廓 IoU={iou_val:.2f}" if iou_val is not None else ""

            _emit(
                {
                    "stage": "verifying",
                    "stage_index": 4,
                    "outer_round": outer_round,
                    "inner_attempt": round_winner.inner_attempt,
                    "message": (
                        f"视觉核查第 {outer_round}/{visual_budget} 轮 · 通过 {vqga_report.yes_count}/{vqga_report.total_count} 项"
                        f" (视觉分 {vqga_report.visual_score:.1f})"
                    ),
                    "latest_preview_url": round_preview_url,
                    "event_text": (
                        f"第 {outer_round} 轮胜出 [{round_winner.branch_id}]：VQGA {vqga_report.yes_count}/{vqga_report.total_count}，"
                        f"视觉评分 {vqga_report.visual_score:.1f}/10{iou_txt}，综合得分 {round_winner.composite_score:.1f}"
                    ),
                    "level": "success" if vqga_report.passed else "warning",
                }
            )

            if vqga_report.passed and val.passed:
                _emit(
                    {
                        "stage": "verifying",
                        "stage_index": 4,
                        "outer_round": outer_round,
                        "inner_attempt": round_winner.inner_attempt,
                        "message": "全部 VQGA 与拓扑核查项通过，提前收敛输出最优模型",
                        "latest_preview_url": round_preview_url,
                        "event_text": "模型几何拓扑校验与多视角 VQGA 核查全部达标，提前收敛！",
                        "level": "success",
                    }
                )
                break

            # Record compact contrastive lesson for next round
            failed_qs = [f"{it.id}:{it.reason[:60]}" for it in vqga_report.items if it.answer != "Yes"]
            if failed_qs:
                experience_memory.append(
                    f"Round {outer_round} [{round_winner.branch_id}] (视觉分 {vqga_report.visual_score:.1f}): "
                    + " | ".join(failed_qs[:3])
                )

            if enable_repair and outer_round < visual_budget:
                self._check_cancel(cancel_event)
                base_cand = best_candidate or round_winner
                base_vqga = base_cand.vqga_report or vqga_report
                feedback_ref = self._build_visual_refinement_feedback(
                    base_vqga,
                    base_cand.validation,
                    base_cand.objective_metrics,
                    plan,
                    parts_report=base_cand.sandbox_res.diagnostics.get("parts_report"),
                    contrastive_lesson=contrastive_lesson,
                    experience_memory=experience_memory,
                )
                pending_visual_feedback = feedback_ref

                # CAD-Factory Topology-vs-Parameter Decoupling: fast zero-syntax-risk PARAM calibration when topology is sound!
                calibrated_code: Optional[str] = None
                if base_vqga.refinement_mode == "param_only" and base_cand.validation.passed:
                    _emit(
                        {
                            "stage": "verifying",
                            "stage_index": 4,
                            "outer_round": outer_round,
                            "inner_attempt": base_cand.inner_attempt,
                            "message": f"视觉核查第 {outer_round}/{visual_budget} 轮 · 触发参数级快速校准 (Param-Only)",
                            "latest_preview_url": round_preview_url,
                            "event_text": "拓扑结构已确认正确，通过 AST 参数级校准微调尺寸与位置（零语法破坏风险）",
                            "level": "info",
                        }
                    )
                    calibrated_code = self._try_param_only_calibration(
                        base_cand=base_cand,
                        plan=plan,
                        feedback=feedback_ref,
                        experience_memory=experience_memory,
                    )

                if calibrated_code is not None:
                    current_code = calibrated_code
                else:
                    _emit(
                        {
                            "stage": "verifying",
                            "stage_index": 4,
                            "outer_round": outer_round,
                            "inner_attempt": base_cand.inner_attempt,
                            "message": f"视觉核查第 {outer_round}/{visual_budget} 轮 · 结合分件坐标与对比经验定向重构",
                            "latest_preview_url": round_preview_url,
                            "event_text": "结合 VQGA 定量反馈、分件 OCCT 坐标及对比经验重构缺陷结构，进入下一轮",
                            "level": "info",
                        }
                    )
                    prev_fp = _code_fingerprint(base_cand.code)
                    refined_code = self._refine_from_visual_feedback(
                        code=base_cand.code,
                        plan=plan,
                        feedback=feedback_ref,
                        vision_geom_text=vision_geom_text,
                        image_paths=image_paths,
                        four_view_path=base_cand.preview_4view_path or (attempts_dir / f"r{outer_round}_4view.png"),
                        pose_cmp_path=base_cand.pose_cmp_path,
                        svf_filmstrip_path=base_cand.svf_filmstrip_path,
                    )
                    if _code_fingerprint(refined_code) == prev_fp:
                        refined_code = self._refine_from_visual_feedback(
                            code=base_cand.code,
                            plan=plan,
                            feedback=(
                                feedback_ref
                                + "\n\n【严重警告】你刚才原封不动复制了旧代码，没有任何实质性几何修改！"
                                "严禁原样返回旧代码！必须实质性重写上述未通过项对应的坐标、厚度、开孔或装配结构！"
                            ),
                            vision_geom_text=vision_geom_text,
                            image_paths=image_paths,
                            four_view_path=base_cand.preview_4view_path or (attempts_dir / f"r{outer_round}_4view.png"),
                            pose_cmp_path=base_cand.pose_cmp_path,
                            svf_filmstrip_path=base_cand.svf_filmstrip_path,
                            temperature=0.45,
                        )
                        if _code_fingerprint(refined_code) == prev_fp:
                            break
                    current_code = refined_code

        # ================= DERIVATIVE-FREE NUMERICAL PARAM OPTIMIZATION =================
        winner = best_candidate or best_fallback_exec
        if (
            winner is not None
            and enable_repair
            and self.settings.enable_numerical_param_opt
            and self.settings.numerical_param_opt_max_evals > 0
            and image_paths
            and vision_geom is not None
            and winner.validation.is_valid_brep
            and not winner.validation.disconnected_solids
            and winner.objective_metrics.get("silhouette_iou") is not None
        ):
            self._check_cancel(cancel_event)
            _emit(
                {
                    "stage": "verifying",
                    "stage_index": 4,
                    "outer_round": visual_total or 1,
                    "inner_attempt": winner.inner_attempt,
                    "message": "执行无梯度连续参数数值校准（Silhouette IoU 精修）...",
                    "event_text": "在不破坏拓扑与通孔前提下，对关键 PARAMS 执行确定性坐标搜索拟合轮廓比例",
                    "level": "info",
                }
            )
            t_opt = time.perf_counter()
            opt_res = optimize_cad_params_numerically(
                base_code=winner.code,
                base_params=winner.params,
                base_val=winner.validation,
                base_obj_metrics=winner.objective_metrics,
                plan=plan,
                ref_image_path=image_paths[0],
                vision_geom=vision_geom,
                work_dir=attempts_dir,
                max_evals=self.settings.numerical_param_opt_max_evals,
                timeout_seconds=min(self.settings.cad_exec_timeout_seconds, 12),
            )
            if opt_res.improved and opt_res.sandbox_res is not None and opt_res.validation is not None:
                opt_dir = attempts_dir / "param_opt_best"
                opt_dir.mkdir(parents=True, exist_ok=True)
                opt_cand = CandidateSnapshot(
                    outer_round=winner.outer_round,
                    inner_attempt=winner.inner_attempt,
                    code=opt_res.code,
                    params=opt_res.params,
                    sandbox_res=opt_res.sandbox_res,
                    validation=opt_res.validation,
                    vqga_report=winner.vqga_report,
                    composite_score=winner.composite_score,
                    work_dir=opt_dir,
                    objective_metrics=opt_res.objective_metrics,
                    branch_id=f"{winner.branch_id}_opt",
                )
                # Render updated 4-view + pose comparison cleanly (zero extra LLM cost)
                assert opt_cand.sandbox_res.stl_path is not None
                opt_4view = attempts_dir / "param_opt_4view.png"
                opt_thumb = attempts_dir / "param_opt_thumb.png"
                r_opt = render_four_view(
                    opt_cand.sandbox_res.stl_path,
                    opt_4view,
                    thumbnail_png=opt_thumb,
                    image_size=self.settings.render_image_size,
                    prefer_pyvista=self.settings.render_prefer_pyvista,
                    bbox_mm=opt_cand.validation.bbox_mm,
                )
                if r_opt.ok:
                    opt_cand.preview_4view_path = opt_4view
                    opt_cand.thumbnail_path = r_opt.thumbnail_path
                opt_pose = attempts_dir / "param_opt_pose_cmp.png"
                try:
                    opt_m_hi = render_pose_matched_comparison(
                        opt_cand.sandbox_res.stl_path,
                        image_paths[0],
                        opt_pose,
                        azimuth_deg=plan.camera_pose.azimuth_deg,
                        elevation_deg=plan.camera_pose.elevation_deg,
                        view_type=plan.camera_pose.view_type,
                        vision_geom=vision_geom,
                    )
                    if opt_pose.exists():
                        opt_cand.pose_cmp_path = opt_pose
                    opt_cand.objective_metrics = opt_m_hi
                except Exception:
                    pass
                if opt_cand.vqga_report is not None:
                    opt_cand.composite_score = self._compute_composite_score(
                        val=opt_cand.validation,
                        vqga=opt_cand.vqga_report,
                        plan=plan,
                        objective_metrics=opt_cand.objective_metrics,
                    )
                iterations.append(
                    {
                        "outer_round": winner.outer_round,
                        "inner_attempt": opt_res.evals_used,
                        "branch": opt_cand.branch_id,
                        "phase": "param_opt",
                        "ok": True,
                        "error_summary": "",
                        "duration_s": round(time.perf_counter() - t_opt, 3),
                        "baseline_iou": opt_res.baseline_iou,
                        "final_iou": opt_res.final_iou,
                        "param_changes": opt_res.param_changes,
                        "validation": opt_cand.validation.to_dict(),
                        "composite_score": opt_cand.composite_score,
                    }
                )
                winner = opt_cand

        # ================= FINALIZE WINNING CANDIDATE =================
        if winner is None:
            return VerificationOutcome(
                ok=False,
                best_candidate=None,
                iterations=iterations,
                compile_attempts_total=compile_total,
                visual_rounds_total=visual_total,
                error_message=last_error_msg or "多轮编译与修复后仍未能生成可执行的三维实体",
            )

        quality_warnings: list[str] = []
        if not winner.validation.passed:
            quality_warnings.append("OCCT 几何/拓扑校验未完全通过：" + "；".join(winner.validation.issues[:2]))
        if winner.vqga_report is not None and not winner.vqga_report.passed:
            if winner.vqga_report.visual_score < 6.0:
                quality_warnings.append(
                    f"VQGA 视觉还原度偏低（{winner.vqga_report.visual_score:.1f}/10，通过 {winner.vqga_report.yes_count}/{winner.vqga_report.total_count} 项）"
                )
            elif winner.vqga_report.yes_count < winner.vqga_report.total_count:
                quality_warnings.append(
                    f"部分 VQGA 特征核查未通过（{winner.vqga_report.yes_count}/{winner.vqga_report.total_count} 项），建议用下方自然语言或参数面板微调"
                )

        self._materialize_winner(winner, final_version_dir)
        return VerificationOutcome(
            ok=True,
            best_candidate=winner,
            iterations=iterations,
            compile_attempts_total=compile_total,
            visual_rounds_total=visual_total,
            quality_warnings=quality_warnings,
        )

    def _materialize_winner(self, winner: CandidateSnapshot, final_dir: Path) -> None:
        """Copy winning STEP/STL/PY/4-view/pose-comparison/SVF into version directory and ensure GLB exists."""
        final_dir.mkdir(parents=True, exist_ok=True)
        (final_dir / "model.py").write_text(winner.code, encoding="utf-8")

        src_step = winner.sandbox_res.step_path
        src_stl = winner.sandbox_res.stl_path
        if src_step and src_step.exists():
            shutil.copy2(src_step, final_dir / "model.step")
        if src_stl and src_stl.exists():
            shutil.copy2(src_stl, final_dir / "model.stl")

        final_stl = final_dir / "model.stl"
        if final_stl.exists():
            from app.cad.exporter import stl_to_glb

            stl_to_glb(final_stl, final_dir / "model.glb")

        final_4view = final_dir / "preview_4view.png"
        final_thumb = final_dir / "thumbnail.png"
        if winner.preview_4view_path and winner.preview_4view_path.exists():
            shutil.copy2(winner.preview_4view_path, final_4view)
            if winner.thumbnail_path and winner.thumbnail_path.exists():
                shutil.copy2(winner.thumbnail_path, final_thumb)
        elif final_stl.exists():
            render_four_view(
                final_stl,
                final_4view,
                thumbnail_png=final_thumb,
                image_size=self.settings.render_image_size,
                prefer_pyvista=self.settings.render_prefer_pyvista,
                bbox_mm=winner.validation.bbox_mm,
            )

        if winner.pose_cmp_path and winner.pose_cmp_path.exists():
            shutil.copy2(winner.pose_cmp_path, final_dir / "pose_comparison.png")
        if winner.svf_filmstrip_path and winner.svf_filmstrip_path.exists():
            shutil.copy2(winner.svf_filmstrip_path, final_dir / "svf_steps.png")

    def _repair_compile_or_geometry(
        self,
        *,
        code: str,
        plan: ObjectPlan,
        error_report: str,
        visual_goal: str = "",
        vision_geom_text: str = "",
        image_paths: list[Path] | None = None,
        temperature: Optional[float] = None,
    ) -> str:
        visual_section = ""
        if visual_goal.strip():
            visual_section = (
                "## 本轮必须保留的视觉修正目标（修报错时严禁删掉或回退这些核心部件）\n"
                f"{visual_goal.strip()}\n\n"
            )
        vg_section = ""
        if vision_geom_text.strip():
            vg_section = f"## 2D 视觉几何实测数据\n{vision_geom_text.strip()}\n\n"

        user_text = (
            "当前 CadQuery 代码在内环编译或 OCCT 几何/拓扑校验中未通过，请你根据诊断报告进行精准修复。\n\n"
            f"## 目标结构摘要\n器物名称：{plan.object_name}\n建模范式：{plan.modeling_paradigm}\n"
            f"摘要：{plan.object_summary}\n"
            f"预期主体通孔/镂空数：{plan.expected_through_holes}\n"
            f"是否多部件：{plan.is_multi_part}\n"
            f"硬尺寸约束 (mm)：{json.dumps(plan.hard_dimensions_mm, ensure_ascii=False)}\n"
            f"估算尺寸 (mm)：{json.dumps(plan.estimated_dimensions_mm, ensure_ascii=False)}\n\n"
            f"{vg_section}"
            f"{visual_section}"
            f"## 沙箱与几何拓扑诊断报告\n{error_report}\n\n"
            f"## 当前出错代码\n```python\n{code}\n```\n\n"
            "【修复铁律】\n"
            "1. 绝对禁止为了解决 Disconnected Solids 或凑落地而在模型下方添加原图不存在的矩形底板、托盘、垫块或假支架！必须修正悬空小部件自身的坐标使其自然嵌入主体 1~3mm。\n"
            "2. 若出现空切（.cut() 切除 0 mm³）或漏孔，必须改为【局部坐标系建模】：先在零件平坦局部平面完成全部开孔/镂空与折弯，最后一步再统一 .rotate().translate() 装配；且严禁在切孔后又把实心体 .union() 盖住通孔！\n"
            "3. 在曲面上放置滚轮/按键时，务必用 OCCT 求交查询 `_surface_z_at(shell_body, x, y)` 获取精确顶面高度，防止沉没或悬空。\n"
            "4. 严禁通过 try/except 静默跳过核心部件。\n"
            "5. 保留顶层 PARAMS 字典，结果赋值给 `result`，输出完整 ```python ... ``` 代码块。"
        )
        prev_fp = _code_fingerprint(code)
        fixed = self.llm.chat_python_code(
            system_prompt=self.refine_system_prompt,
            user_text=user_text,
            image_paths=image_paths,
            role="code",
            temperature=temperature,
        )
        if _code_fingerprint(fixed) == prev_fp:
            fixed = self.llm.chat_python_code(
                system_prompt=self.refine_system_prompt,
                user_text=user_text + "\n\n【警告】你刚才返回了未修改的出错代码！请务必针对报错行重写修复逻辑。",
                image_paths=image_paths,
                role="code",
                temperature=0.45,
            )
        return fixed

    def _evaluate_vqga(
        self,
        *,
        plan: ObjectPlan,
        image_paths: list[Path],
        four_view_path: Path,
        pose_cmp_path: Optional[Path],
        svf_filmstrip_path: Optional[Path],
        round_idx: int,
        val: ValidationResult,
        objective_metrics: dict[str, Any],
        parts_report: list[dict[str, Any]] | None = None,
    ) -> VQGAReport:
        q_list = [q.model_dump() for q in plan.verification_questions]
        iou_val = objective_metrics.get("silhouette_iou")
        rendered_holes = objective_metrics.get("rendered_hole_count")
        obj_lines = [
            f"- 模型包围盒 (X×Y×Z): {val.bbox_mm[0]:.1f} × {val.bbox_mm[1]:.1f} × {val.bbox_mm[2]:.1f} mm",
            f"- OCCT 独立实体数: {val.solid_count}，单面最多内环通孔数: {val.max_face_inner_wires}（计划预期通孔/镂空数: {plan.expected_through_holes}）",
            f"- 空切失效布尔次数: {len(val.noop_cuts)}",
        ]
        if rendered_holes is not None:
            obj_lines.append(f"- 同视角渲染实测可见通孔数: {rendered_holes}")
        if iou_val is not None:
            obj_lines.append(f"- 主视角轮廓 Silhouette IoU: {iou_val:.2f}")

        parts_txt = _format_parts_report(parts_report)

        all_imgs = list(image_paths)
        img_desc = f"前 {len(image_paths)} 张图为用户拍摄的真实器物参考照片；"
        if pose_cmp_path is not None and pose_cmp_path.exists():
            all_imgs.append(pose_cmp_path)
            img_desc += "接下来是【原图(左) vs 同视角 CAD 渲染(右)】并排对比图；"
        if svf_filmstrip_path is not None and svf_filmstrip_path.exists():
            all_imgs.append(svf_filmstrip_path)
            img_desc += "接着是【Step 1 -> Final 分步建模 SVF 胶片图】（可用于定位具体哪一步走偏）；"
        all_imgs.append(four_view_path)
        img_desc += "最后 1 张图是【带毫米坐标标尺（X/Y/Z 轴刻度）的 2×2 工程四视图】。"

        user_text = (
            f"器物名称：{plan.object_name}\n"
            f"建模范式：{plan.modeling_paradigm}\n"
            f"结构概括：{plan.object_summary}\n"
            f"{img_desc}\n\n"
            "## 客观几何、拓扑与分件坐标审计数据（请结合标尺四视图与 SVF 分步图严格交叉验证！）\n"
            + "\n".join(obj_lines)
            + (f"\n{parts_txt}" if parts_txt else "")
            + "\n\n"
            f"请严格逐题回答以下 VQGA 核验清单：\n{json.dumps(q_list, ensure_ascii=False, indent=2)}\n\n"
            "【重要要求】\n"
            "1. 请直接读取四视图边缘的毫米标尺坐标（X/Y/Z mm）与分件 BBox，给出**基于标尺读数的精确坐标级修改指令**；\n"
            "2. 请同时判定 `\"refinement_mode\"`：仅当所有核心部件、通孔数量/形状与朝向均已完全正确、只需微调 `PARAMS` 数值时填 `\"param_only\"`，否则填 `\"structural_rewrite\"`。\n"
            "请只输出符合系统规范的 JSON 评审结果。"
        )
        try:
            raw = self.llm.chat_json(
                system_prompt=self.vqga_system_prompt,
                user_text=user_text,
                image_paths=all_imgs,
                role="vlm",
            )
        except Exception as exc:
            items = [
                VQGAItemResult(id=q.id, question=q.question, answer="Unclear", reason=f"视觉评审解析异常: {exc}")
                for q in plan.verification_questions
            ]
            return VQGAReport(
                round=round_idx,
                visual_score=5.0,
                yes_count=0,
                total_count=len(items),
                yes_ratio=0.0,
                items=items,
                overall_feedback=f"VQGA 评审调用异常，已降级保留几何有效候选: {exc}",
                refinement_mode="structural_rewrite",
                passed=False,
            )

        parsed_items: list[VQGAItemResult] = []
        raw_items = raw.get("items") or []
        for idx, q in enumerate(plan.verification_questions):
            matched = raw_items[idx] if idx < len(raw_items) and isinstance(raw_items[idx], dict) else {}
            ans_raw = str(matched.get("answer", "Unclear")).strip().lower()
            if ans_raw in ("yes", "y", "true", "是", "通过"):
                ans = "Yes"
            elif ans_raw in ("no", "n", "false", "否", "未通过"):
                ans = "No"
            else:
                ans = "Unclear"
            parsed_items.append(
                VQGAItemResult(
                    id=str(matched.get("id") or q.id),
                    question=str(matched.get("question") or q.question),
                    answer=ans,  # type: ignore[arg-type]
                    reason=str(matched.get("reason") or "").strip(),
                )
            )

        total = len(parsed_items)
        yes_count = sum(1 for item in parsed_items if item.answer == "Yes")
        yes_ratio = (yes_count / total) if total > 0 else 1.0
        try:
            visual_score = float(raw.get("visual_score", 6.0))
        except (TypeError, ValueError):
            visual_score = 6.0
        visual_score = max(0.0, min(10.0, visual_score))

        effective_holes = max(val.max_face_inner_wires, int(rendered_holes or 0))
        if (
            plan.expected_through_holes > 0
            and plan.modeling_paradigm in ("planar_2p5d", "sheet_metal_assembly")
            and effective_holes < plan.expected_through_holes
        ):
            visual_score = min(visual_score, 4.5)

        ref_mode = str(raw.get("refinement_mode", "structural_rewrite")).strip().lower()
        if ref_mode != "param_only" or visual_score < 6.0 or yes_ratio < 0.70:
            ref_mode = "structural_rewrite"

        passed = (total > 0 and yes_count == total and visual_score >= 8.0 and val.passed)
        return VQGAReport(
            round=round_idx,
            visual_score=round(visual_score, 2),
            yes_count=yes_count,
            total_count=total,
            yes_ratio=round(yes_ratio, 4),
            items=parsed_items,
            overall_feedback=str(raw.get("overall_feedback") or "").strip(),
            refinement_mode=ref_mode,  # type: ignore[arg-type]
            passed=passed,
        )

    @staticmethod
    def _build_visual_refinement_feedback(
        vqga: VQGAReport,
        val: ValidationResult,
        objective_metrics: dict[str, Any],
        plan: ObjectPlan,
        *,
        parts_report: list[dict[str, Any]] | None = None,
        contrastive_lesson: str = "",
        experience_memory: list[str] | None = None,
    ) -> str:
        lines = [
            f"当前视觉综合评分：{vqga.visual_score:.1f}/10，VQGA 通过率：{vqga.yes_count}/{vqga.total_count}",
            f"当前包围盒 (X×Y×Z)：{val.bbox_mm[0]:.1f} × {val.bbox_mm[1]:.1f} × {val.bbox_mm[2]:.1f} mm",
            f"OCCT 单面内环孔洞数：{val.max_face_inner_wires}（目标预期通孔/镂空数：{plan.expected_through_holes}），空切次数：{len(val.noop_cuts)}",
        ]
        iou_val = objective_metrics.get("silhouette_iou")
        if iou_val is not None:
            lines.append(f"同视角轮廓 Silhouette IoU：{iou_val:.2f}")
        parts_txt = _format_parts_report(parts_report)
        if parts_txt:
            lines.append(parts_txt)
        if contrastive_lesson.strip():
            lines.append("【跨分支对比合成经验（务必保留胜出优点、融合另一分支优点、根治共同缺陷）】\n" + contrastive_lesson.strip())
        if experience_memory:
            lines.append("【历史轮次失败记忆（严禁重复已失败的做法）】\n" + "\n".join(f"- {m}" for m in experience_memory[-4:]))
        failed_items = [it for it in vqga.items if it.answer != "Yes"]
        if failed_items:
            lines.append("以下 VQGA 特征核查未通过，请逐条彻底修正：")
            for it in failed_items:
                lines.append(f"- [{it.id} | {it.answer}] {it.question} -> 缺陷原因：{it.reason}")
        if vqga.overall_feedback:
            lines.append(f"视觉评审坐标级修正指令：{vqga.overall_feedback}")
        if not val.passed and val.issues:
            lines.append("同时必须解决以下 OCCT 几何/拓扑问题：" + "；".join(val.issues))
        return "\n".join(lines)

    def _refine_from_visual_feedback(
        self,
        *,
        code: str,
        plan: ObjectPlan,
        feedback: str,
        vision_geom_text: str = "",
        image_paths: list[Path],
        four_view_path: Path,
        pose_cmp_path: Optional[Path] = None,
        svf_filmstrip_path: Optional[Path] = None,
        temperature: Optional[float] = None,
    ) -> str:
        vg_section = (
            f"## 2D 视觉几何实测参考\n{vision_geom_text.strip()}\n\n"
            if vision_geom_text.strip()
            else ""
        )
        visual_imgs = list(image_paths)
        if pose_cmp_path is not None and pose_cmp_path.exists():
            visual_imgs.append(pose_cmp_path)
        if svf_filmstrip_path is not None and svf_filmstrip_path.exists():
            visual_imgs.append(svf_filmstrip_path)
        if four_view_path is not None and four_view_path.exists():
            visual_imgs.append(four_view_path)

        user_text = (
            "请直接对照所附真实照片、同视角渲染对比图、分步 SVF 胶片与带毫米坐标标尺的四视图，"
            "结合 VLM 视觉质检专家给出的定量缺陷报告、分件 OCCT 坐标与跨分支对比经验，精准修改当前的 CadQuery 源码。\n"
            "要求：在保留顶层 `PARAMS` 字典和已经正确部件的前提下，实质性补齐缺失特征或彻底重构缺陷部分；\n"
            "- 对于带倾角的板件/折弯装配体，先在平坦局部坐标系完成全部切孔与折弯，最后统一 `.rotate().translate()` 装配；\n"
            "- 对于带通孔/沉孔零件，先合并全部实心主体，最后一步用独立切刀统一切穿全部通孔，绝不可让 `.union()` 把通孔填死；\n"
            "- 可直接调用内置工具 `surface_z_at(shape, x, y)`、`bbox_of(shape)`、`measure_clearance(a, b)` 精确定位子部件与曲面附件；\n"
            "- 严禁原样返回旧代码，严禁使用 try/except 吞掉核心几何异常。\n\n"
            f"## ObjectPlan 约束\n器物：{plan.object_name}（范式：{plan.modeling_paradigm}）\n"
            f"摘要：{plan.object_summary}\n"
            f"预期通孔/镂空数：{plan.expected_through_holes}\n"
            f"硬尺寸约束：{json.dumps(plan.hard_dimensions_mm, ensure_ascii=False)}\n"
            f"估算尺寸：{json.dumps(plan.estimated_dimensions_mm, ensure_ascii=False)}\n\n"
            f"{vg_section}"
            f"## 视觉核查、分件坐标与对比经验反馈\n{feedback}\n\n"
            f"## 当前版本代码\n```python\n{code}\n```\n\n"
            "请仅输出修改后的完整 ```python ... ``` 代码块。"
        )
        # Visually-grounded refinement routes to VLM (when enabled) so the refiner actually SEES
        # the reference photo, pose comparison, SVF filmstrip, and mm-ruler four-view!
        refine_role = "vlm" if self.settings.visual_refine_use_vlm else "code"
        return self.llm.chat_python_code(
            system_prompt=self.refine_system_prompt,
            user_text=user_text,
            image_paths=visual_imgs,
            role=refine_role,
            temperature=temperature,
        )
