"""Asynchronous task orchestration, cancellation, progress tracking, and interactive editing service."""

from __future__ import annotations

import json
import secrets
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from app.agents.editor import EditorAgent
from app.agents.llm_client import LLMConfigurationError, MultimodalLLMClient
from app.agents.parser import ParserAgent
from app.agents.synthesizer import SynthesizerAgent
from app.agents.verifier import TaskCancelledError, VerifierAgent
from app.cad.exporter import extract_params, extract_params_metadata
from app.cad.renderer import render_four_view
from app.cad.sandbox import run_cad_code
from app.cad.validator import validate_geometry
from app.config import Settings, get_settings
from app.schemas.geometry import ObjectPlan, PartSpec, VQGAQuestion
from app.schemas.task import LiveProgress, PipelineMode, TaskStatus
from app.services.image_prep import prepare_uploaded_image
from app.services.storage import StorageService, utc_now_iso


SAMPLE_PRESETS: dict[str, dict[str, Any]] = {
    "phone_stand": {
        "name": "桌面手机支架",
        "summary": "带有倾斜背板、底部前挡边与中央充电线槽的桌面参数化手机支架",
        "primitive_file": "extrude_shell.py",
        "hard_dimensions_mm": {"width": 75.0, "depth": 84.0, "height": 110.0, "wall_thickness": 5.0},
        "assumptions": [
            "主体沿左右对称面（X=0）完全对称",
            "底面平整贴合 Z=0 桌面，内置减重镂空以节省 3D 打印耗材",
            "背板倾角默认 68°，兼顾桌面观看舒适度与重心稳定",
        ],
        "ssr_plan": [
            "Sketch: 构建水平底板、倾斜背板与左右侧支撑三角肋草图",
            "Feature: 布尔合并底板、倾斜背板、侧肋与前方承托挡边",
            "Refinement: 布尔切割背板中央充电线槽与底板减重孔，施加安全倒圆角",
        ],
        "questions": [
            {"id": "Q1", "question": "模型是否包含贴合底面的水平底座与向后倾斜的支撑背板？", "focus_feature": "倾斜背板"},
            {"id": "Q2", "question": "背板底部前方是否具备向上凸起的手机承托挡边？", "focus_feature": "前挡边"},
            {"id": "Q3", "question": "背板中下部是否开有贯通的中央充电线槽？", "focus_feature": "充电线槽"},
        ],
    },
    "portable_cup": {
        "name": "双色便携水杯",
        "summary": "带顶部阶梯防滑环与平滑内腔壁厚的回转体便携水杯",
        "primitive_file": "revolve_sweep.py",
        "hard_dimensions_mm": {"diameter": 83.2, "height": 160.0, "wall_thickness": 3.5},
        "assumptions": [
            "杯体为完全轴对称回转结构，中心轴与 Z 轴重合",
            "杯底加厚至 6.0mm 提升跌落与保温稳定性",
            "杯口施加安全圆角以优化饮用触感",
        ],
        "ssr_plan": [
            "Sketch: 在 XZ 平面绘制中空容器右侧封闭母线轮廓",
            "Feature: 绕 Z 轴 360° 回转生成带防滑阶梯环的中空杯身",
            "Refinement: 对杯口与底缘施加选择性安全圆角",
        ],
        "questions": [
            {"id": "Q1", "question": "模型是否为上宽下窄的轴对称回转容器？", "focus_feature": "锥形回转体"},
            {"id": "Q2", "question": "容器顶部是否为中空开口结构而非实心圆柱？", "focus_feature": "中空内腔"},
            {"id": "Q3", "question": "杯口下方是否存在一圈略微外扩的阶梯防滑环？", "focus_feature": "阶梯环"},
        ],
    },
    "l_bracket": {
        "name": "L型加强角码",
        "summary": "带中央三角形加强筋与双翼四孔安装阵列的工程级 L 型连接角码",
        "primitive_file": "boolean_array.py",
        "hard_dimensions_mm": {"width": 50.0, "depth": 50.0, "height": 44.0, "wall_thickness": 6.0},
        "assumptions": [
            "水平翼与竖直翼呈标准 90° 直角连接",
            "加强筋居中布置在 X=0 对称面上",
            "四处安装孔为标准通孔，孔距左右对称",
        ],
        "ssr_plan": [
            "Sketch & Feature: 拉伸生成水平底翼与竖直立翼并布尔合并",
            "Feature: 在 YZ 中面绘制三角形加强筋并双向拉伸合并",
            "Refinement: 在双翼分别布尔切割对称安装通孔阵列并施加边缘圆角",
        ],
        "questions": [
            {"id": "Q1", "question": "模型是否呈标准 L 型直角两翼结构？", "focus_feature": "L型主体"},
            {"id": "Q2", "question": "两翼内侧中央是否连接有三角形加强筋？", "focus_feature": "中央加强筋"},
            {"id": "Q3", "question": "水平翼和竖直翼是否均开有成对的贯穿安装圆孔？", "focus_feature": "安装通孔阵列"},
        ],
    },
}


