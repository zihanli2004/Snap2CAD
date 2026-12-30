"""EditorAgent: Dual-mode interactive editing (Mode A: AST instant param rebuild, Mode B: NL targeted code edit)."""

from __future__ import annotations

import json
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from app.agents.llm_client import LLMConfigurationError, MultimodalLLMClient
from app.cad.exporter import extract_params, extract_params_metadata, update_params_in_code
from app.cad.renderer import render_four_view
from app.cad.sandbox import diagnose_cad_error_hint, run_cad_code
from app.cad.validator import ValidationResult, validate_geometry
from app.config import Settings, get_settings


@dataclass
class EditOutcome:
    ok: bool
    code: str
    params: dict[str, float | int]
    params_meta: list[dict[str, Any]]
    param_diffs: dict[str, list[float | int]]
    change_summary: str
    validation: ValidationResult
    error_message: str = ""
    attempts_used: int = 1


class EditorAgent:
    """Stage 4: Instant AST parameter editing & Natural Language targeted CAD editing."""

    def __init__(
        self,
        llm_client: MultimodalLLMClient,
        settings: Optional[Settings] = None,
    ) -> None:
        self.llm = llm_client
        self.settings = settings or get_settings()
        self.edit_system_prompt = (self.settings.prompts_dir / "edit_system.txt").read_text(encoding="utf-8")
        self.refine_system_prompt = (self.settings.prompts_dir / "refine_system.txt").read_text(encoding="utf-8")

    def edit_params(
        self,
        *,
        base_code: str,
        param_updates: dict[str, float | int],
        output_dir: Path,
        is_multi_part: bool = False,
        hard_dimensions_mm: dict[str, float] | None = None,
        estimated_dimensions_mm: dict[str, float] | None = None,
    ) -> EditOutcome:
        """
        Mode A: AST-patch PARAMS dictionary in-place (preserving comments), run sandbox in ~1-2s.
        If extreme values trigger an OCCT crash (e.g. fillet too large), optionally attempt 1 LLM fault-tolerance repair.
        """
        new_code, raw_diffs = update_params_in_code(base_code, param_updates)
        if not raw_diffs:
            raise ValueError("参数值与当前版本完全一致，未发生修改")

        output_dir.mkdir(parents=True, exist_ok=True)
        sb_res = run_cad_code(
            new_code,
            output_dir,
            timeout_seconds=self.settings.cad_exec_timeout_seconds,
            export_glb=True,
        )

        used_llm_fallback = False
        if not sb_res.ok and self.settings.is_vlm_configured:
            # 1 targeted local tolerance repair if e.g. fillet radius conflicts with new wall thickness
            try:
                repaired = self._repair_param_conflict(new_code, raw_diffs, sb_res.error_message, sb_res.traceback_short)
                sb_retry = run_cad_code(
                    repaired,
                    output_dir,
                    timeout_seconds=self.settings.cad_exec_timeout_seconds,
                    export_glb=True,
                )
                if sb_retry.ok:
                    new_code = repaired
                    sb_res = sb_retry
                    used_llm_fallback = True
            except Exception:
                pass

        if not sb_res.ok:
            raise RuntimeError(
                f"参数修改后导致 CAD 几何构建冲突（{sb_res.error_type}: {sb_res.error_message}）。"
                "建议检查圆角半径是否超过新壁厚，或适当缩小跨度后重试。"
            )

        # In interactive param edit, user intentionally changed dimensions, so use soft validation unless brep fails
        val = validate_geometry(
            sb_res.diagnostics,
            hard_dimensions_mm=None,
            estimated_dimensions_mm=None,
            is_multi_part=is_multi_part,
            params=sb_res.params,
        )
        if not val.is_valid_brep:
            raise RuntimeError(
                "参数修改后 B-rep 拓扑校验失败：" + "；".join(val.issues)
            )

        assert sb_res.stl_path is not None
        render_four_view(
            sb_res.stl_path,
            output_dir / "preview_4view.png",
            thumbnail_png=output_dir / "thumbnail.png",
            image_size=self.settings.render_image_size,
            prefer_pyvista=self.settings.render_prefer_pyvista,
            bbox_mm=val.bbox_mm,
        )

        params_meta = extract_params_metadata(new_code)
        label_by_key = {m["key"]: (m["label"], m["unit"]) for m in params_meta}
        summary_parts = []
        param_diffs: dict[str, list[float | int]] = {}
        for k, (old_v, new_v) in raw_diffs.items():
            param_diffs[k] = [old_v, new_v]
            lbl, unit = label_by_key.get(k, (k, ""))
            summary_parts.append(f"{lbl} {old_v}{unit} → {new_v}{unit}")

        change_summary = "参数直改：" + "，".join(summary_parts)
        if used_llm_fallback:
            change_summary += "（已自动适配几何容错）"

        return EditOutcome(
            ok=True,
            code=new_code,
            params=extract_params(new_code),
            params_meta=params_meta,
            param_diffs=param_diffs,
            change_summary=change_summary,
            validation=val,
            attempts_used=2 if used_llm_fallback else 1,
        )

    def edit_nl(
        self,
        *,
        base_code: str,
        base_params: dict[str, float | int],
        base_bbox_mm: list[float],
        instruction: str,
        output_dir: Path,
        is_multi_part: bool = False,
    ) -> EditOutcome:
        """
        Mode B: Natural language targeted code modification with up to `nl_edit_compile_retries`
        fast inner compile/geometry self-repairs.
        """
        user_text = (
            f"## 用户自然语言修改指令\n{instruction.strip()}\n\n"
            f"## 当前模型包围盒 (X × Y × Z, mm)\n{base_bbox_mm}\n\n"
            f"## 当前顶层 PARAMS\n```json\n{json.dumps(base_params, ensure_ascii=False, indent=2)}\n```\n\n"
            f"## 当前 CadQuery 源码\n```python\n{base_code}\n```\n\n"
            "请遵循最小侵入改动原则完成修改，并仅输出包含 `change_summary` 与 `code` 的合法 JSON。"
        )
        raw = self.llm.chat_json(
            system_prompt=self.edit_system_prompt,
            user_text=user_text,
            role="code",
        )

        change_summary = str(raw.get("change_summary") or f"按指令完成修改：{instruction.strip()}").strip()
        candidate_code = str(raw.get("code") or "").strip()
        if not candidate_code:
            raise RuntimeError("模型未返回修改后的代码")
        # Strip accidental markdown fences inside JSON code string
        if candidate_code.startswith("```"):
            from app.agents.llm_client import extract_python_code

            candidate_code = extract_python_code(candidate_code)

        retries = max(1, self.settings.nl_edit_compile_retries)
        attempts_dir = output_dir / "attempts"
        attempts_dir.mkdir(parents=True, exist_ok=True)
        last_err = ""
        sb_res = None
        val = None

        for attempt in range(1, retries + 1):
            attempt_dir = attempts_dir / f"nl_c{attempt}"
            sb_res = run_cad_code(
                candidate_code,
                attempt_dir,
                timeout_seconds=self.settings.cad_exec_timeout_seconds,
                export_glb=False,
            )
            if sb_res.ok:
                val = validate_geometry(
                    sb_res.diagnostics,
                    hard_dimensions_mm=None,
                    estimated_dimensions_mm=None,
                    is_multi_part=is_multi_part,
                    params=sb_res.params,
                )
                if val.is_valid_brep and not val.disconnected_solids:
                    break
                last_err = val.format_feedback()
            else:
                hint = diagnose_cad_error_hint(sb_res.error_type, sb_res.error_message, sb_res.traceback_short)
                last_err = f"{sb_res.error_type}: {sb_res.error_message}\n{sb_res.traceback_short}"
                if hint:
                    last_err += f"\n\n{hint}"

            if attempt < retries:
                candidate_code = self._repair_nl_attempt(
                    code=candidate_code,
                    instruction=instruction,
                    error_report=last_err,
                )

        if sb_res is None or not sb_res.ok or val is None or not val.is_valid_brep:
            raise RuntimeError(f"自然语言修改后的模型未能通过编译/B-rep 校验：{last_err[:400]}")

        # Materialize winning edit into output_dir
        output_dir.mkdir(parents=True, exist_ok=True)
        (output_dir / "model.py").write_text(candidate_code, encoding="utf-8")
        if sb_res.step_path and sb_res.step_path.exists():
            shutil.copy2(sb_res.step_path, output_dir / "model.step")
        if sb_res.stl_path and sb_res.stl_path.exists():
            shutil.copy2(sb_res.stl_path, output_dir / "model.stl")

        from app.cad.exporter import stl_to_glb

        final_stl = output_dir / "model.stl"
        stl_to_glb(final_stl, output_dir / "model.glb")
        render_four_view(
            final_stl,
            output_dir / "preview_4view.png",
            thumbnail_png=output_dir / "thumbnail.png",
            image_size=self.settings.render_image_size,
            prefer_pyvista=self.settings.render_prefer_pyvista,
            bbox_mm=val.bbox_mm,
        )

        new_params = extract_params(candidate_code)
        params_meta = extract_params_metadata(candidate_code)
        param_diffs: dict[str, list[float | int]] = {}
        for k, new_v in new_params.items():
            if k not in base_params:
                param_diffs[k] = [0, new_v]
            elif float(base_params[k]) != float(new_v):
                param_diffs[k] = [base_params[k], new_v]

        return EditOutcome(
            ok=True,
            code=candidate_code,
            params=new_params,
            params_meta=params_meta,
            param_diffs=param_diffs,
            change_summary=change_summary,
            validation=val,
            attempts_used=attempt,
        )

    def _repair_param_conflict(
        self,
        code: str,
        diffs: dict[str, tuple[float | int, float | int]],
        err_msg: str,
        tb_short: str,
    ) -> str:
        user_text = (
            "用户通过参数表单修改了 PARAMS 数值，导致局部几何操作（常见如圆角过大或布尔干涉）报错。\n"
            f"用户修改的参数：{json.dumps({k: list(v) for k, v in diffs.items()}, ensure_ascii=False)}\n"
            f"报错信息：{err_msg}\n精简堆栈：\n{tb_short}\n\n"
            f"当前代码：\n```python\n{code}\n```\n\n"
            "请在不改变用户刚刚设置的目标参数值的前提下，仅增强局部容错（例如钳位圆角半径或避免布尔自交），输出完整 ```python ... ``` 代码。"
        )
        return self.llm.chat_python_code(
            system_prompt=self.refine_system_prompt,
            user_text=user_text,
            role="code",
        )

    def _repair_nl_attempt(self, *, code: str, instruction: str, error_report: str) -> str:
        user_text = (
            f"用户自然语言修改指令：{instruction}\n"
            f"以下修改后的 CadQuery 代码未通过沙箱或 B-rep 校验：\n{error_report}\n\n"
            f"当前代码：\n```python\n{code}\n```\n\n"
            "请快速修复错误并保持满足用户的修改意图，仅输出完整 ```python ... ``` 代码块。"
        )
        return self.llm.chat_python_code(
            system_prompt=self.refine_system_prompt,
            user_text=user_text,
            role="code",
        )
