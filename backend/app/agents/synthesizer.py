"""SynthesizerAgent: RAG-Guided SSR Parametric CadQuery Synthesis + Parallel Best-of-N Hypothesis Generation."""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Optional

from app.agents.llm_client import MultimodalLLMClient
from app.agents.rag_retriever import retrieve_cad_patterns
from app.config import Settings, get_settings
from app.schemas.geometry import ObjectPlan


class SynthesizerAgent:
    """Stage 2: Synthesize clean, parametric CadQuery code guided by ObjectPlan, 2D Vision Geometry, and CAD Pattern RAG."""

    def __init__(
        self,
        llm_client: MultimodalLLMClient,
        settings: Optional[Settings] = None,
    ) -> None:
        self.llm = llm_client
        self.settings = settings or get_settings()
        self.system_prompt = (self.settings.prompts_dir / "synth_system.txt").read_text(encoding="utf-8")
        self.primitives_dir = self.settings.prompts_dir / "primitives"

    def _build_rag_snippets(self, plan: ObjectPlan, description: str = "", vision_geom: Any = None) -> str:
        retrieved = retrieve_cad_patterns(
            plan,
            primitives_dir=self.primitives_dir,
            top_k=2,
            extra_query=description,
            vision_geom=vision_geom,
        )
        sections: list[str] = []
        for entry, code in retrieved:
            sections.append(f"### 检索到的工程 CAD 范式：{entry.name}.py（{entry.title}）\n```python\n{code}\n```")
        return "\n\n".join(sections)

    @staticmethod
    def _estimate_major_mm(plan: ObjectPlan) -> Optional[float]:
        vals = [
            float(v)
            for k, v in plan.estimated_dimensions_mm.items()
            if k not in ("wall_thickness", "thickness", "shell_thickness") and float(v) > 0
        ]
        return max(vals) if vals else None

    def _build_user_prompt(
        self,
        *,
        plan: ObjectPlan,
        description: str = "",
        vision_geom: Any = None,
        vision_geom_text: str = "",
        strategy_hint: str = "",
    ) -> str:
        snippets = self._build_rag_snippets(plan, description=description, vision_geom=vision_geom)

        vg_block = ""
        include_2d = plan.modeling_paradigm == "planar_2p5d" and plan.camera_pose.view_type == "top_down"
        if vision_geom_text.strip():
            vg_block = vision_geom_text.strip()
        elif vision_geom is not None and getattr(vision_geom, "ok", False):
            vg_block = vision_geom.format_for_prompt(
                target_major_mm=self._estimate_major_mm(plan),
                include_2d_contours=include_2d,
            )

        vg_section = (
            f"## 2D 视觉几何工具实测数据（请重点参考对称度、长宽比、检出通孔数与归一化轮廓/孔位坐标）\n{vg_block}\n\n"
            if vg_block
            else ""
        )
        strategy_section = f"## 本分支建模策略要求\n{strategy_hint.strip()}\n\n" if strategy_hint.strip() else ""

        return (
            "请结合下方结构规划（ObjectPlan）、2D 视觉几何实测数据以及检索到的 CadQuery 工程范式，"
            "生成一份可直接执行的、参数化结构清晰的 CadQuery 2.8 Python 脚本。\n\n"
            f"## 结构规划 ObjectPlan\n```json\n{json.dumps(plan.model_dump(), ensure_ascii=False, indent=2)}\n```\n\n"
            f"{vg_section}"
            f"{strategy_section}"
            f"## 检索到的工程 CAD 范式参考（请学习其局部坐标系、通孔防填死与 API 稳健写法，参数与结构严格按当前实物重建）\n{snippets}\n\n"
            "请特别注意：\n"
            "1. 顶部声明 PARAMS 字典并带中文注释与单位；\n"
            "2. 所有核心特征（包括全部通孔/沉孔/镂空、真实板厚/轴径比例、阶梯凸台/法兰/外伸轴/折弯件/铰链/曲面附件）必须 100% 忠实构建；\n"
            "3. 若为倾斜板件/折弯装配体（sheet_metal_assembly），必须先在平坦局部坐标系完成外圆角、全部开孔与折弯，最后统一 `.rotate().translate()` 装配；\n"
            "4. 若为带通孔/沉孔件（planar_2p5d / perforated_plate / machined_housing / stepped_shaft），先合并全部主体实心结构，最后一步用超出板厚的独立切刀统一切穿全部孔洞，绝不可被 `.union()` 填死；\n"
            "5. 可直接调用沙箱内置几何工具 `surface_z_at(shape, x, y)`、`bbox_of(shape)`、`center_of(shape)`、`measure_clearance(a, b)` 实现精准定位；\n"
            "6. 最终实体赋值给 `result`，底面贴合 Z=0、XY 居中，仅输出 ```python ... ``` 代码块。"
        )

    def synthesize(
        self,
        *,
        plan: Optional[ObjectPlan],
        image_paths: list[Path],
        mode: str = "full",
        description: str = "",
        hard_dimensions_mm: dict[str, float] | None = None,
        vision_geom: Any = None,
        vision_geom_text: str = "",
        strategy_hint: str = "",
        temperature: Optional[float] = None,
        role_override: Optional[str] = None,
    ) -> str:
        if mode == "zeroshot":
            return self._synthesize_zeroshot(
                image_paths=image_paths,
                description=description,
                hard_dimensions_mm=hard_dimensions_mm,
            )

        assert plan is not None, "SSR/Full 模式必须先经过 ParserAgent 生成 ObjectPlan"
        user_prompt = self._build_user_prompt(
            plan=plan,
            description=description,
            vision_geom=vision_geom,
            vision_geom_text=vision_geom_text,
            strategy_hint=strategy_hint,
        )
        # Default to visually-grounded VLM for single-shot SSR/Full when hybrid vision synthesis is enabled
        # so the synthesizer directly sees the reference photo rather than coding blind.
        target_role = role_override or ("vlm" if self.settings.visual_synth_hybrid_branch else "code")
        return self.llm.chat_python_code(
            system_prompt=self.system_prompt,
            user_text=user_prompt,
            image_paths=image_paths,
            role=target_role,
            temperature=temperature,
        )

    def synthesize_candidates(
        self,
        *,
        plan: Optional[ObjectPlan],
        image_paths: list[Path],
        mode: str = "full",
        description: str = "",
        hard_dimensions_mm: dict[str, float] | None = None,
        vision_geom: Any = None,
        vision_geom_text: str = "",
        num_candidates: int = 2,
    ) -> list[str]:
        """
        Generate N diverse initial CadQuery hypotheses in parallel (Heterogeneous Best-of-N):
        - Branch 1 (Visually-Grounded VLM): directly inspects the reference photo + ObjectPlan + RAG
          to maximize visual-structural fidelity (subtle proportions, cutouts, bosses, contours).
        - Branch 2 (Dedicated Code Reasoning LLM): focuses on clean modular local coordinates,
          strict parametric coupling, and robust CadQuery 2.8 syntax.
        - Branch 3 (optional, VLM high-detail): explores an alternative structural decomposition.
        """
        n = max(1, min(4, int(num_candidates)))
        if mode != "full" or plan is None or n == 1:
            return [
                self.synthesize(
                    plan=plan,
                    image_paths=image_paths,
                    mode=mode,
                    description=description,
                    hard_dimensions_mm=hard_dimensions_mm,
                    vision_geom=vision_geom,
                    vision_geom_text=vision_geom_text,
                )
            ]

        hybrid = self.settings.visual_synth_hybrid_branch
        branch_specs = [
            (
                "分支 A（视觉直觉高保真构造）：直接对照参考照片的真实三维轮廓、孔位、阶梯比例与子部件细节，结合检索范式以模块化局部坐标构建，追求最高视觉忠实度。",
                self.settings.llm_temperature,
                "vlm" if hybrid else "code",
            ),
            (
                "分支 B（参数化解析稳健构造）：严格按 ObjectPlan 与实测尺寸采用简洁稳健的解析原语、局部坐标系分件函数与独立切刀构造，确保单连通、零空切与清晰 PARAMS 耦合。",
                min(0.42, self.settings.llm_temperature + 0.15),
                "code",
            ),
            (
                "分支 C（多特征细节强化构造）：直接对照参考照片补充次级功能特征（沉头孔、台阶止口、键槽、倒角与辅助连接件），在保持单实体合法前提下最大化几何完整度。",
                min(0.52, self.settings.llm_temperature + 0.24),
                "vlm" if hybrid else "code",
            ),
            (
                "分支 D（紧凑对称极简构造）：优先以强对称与简洁布尔运算重构主体轮廓与全部核心通孔，减少复杂样条出错风险。",
                min(0.55, self.settings.llm_temperature + 0.28),
                "code",
            ),
        ][:n]

        codes: list[Optional[str]] = [None] * len(branch_specs)

        def _gen(idx: int, hint: str, temp: float, role: str) -> tuple[int, Optional[str]]:
            try:
                c = self.synthesize(
                    plan=plan,
                    image_paths=image_paths,
                    mode=mode,
                    description=description,
                    hard_dimensions_mm=hard_dimensions_mm,
                    vision_geom=vision_geom,
                    vision_geom_text=vision_geom_text,
                    strategy_hint=hint,
                    temperature=temp,
                    role_override=role,
                )
                return idx, c
            except Exception:
                return idx, None

        with ThreadPoolExecutor(max_workers=len(branch_specs)) as ex:
            futs = [ex.submit(_gen, i, h, t, r) for i, (h, t, r) in enumerate(branch_specs)]
            for fut in futs:
                idx, c = fut.result()
                codes[idx] = c

        valid = [c for c in codes if c and c.strip()]
        if not valid:
            # Final synchronous fallback so caller receives concrete exception if API is down
            valid.append(
                self.synthesize(
                    plan=plan,
                    image_paths=image_paths,
                    mode=mode,
                    description=description,
                    hard_dimensions_mm=hard_dimensions_mm,
                    vision_geom=vision_geom,
                    vision_geom_text=vision_geom_text,
                )
            )
        return valid

    def _synthesize_zeroshot(
        self,
        *,
        image_paths: list[Path],
        description: str = "",
        hard_dimensions_mm: dict[str, float] | None = None,
    ) -> str:
        """Controlled zero-shot baseline: single photo directly to CadQuery without SSR or primitives."""
        system = (
            "你是一名 CadQuery CAD 程序员。请根据用户提供的物体照片编写可运行的 CadQuery Python 代码。"
            "仅允许导入 cadquery、math、numpy；在顶部声明 PARAMS 数值字典；最终结果赋值给变量 `result`；"
            "所有尺寸单位为毫米（mm），仅输出 ```python ... ``` 代码块。"
        )
        lines = ["请根据这张照片直接编写 CadQuery 代码重建该三维物体。"]
        if description.strip():
            lines.append(f"附加描述：{description.strip()}")
        if hard_dimensions_mm:
            lines.append(f"实测尺寸 (mm)：{json.dumps(hard_dimensions_mm, ensure_ascii=False)}")
        return self.llm.chat_python_code(
            system_prompt=system,
            user_text="\n".join(lines),
            image_paths=image_paths[:1],
            role="vlm",
        )