class TaskManager:
    """Coordinates background multimodal reconstruction tasks and synchronous interactive edits."""

    def __init__(
        self,
        storage: StorageService,
        settings: Optional[Settings] = None,
        llm_client: Optional[MultimodalLLMClient] = None,
    ) -> None:
        self.storage = storage
        self.settings = settings or get_settings()
        self.llm_client = llm_client or MultimodalLLMClient(self.settings)
        self.executor = ThreadPoolExecutor(max_workers=self.settings.max_workers, thread_name_prefix="snap2cad")
        self._lock = threading.Lock()
        self._cancel_events: dict[str, threading.Event] = {}
        self._task_locks: dict[str, threading.Lock] = {}
        self._active_ids: set[str] = set()

    def _get_task_lock(self, task_id: str) -> threading.Lock:
        with self._lock:
            if task_id not in self._task_locks:
                self._task_locks[task_id] = threading.Lock()
            return self._task_locks[task_id]

    @property
    def active_task_count(self) -> int:
        with self._lock:
            return len(self._active_ids)

    def shutdown(self) -> None:
        with self._lock:
            for ev in self._cancel_events.values():
                ev.set()
        self.executor.shutdown(wait=False, cancel_futures=True)

    @staticmethod
    def _new_task_id() -> str:
        ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        return f"t_{ts}_{secrets.token_hex(3)}"

    def submit_reconstruction_task(
        self,
        *,
        image_files: list[bytes],
        description: str = "",
        dimensions: dict[str, float] | None = None,
        mode: str = PipelineMode.FULL.value,
        enable_foreground_cleanup: Optional[bool] = None,
    ) -> dict[str, Any]:
        """Validate & persist images synchronously, create DB row, and launch async reconstruction."""
        if not image_files or len(image_files) > 3:
            raise ValueError("请上传 1~3 张实物照片")

        if mode not in (PipelineMode.FULL.value, PipelineMode.SSR.value, PipelineMode.ZEROSHOT.value):
            mode = PipelineMode.FULL.value

        task_id = self._new_task_id()
        task_dir = self.storage.task_dir(task_id)

        use_fg = (
            self.settings.enable_foreground_cleanup
            if enable_foreground_cleanup is None
            else enable_foreground_cleanup
        )

        prepared_paths: list[Path] = []
        try:
            for idx, raw in enumerate(image_files):
                prep = prepare_uploaded_image(
                    raw,
                    task_dir,
                    idx,
                    max_edge=self.settings.image_max_edge,
                    enable_foreground_cleanup=use_fg,
                )
                prepared_paths.append(prep.clean_path or prep.path)
        except Exception:
            self.storage.delete_task(task_id)
            raise

        clean_dims = {k: float(v) for k, v in (dimensions or {}).items() if v is not None and float(v) > 0}

        initial_progress = LiveProgress(
            stage="queued",
            stage_index=0,
            max_visual_rounds=self.settings.max_visual_rounds if mode == "full" else 1,
            max_compile_retries=self.settings.max_compile_retries if mode == "full" else 1,
            progress_pct=5,
            message="图像预处理完成，正在启动多模态智能体...",
            events=[{"ts": utc_now_iso(), "stage": "queued", "message": f"已接收 {len(image_files)} 张图片并完成标准化预处理", "level": "info"}],
        ).model_dump()

        task_name = description.strip()[:14] if description.strip() else "智能解析中..."
        row = self.storage.create_task(
            task_id=task_id,
            name=task_name,
            description=description.strip(),
            dimensions=clean_dims,
            mode=mode,
            status=TaskStatus.QUEUED.value,
            current_step_msg="图像预处理完成，任务排队中",
            live_progress=initial_progress,
        )

        cancel_event = threading.Event()
        with self._lock:
            self._cancel_events[task_id] = cancel_event
            self._active_ids.add(task_id)

        self.executor.submit(
            self._run_reconstruction_pipeline,
            task_id,
            prepared_paths,
            description.strip(),
            clean_dims,
            mode,
            cancel_event,
        )
        return row

    def cancel_task(self, task_id: str) -> dict[str, Any]:
        task = self.storage.get_task(task_id)
        if not task:
            raise KeyError(f"任务不存在: {task_id}")
        with self._lock:
            ev = self._cancel_events.get(task_id)
            if ev is not None:
                ev.set()
        if task["status"] not in (TaskStatus.COMPLETED.value, TaskStatus.FAILED.value, TaskStatus.CANCELLED.value):
            self.storage.update_task(
                task_id,
                status=TaskStatus.CANCELLED.value,
                current_step_msg="任务已由用户取消",
                error_msg="任务已取消",
            )
        return {"task_id": task_id, "status": TaskStatus.CANCELLED.value}

    def _run_reconstruction_pipeline(
        self,
        task_id: str,
        image_paths: list[Path],
        description: str,
        hard_dims: dict[str, float],
        mode: str,
        cancel_event: threading.Event,
    ) -> None:
        t0 = time.perf_counter()
        events: list[dict[str, Any]] = [
            {"ts": utc_now_iso(), "stage": "preprocessing", "message": f"已完成 {len(image_paths)} 张图像 EXIF 校正与缩放", "level": "info"}
        ]
        max_vis = self.settings.max_visual_rounds if mode == "full" else 1
        max_comp = self.settings.max_compile_retries if mode == "full" else 1

        def push_progress(
            *,
            status: str,
            stage_index: int,
            pct: int,
            message: str,
            outer_round: int = 0,
            inner_attempt: int = 0,
            latest_preview_url: Optional[str] = None,
            event_text: Optional[str] = None,
            level: str = "info",
        ) -> None:
            if event_text:
                events.append({"ts": utc_now_iso(), "stage": status, "message": event_text, "level": level})
            lp = {
                "stage": status,
                "stage_index": stage_index,
                "outer_round": outer_round,
                "max_visual_rounds": max_vis,
                "inner_attempt": inner_attempt,
                "max_compile_retries": max_comp,
                "progress_pct": pct,
                "message": message,
                "latest_preview_url": latest_preview_url,
                "elapsed_s": round(time.perf_counter() - t0, 1),
                "events": events[-30:],
            }
            self.storage.update_task(
                task_id,
                status=status,
                current_step_msg=message,
                live_progress_json=lp,
            )

        try:
            if cancel_event.is_set():
                raise TaskCancelledError("任务已取消")

            parser_agent = ParserAgent(self.llm_client, self.settings)
            synth_agent = SynthesizerAgent(self.llm_client, self.settings)
            verifier_agent = VerifierAgent(self.llm_client, self.settings)

            # ---- Stage 1: Parse + 2D Vision Geometry Extraction (skipped in zeroshot mode) ----
            vision_geom = None
            vision_geom_text = ""
            task_dir = self.storage.task_dir(task_id)
            if mode == PipelineMode.ZEROSHOT.value:
                plan = ObjectPlan(
                    object_name=(description[:12] if description else "Zero-shot 重建模型"),
                    object_summary=description or "单图直出基线重建",
                    scale_source="hard" if hard_dims else "estimated",
                    hard_dimensions_mm=hard_dims,
                    estimated_dimensions_mm=hard_dims or {"width": 80.0, "depth": 80.0, "height": 80.0},
                    assumptions=["Zero-shot 消融基线模式：未执行 SSR 拆解"],
                    ssr_plan=[],
                    verification_questions=[
                        VQGAQuestion(id="Q1", question="重建三维模型的整体轮廓与长宽高比例是否与原图一致？", focus_feature="整体轮廓"),
                        VQGAQuestion(id="Q2", question="照片中可见的开口、槽孔或核心功能特征是否准确还原？", focus_feature="核心特征"),
                        VQGAQuestion(id="Q3", question="模型结构是否完整且底面平稳落地？", focus_feature="完整性"),
                    ],
                )
                self.storage.update_task(task_id, object_plan_json=plan.model_dump())
            else:
                push_progress(
                    status=TaskStatus.PARSING.value,
                    stage_index=1,
                    pct=18,
                    message="正在提取 2D 轮廓/孔洞几何并解析三维结构...",
                    event_text="VisionGeometry2D 提取轮廓与通孔，ParserAgent 拆解部件、建模范式与 VQGA 清单",
                )
                plan, vision_geom = parser_agent.parse_with_vision(
                    image_paths=image_paths,
                    description=description,
                    hard_dimensions_mm=hard_dims,
                    debug_dir=task_dir,
                )
                if vision_geom is not None and vision_geom.ok and vision_geom.confidence >= 0.35:
                    major_est = max(
                        [
                            float(v)
                            for k, v in plan.estimated_dimensions_mm.items()
                            if k not in ("wall_thickness", "thickness", "shell_thickness") and float(v) > 0
                        ]
                        or [100.0]
                    )
                    include_2d = plan.modeling_paradigm == "planar_2p5d" and plan.camera_pose.view_type == "top_down"
                    vision_geom_text = vision_geom.format_for_prompt(
                        target_major_mm=major_est,
                        include_2d_contours=include_2d,
                    )
                self.storage.update_task(
                    task_id,
                    name=plan.object_name,
                    object_summary=plan.object_summary,
                    object_plan_json=plan.model_dump(),
                )
                push_progress(
                    status=TaskStatus.PARSING.value,
                    stage_index=1,
                    pct=30,
                    message=f"已识别「{plan.object_name}」[{plan.modeling_paradigm}]，预期通孔 {plan.expected_through_holes} 个",
                    event_text=(
                        f"结构解析完成：「{plan.object_name}」（范式 {plan.modeling_paradigm}，"
                        f"{len(plan.parts)} 个部件，预期通孔 {plan.expected_through_holes} 个，{len(plan.verification_questions)} 条 VQGA）"
                    ),
                    level="success",
                )

            if cancel_event.is_set():
                raise TaskCancelledError("任务已取消")

            # ---- Stage 2: Synthesize (Parallel Best-of-N in full mode) ----
            n_cands = self.settings.num_initial_candidates if mode == PipelineMode.FULL.value else 1
            push_progress(
                status=TaskStatus.SYNTHESIZING.value,
                stage_index=2,
                pct=42,
                message=f"正在基于 RAG 工程范式并行合成 {n_cands} 路候选 CadQuery 代码...",
                event_text=f"SynthesizerAgent 正在按 {mode.upper()} 模式并行合成 {n_cands} 路参数化 CadQuery 候选",
            )
            candidate_codes = synth_agent.synthesize_candidates(
                plan=plan if mode != PipelineMode.ZEROSHOT.value else None,
                image_paths=image_paths,
                mode=mode,
                description=description,
                hard_dimensions_mm=hard_dims,
                vision_geom=vision_geom,
                vision_geom_text=vision_geom_text,
                num_candidates=n_cands,
            )
            initial_code = candidate_codes[0]
            extra_initial_codes = candidate_codes[1:]
            push_progress(
                status=TaskStatus.VERIFYING.value,
                stage_index=3,
                pct=52,
                message=f"{len(candidate_codes)} 路候选代码已生成，进入并行编译与双闭环校验...",
                event_text=f"已合成 {len(candidate_codes)} 路 CadQuery 参数化候选，准备执行沙箱编译与空切/通孔拓扑审计",
                level="success",
            )

            # ---- Stage 3: Dual-loop Verification ----
            v1_dir = self.storage.version_dir(task_id, 1)
            attempts_dir = self.storage.attempts_dir(task_id, 1)
            last_preview_url: list[Optional[str]] = [None]

            def on_verify_progress(payload: dict[str, Any]) -> None:
                o_round = int(payload.get("outer_round", 1))
                i_att = int(payload.get("inner_attempt", 1))
                s_idx = int(payload.get("stage_index", 3))
                if payload.get("latest_preview_url"):
                    last_preview_url[0] = payload["latest_preview_url"]
                # Smooth progress percentage from 52 -> 94 across rounds
                base_pct = 52 + int(((o_round - 1) / max(max_vis, 1)) * 38)
                sub_pct = min(10, i_att * 2 + (5 if s_idx == 4 else 0))
                pct = min(94, base_pct + sub_pct)
                push_progress(
                    status=TaskStatus.VERIFYING.value,
                    stage_index=s_idx,
                    pct=pct,
                    message=str(payload.get("message", "正在校验几何与视觉一致性...")),
                    outer_round=o_round,
                    inner_attempt=i_att,
                    latest_preview_url=last_preview_url[0],
                    event_text=payload.get("event_text"),
                    level=str(payload.get("level", "info")),
                )

            outcome = verifier_agent.run_dual_loop(
                initial_code=initial_code,
                plan=plan,
                image_paths=image_paths,
                attempts_dir=attempts_dir,
                final_version_dir=v1_dir,
                extra_initial_codes=extra_initial_codes,
                vision_geom=vision_geom,
                vision_geom_text=vision_geom_text,
                max_compile_retries=max_comp,
                max_visual_rounds=max_vis,
                enable_repair=(mode == PipelineMode.FULL.value),
                run_vqga=(mode != PipelineMode.ZEROSHOT.value),
                cancel_event=cancel_event,
                on_progress=on_verify_progress,
                to_url=self.storage.to_file_url,
            )

            if not outcome.ok or outcome.best_candidate is None:
                raise RuntimeError(outcome.error_message or "CAD 模型生成校验未通过")

            winner = outcome.best_candidate
            summary_msg = (
                f"初始参数化重建完成（经过 {outcome.compile_attempts_total} 次编译校验、"
                f"{outcome.visual_rounds_total} 轮视觉核查，综合得分 {winner.composite_score:.1f}）"
            )
            if outcome.quality_warnings:
                summary_msg += "；提示：" + "；".join(outcome.quality_warnings)
            self.storage.add_version(
                task_id=task_id,
                version=1,
                edit_type="initial",
                instruction=description,
                change_summary=summary_msg,
                params=winner.params,
                validation=winner.validation.to_dict(),
                vqga_report=winner.vqga_report.model_dump() if winner.vqga_report else None,
                iterations=outcome.iterations,
            )

            final_preview = self.storage.to_file_url(v1_dir / "preview_4view.png")
            has_severe_warn = (
                (not winner.validation.passed)
                or (winner.vqga_report is not None and winner.vqga_report.visual_score < 6.0)
            )
            done_msg = (
                "重建完成（存在待优化几何/视觉偏差，建议查看审计面板或微调）"
                if has_severe_warn
                else "重建完成，已生成可编辑参数化 CAD 模型"
            )
            done_event = (
                f"已导出降级候选模型（存在待修复问题：{'；'.join(outcome.quality_warnings)}），总耗时 {time.perf_counter() - t0:.1f}s"
                if has_severe_warn
                else f"全部导出完成（STEP / STL / GLB / PY），总耗时 {time.perf_counter() - t0:.1f}s"
            )
            push_progress(
                status=TaskStatus.COMPLETED.value,
                stage_index=5,
                pct=100,
                message=done_msg,
                outer_round=outcome.visual_rounds_total,
                inner_attempt=winner.inner_attempt,
                latest_preview_url=final_preview,
                event_text=done_event,
                level="warning" if has_severe_warn else "success",
            )

        except TaskCancelledError:
            self.storage.update_task(
                task_id,
                status=TaskStatus.CANCELLED.value,
                current_step_msg="任务已取消",
                error_msg="用户主动取消了重建任务",
            )
        except LLMConfigurationError as exc:
            events.append({"ts": utc_now_iso(), "stage": "failed", "message": str(exc), "level": "error"})
            self.storage.update_task(
                task_id,
                status=TaskStatus.FAILED.value,
                current_step_msg="未配置多模态模型 API 凭据",
                error_msg=str(exc),
                live_progress_json={
                    "stage": "failed",
                    "stage_index": 0,
                    "progress_pct": 0,
                    "message": str(exc),
                    "elapsed_s": round(time.perf_counter() - t0, 1),
                    "events": events[-20:],
                },
            )
        except Exception as exc:
            msg = str(exc) or type(exc).__name__
            events.append({"ts": utc_now_iso(), "stage": "failed", "message": msg, "level": "error"})
            self.storage.update_task(
                task_id,
                status=TaskStatus.FAILED.value,
                current_step_msg="重建失败",
                error_msg=msg,
                live_progress_json={
                    "stage": "failed",
                    "stage_index": 0,
                    "progress_pct": 0,
                    "message": msg,
                    "elapsed_s": round(time.perf_counter() - t0, 1),
                    "events": events[-20:],
                },
            )
        finally:
            with self._lock:
                self._active_ids.discard(task_id)
                self._cancel_events.pop(task_id, None)

    # ---- Interactive Sample Seeder (Runs REAL CadQuery sandbox for instant offline CAD verification) ----

    def create_sample_asset(self, sample_key: str) -> dict[str, Any]:
        """Compile a real CadQuery primitive through the real sandbox/validator/renderer to create an interactive asset."""
        preset = SAMPLE_PRESETS.get(sample_key)
        if not preset:
            raise ValueError(f"未知示例类型: {sample_key}，可选: {', '.join(SAMPLE_PRESETS.keys())}")

        prim_path = self.settings.prompts_dir / "primitives" / preset["primitive_file"]
        code = prim_path.read_text(encoding="utf-8")
        task_id = self._new_task_id()

        plan = ObjectPlan(
            object_name=preset["name"],
            object_summary=preset["summary"],
            is_multi_part=False,
            scale_source="hard",
            hard_dimensions_mm=preset["hard_dimensions_mm"],
            estimated_dimensions_mm=preset["hard_dimensions_mm"],
            parts=[PartSpec(name=preset["name"], role=preset["summary"], primitive_type=sample_key)],
            assumptions=preset["assumptions"],
            ssr_plan=preset["ssr_plan"],
            verification_questions=[VQGAQuestion(**q) for q in preset["questions"]],
            recommended_primitives=[preset["primitive_file"].replace(".py", "")],
        )

        self.storage.create_task(
            task_id=task_id,
            name=preset["name"],
            description=preset["summary"],
            dimensions=preset["hard_dimensions_mm"],
            mode="sample",
            status=TaskStatus.VERIFYING.value,
            current_step_msg="正在沙箱内编译示例参数化 CAD 模型...",
        )

        v1_dir = self.storage.version_dir(task_id, 1)
        sb_res = run_cad_code(
            code,
            v1_dir,
            timeout_seconds=self.settings.cad_exec_timeout_seconds,
            export_glb=True,
        )
        if not sb_res.ok or not sb_res.stl_path:
            self.storage.delete_task(task_id)
            raise RuntimeError(f"示例模型编译失败: {sb_res.error_message}")

        val = validate_geometry(
            sb_res.diagnostics,
            hard_dimensions_mm=preset["hard_dimensions_mm"],
            is_multi_part=False,
            params=sb_res.params,
        )
        render_four_view(
            sb_res.stl_path,
            v1_dir / "preview_4view.png",
            thumbnail_png=v1_dir / "thumbnail.png",
            image_size=self.settings.render_image_size,
            prefer_pyvista=self.settings.render_prefer_pyvista,
            bbox_mm=val.bbox_mm,
        )

        # Save isometric render as a reference preview image so Original/Compare button also works nicely
        thumb = v1_dir / "thumbnail.png"
        if thumb.exists():
            from PIL import Image

            with Image.open(thumb) as im:
                im.convert("RGB").save(self.storage.task_dir(task_id) / "input_0.jpg", quality=90)

        self.storage.add_version(
            task_id=task_id,
            version=1,
            edit_type="initial",
            instruction="官方参数化示例资产（真实 OCCT 编译）",
            change_summary="通过 CadQuery 安全沙箱真实编译生成，可直接体验参数微调与多格式导出",
            params=sb_res.params or extract_params(code),
            validation=val.to_dict(),
            vqga_report=None,
            iterations=[
                {
                    "outer_round": 1,
                    "inner_attempt": 1,
                    "phase": "compile",
                    "ok": True,
                    "duration_s": round(sb_res.duration_s, 3),
                    "validation": val.to_dict(),
                    "composite_score": 100.0 if val.passed else 85.0,
                }
            ],
        )

        self.storage.update_task(
            task_id,
            name=preset["name"],
            object_summary=preset["summary"],
            object_plan_json=plan.model_dump(),
            status=TaskStatus.COMPLETED.value,
            current_step_msg="示例参数化模型编译完成",
            live_progress_json={
                "stage": "completed",
                "stage_index": 5,
                "outer_round": 1,
                "max_visual_rounds": 1,
                "inner_attempt": 1,
                "max_compile_retries": 1,
                "progress_pct": 100,
                "message": "示例模型已通过 OCCT 沙箱编译",
                "latest_preview_url": self.storage.to_file_url(v1_dir / "preview_4view.png"),
                "elapsed_s": round(sb_res.duration_s, 2),
                "events": [{"ts": utc_now_iso(), "stage": "completed", "message": "OCCT 沙箱编译、校验与四视图渲染完成", "level": "success"}],
            },
        )
        return self.storage.get_task(task_id)  # type: ignore[return-value]

    # ---- Interactive Dual-Mode Editing ----

    def apply_param_edit(self, task_id: str, base_version: int, param_updates: dict[str, float | int]) -> dict[str, Any]:
        with self._get_task_lock(task_id):
            task = self.storage.get_task(task_id)
            if not task:
                raise KeyError(f"任务不存在: {task_id}")
            base_ver_row = self.storage.get_version(task_id, base_version)
            if not base_ver_row:
                raise KeyError(f"版本 v{base_version} 不存在")

            base_code_path = self.storage.version_dir(task_id, base_version) / "model.py"
            if not base_code_path.exists():
                raise FileNotFoundError(f"版本 v{base_version} 缺少源码文件 model.py")
            base_code = base_code_path.read_text(encoding="utf-8")

            plan_dict = json.loads(task["object_plan_json"]) if task.get("object_plan_json") else {}
            is_multi_part = bool(plan_dict.get("is_multi_part", False))

            new_version = int(task["latest_version"]) + 1
            out_dir = self.storage.version_dir(task_id, new_version)

            editor = EditorAgent(self.llm_client, self.settings)
            try:
                outcome = editor.edit_params(
                    base_code=base_code,
                    param_updates=param_updates,
                    output_dir=out_dir,
                    is_multi_part=is_multi_part,
                )
            except Exception:
                # Remove partial directory on failure
                import shutil

                shutil.rmtree(out_dir, ignore_errors=True)
                raise

            ver_row = self.storage.add_version(
                task_id=task_id,
                version=new_version,
                edit_type="param_edit",
                instruction=f"参数修改 ({', '.join(param_updates.keys())})",
                change_summary=outcome.change_summary,
                params=outcome.params,
                validation=outcome.validation.to_dict(),
                vqga_report=None,
                iterations=[],
            )
            return {
                "task_id": task_id,
                "version": new_version,
                "edit_type": "param_edit",
                "instruction": ver_row["instruction"],
                "change_summary": outcome.change_summary,
                "param_diffs": outcome.param_diffs,
                "glb_url": self.storage.to_file_url(out_dir / "model.glb"),
                "preview_4view_url": self.storage.to_file_url(out_dir / "preview_4view.png"),
                "thumbnail_url": self.storage.to_file_url(out_dir / "thumbnail.png"),
                "params": outcome.params,
                "params_meta": outcome.params_meta,
                "code": outcome.code,
                "validation": outcome.validation.to_dict(),
                "created_at": ver_row["created_at"],
            }

    def apply_nl_edit(self, task_id: str, base_version: int, instruction: str) -> dict[str, Any]:
        with self._get_task_lock(task_id):
            task = self.storage.get_task(task_id)
            if not task:
                raise KeyError(f"任务不存在: {task_id}")
            base_ver_row = self.storage.get_version(task_id, base_version)
            if not base_ver_row:
                raise KeyError(f"版本 v{base_version} 不存在")

            base_code_path = self.storage.version_dir(task_id, base_version) / "model.py"
            if not base_code_path.exists():
                raise FileNotFoundError(f"版本 v{base_version} 缺少源码文件 model.py")
            base_code = base_code_path.read_text(encoding="utf-8")

            base_params = json.loads(base_ver_row.get("params_json") or "{}")
            base_val = json.loads(base_ver_row.get("validation_json") or "{}")
            base_bbox = base_val.get("bbox_mm") or [0.0, 0.0, 0.0]

            plan_dict = json.loads(task["object_plan_json"]) if task.get("object_plan_json") else {}
            is_multi_part = bool(plan_dict.get("is_multi_part", False))

            new_version = int(task["latest_version"]) + 1
            out_dir = self.storage.version_dir(task_id, new_version)

            editor = EditorAgent(self.llm_client, self.settings)
            try:
                outcome = editor.edit_nl(
                    base_code=base_code,
                    base_params=base_params,
                    base_bbox_mm=base_bbox,
                    instruction=instruction,
                    output_dir=out_dir,
                    is_multi_part=is_multi_part,
                )
            except Exception:
                import shutil

                shutil.rmtree(out_dir, ignore_errors=True)
                raise

            ver_row = self.storage.add_version(
                task_id=task_id,
                version=new_version,
                edit_type="nl_edit",
                instruction=instruction.strip(),
                change_summary=outcome.change_summary,
                params=outcome.params,
                validation=outcome.validation.to_dict(),
                vqga_report=None,
                iterations=[],
            )
            return {
                "task_id": task_id,
                "version": new_version,
                "edit_type": "nl_edit",
                "instruction": instruction.strip(),
                "change_summary": outcome.change_summary,
                "param_diffs": outcome.param_diffs,
                "glb_url": self.storage.to_file_url(out_dir / "model.glb"),
                "preview_4view_url": self.storage.to_file_url(out_dir / "preview_4view.png"),
                "thumbnail_url": self.storage.to_file_url(out_dir / "thumbnail.png"),
                "params": outcome.params,
                "params_meta": outcome.params_meta,
                "code": outcome.code,
                "validation": outcome.validation.to_dict(),
                "created_at": ver_row["created_at"],
            }
