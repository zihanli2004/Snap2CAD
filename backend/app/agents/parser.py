"""ParserAgent: 2D Vision-Geometry Assisted Open-Category Decomposition, Paradigm Classification & VQGA Planning."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Optional

from app.agents.llm_client import MultimodalLLMClient
from app.agents.rag_retriever import ALL_PATTERN_NAMES
from app.cad.vision_geometry import VisionGeometry2D, extract_multiview_visual_geometry
from app.config import Settings, get_settings
from app.schemas.geometry import CameraPoseEstimate, ObjectPlan, PartSpec, VQGAQuestion


VALID_PARADIGMS = frozenset(
    {
        "planar_2p5d",
        "sheet_metal_assembly",
        "revolve_vessel",
        "freeform_shell",
        "prismatic_bracket",
        "machined_housing",
        "stepped_shaft",
    }
)
VALID_VIEW_TYPES = frozenset({"top_down", "front_oblique", "side_oblique", "three_quarter"})


class ParserAgent:
    """Stage 1: Parse 1-3 photos + 2D visual geometry measurements into a quantitative ObjectPlan."""

    def __init__(
        self,
        llm_client: MultimodalLLMClient,
        settings: Optional[Settings] = None,
    ) -> None:
        self.llm = llm_client
        self.settings = settings or get_settings()
        self.system_prompt = (self.settings.prompts_dir / "parse_system.txt").read_text(encoding="utf-8")

    def parse(
        self,
        *,
        image_paths: list[Path],
        description: str = "",
        hard_dimensions_mm: dict[str, float] | None = None,
        debug_dir: Optional[Path] = None,
    ) -> ObjectPlan:
        plan, _ = self.parse_with_vision(
            image_paths=image_paths,
            description=description,
            hard_dimensions_mm=hard_dimensions_mm,
            debug_dir=debug_dir,
        )
        return plan

    def parse_with_vision(
        self,
        *,
        image_paths: list[Path],
        description: str = "",
        hard_dimensions_mm: dict[str, float] | None = None,
        debug_dir: Optional[Path] = None,
    ) -> tuple[ObjectPlan, Optional[VisionGeometry2D]]:
        hard_dims = {k: float(v) for k, v in (hard_dimensions_mm or {}).items() if v is not None and float(v) > 0}

        # Deterministic Multi-View 2D Vision-to-Geometry extraction (CAD-Assistant inspired Sketch Parameterizer)
        vision_geom: Optional[VisionGeometry2D] = None
        if image_paths and image_paths[0].exists():
            vision_geom, _ = extract_multiview_visual_geometry(image_paths, debug_dir=debug_dir)
            if vision_geom is not None and debug_dir is not None:
                debug_dir.mkdir(parents=True, exist_ok=True)
                (debug_dir / "vision_geometry.json").write_text(
                    json.dumps(vision_geom.to_dict(), ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )

        user_parts = [
            f"用户上传了 {len(image_paths)} 张实物照片（第 1 张为主视角）。",
        ]
        if description.strip():
            user_parts.append(f"用户补充描述：{description.strip()}")
        else:
            user_parts.append("用户未填写文字描述，请直接根据照片推断器物名称、真实厚度、结构部件与用途。")

        if vision_geom is not None and vision_geom.ok and vision_geom.confidence >= 0.35:
            target_hint = max(hard_dims.values()) if hard_dims else None
            # Parser sees the RGB photo directly; provide only safe high-level 2D cues (no raw perspective polygons)
            user_parts.append(
                "## 系统 2D 视觉几何工具辅助参考（请直接以照片三维透视语义为准，切勿将斜拍透视差误判为结构不对称）\n"
                + vision_geom.format_for_prompt(target_major_mm=target_hint, include_2d_contours=False)
            )

        if hard_dims:
            user_parts.append(
                "用户提供了以下关键实测尺寸（单位 mm，必须严格作为 hard_dimensions_mm 硬约束保留）：\n"
                + json.dumps(hard_dims, ensure_ascii=False)
            )
        else:
            user_parts.append(
                "用户未提供实测尺寸（零附加输入模式），请依据日常实体器物常识合理估算 estimated_dimensions_mm（mm），"
                "注意真实板材厚度（如钣金支架底座 2.5~4mm、开瓶器 4~6mm，切勿把薄板估成 15~20mm 厚砖！），"
                "并将 scale_source 设为 'estimated'。"
            )

        user_parts.append("请严格按照系统提示的 JSON 规范输出完整 ObjectPlan（包含 modeling_paradigm、expected_through_holes、camera_pose）。")

        raw = self.llm.chat_json(
            system_prompt=self.system_prompt,
            user_text="\n\n".join(user_parts),
            image_paths=image_paths,
            role="vlm",
        )
        plan = self._normalize_plan(raw, hard_dims, description, vision_geom)
        return plan, vision_geom

    def _normalize_plan(
        self,
        raw: dict[str, Any],
        hard_dims: dict[str, float],
        description: str,
        vision_geom: Optional[VisionGeometry2D] = None,
    ) -> ObjectPlan:
        """Sanitize and enforce invariants on VLM-produced ObjectPlan."""
        parts: list[PartSpec] = []
        for p in raw.get("parts") or []:
            if isinstance(p, dict) and p.get("name"):
                kdims = {}
                for dk, dv in (p.get("key_dimensions_mm") or {}).items():
                    try:
                        fv = float(dv)
                        if fv > 0:
                            kdims[str(dk)] = fv
                    except (TypeError, ValueError):
                        pass
                parts.append(
                    PartSpec(
                        name=str(p["name"]).strip(),
                        role=str(p.get("role", "")).strip(),
                        primitive_type=str(p.get("primitive_type", "extrude")).strip(),
                        spatial_relation=str(p.get("spatial_relation", "")).strip(),
                        key_dimensions_mm=kdims,
                    )
                )

        questions: list[VQGAQuestion] = []
        for idx, q in enumerate(raw.get("verification_questions") or [], start=1):
            if isinstance(q, dict) and q.get("question"):
                questions.append(
                    VQGAQuestion(
                        id=str(q.get("id") or f"Q{idx}"),
                        question=str(q["question"]).strip(),
                        focus_feature=str(q.get("focus_feature", "")).strip(),
                    )
                )
            elif isinstance(q, str) and q.strip():
                questions.append(VQGAQuestion(id=f"Q{idx}", question=q.strip(), focus_feature="核心结构"))

        if len(questions) < 3:
            fallback_qs = [
                VQGAQuestion(id="Q1", question="重建三维模型的整体轮廓、厚度比例与长宽高比例是否与实拍照片一致？", focus_feature="整体轮廓"),
                VQGAQuestion(id="Q2", question="照片中可见的全部贯通孔、镂空槽、开口或核心功能附件是否准确还原？", focus_feature="关键特征"),
                VQGAQuestion(id="Q3", question="模型底部是否平稳落地且各连接部位结构完整无伪造多余件？", focus_feature="结构完整性"),
            ]
            for fq in fallback_qs:
                if len(questions) >= 3:
                    break
                questions.append(VQGAQuestion(id=f"Q{len(questions)+1}", question=fq.question, focus_feature=fq.focus_feature))
        questions = questions[:5]

        est_dims: dict[str, float] = {}
        for k, v in (raw.get("estimated_dimensions_mm") or {}).items():
            try:
                fv = float(v)
                if 1.0 <= fv <= 2500.0:
                    est_dims[str(k).strip().lower()] = round(fv, 2)
            except (TypeError, ValueError):
                pass
        for k, v in hard_dims.items():
            est_dims[k] = v
        if not est_dims:
            est_dims = {"width": 80.0, "depth": 80.0, "height": 80.0}

        name = str(raw.get("object_name") or "").strip()
        if not name:
            name = description.strip()[:12] if description.strip() else "日常参数化器物"
        summary = str(raw.get("object_summary") or description or name).strip()

        # Paradigm normalization + heuristic fallback
        raw_paradigm = str(raw.get("modeling_paradigm") or "").strip().lower()
        if raw_paradigm not in VALID_PARADIGMS:
            raw_paradigm = self._infer_paradigm(parts, f"{name} {summary}", est_dims)

        # Expected through-holes normalization
        try:
            exp_holes = max(0, min(20, int(raw.get("expected_through_holes", 0))))
        except (TypeError, ValueError):
            exp_holes = 0
        if exp_holes == 0 and raw_paradigm == "planar_2p5d" and vision_geom is not None and vision_geom.is_clean_isolated_object:
            exp_holes = min(6, len(vision_geom.holes))

        # Camera pose normalization
        raw_pose = raw.get("camera_pose") if isinstance(raw.get("camera_pose"), dict) else {}
        view_type = str(raw_pose.get("view_type") or "").strip().lower()
        if view_type not in VALID_VIEW_TYPES:
            view_type = "top_down" if raw_paradigm == "planar_2p5d" else "three_quarter"
        try:
            az = max(-180.0, min(180.0, float(raw_pose.get("azimuth_deg", 0.0 if view_type == "top_down" else 35.0))))
        except (TypeError, ValueError):
            az = 0.0 if view_type == "top_down" else 35.0
        try:
            el = max(-10.0, min(90.0, float(raw_pose.get("elevation_deg", 85.0 if view_type == "top_down" else 28.0))))
        except (TypeError, ValueError):
            el = 85.0 if view_type == "top_down" else 28.0
        camera_pose = CameraPoseEstimate(view_type=view_type, azimuth_deg=az, elevation_deg=el)  # type: ignore[arg-type]

        rec_prims = [str(p).strip() for p in (raw.get("recommended_primitives") or []) if str(p).strip() in ALL_PATTERN_NAMES]
        if not rec_prims:
            rec_prims = self._infer_primitives(parts, f"{name} {summary}", raw_paradigm)

        # Enforce paradigm-to-primitive compatibility so incompatible templates don't pollute modeling
        if raw_paradigm == "freeform_shell" or "loft_freeform" in rec_prims:
            rec_prims = ["loft_freeform"]
        elif raw_paradigm == "planar_2p5d":
            if "perforated_plate_clamp" in rec_prims:
                rec_prims = ["perforated_plate_clamp", "planar_contour_2p5d"]
            else:
                rec_prims = ["planar_contour_2p5d"]
        elif raw_paradigm == "sheet_metal_assembly":
            rec_prims = ["sheet_metal_assembly"]
        elif raw_paradigm == "machined_housing":
            rec_prims = ["machined_housing"] + [p for p in rec_prims if p in ("perforated_plate_clamp", "boolean_array")][:1]
        elif raw_paradigm == "stepped_shaft":
            rec_prims = ["stepped_shaft_flange"] + [p for p in rec_prims if p in ("revolve_sweep", "boolean_array")][:1]
        elif "sweep_handle" in rec_prims and "boolean_array" in rec_prims:
            rec_prims = ["sweep_handle"]

        assumptions = [str(a).strip() for a in (raw.get("assumptions") or []) if str(a).strip()]
        if not assumptions:
            assumptions = ["主体采用常规对称结构假设，底面平整贴合 Z=0 平面"]

        ssr_plan = [str(s).strip() for s in (raw.get("ssr_plan") or []) if str(s).strip()]
        if not ssr_plan:
            ssr_plan = [
                "Sketch: 绘制主体核心截面草图",
                "Feature: 通过拉伸或回转生成主实体结构",
                "Refinement: 切割孔槽或抽壳，并对关键棱边施加安全圆角",
            ]

        return ObjectPlan(
            object_name=name[:24],
            object_summary=summary,
            modeling_paradigm=raw_paradigm,  # type: ignore[arg-type]
            expected_through_holes=exp_holes,
            camera_pose=camera_pose,
            is_multi_part=bool(raw.get("is_multi_part", False)),
            scale_source="hard" if hard_dims else "estimated",
            hard_dimensions_mm=hard_dims,
            estimated_dimensions_mm=est_dims,
            parts=parts,
            assumptions=assumptions[:6],
            ssr_plan=ssr_plan[:8],
            verification_questions=questions,
            recommended_primitives=rec_prims[:2],
        )

    @staticmethod
    def _infer_paradigm(parts: list[PartSpec], text: str, est_dims: dict[str, float]) -> str:
        blob = (text + " " + " ".join(f"{p.name} {p.primitive_type} {p.spatial_relation}" for p in parts)).lower()
        if any(k in blob for k in ("开瓶器", "扳手", "垫片", "钥匙", "吊牌", "扁平", "安装板", "定位板", "法兰板", "opener", "wrench", "gasket", "mounting plate", "baseplate")):
            return "planar_2p5d"
        if any(k in blob for k in ("手机支架", "平板支架", "折叠支架", "铰链", "转盘", "旋转底座", "承托爪", "背板", "phone stand", "hinge", "sheet metal")):
            return "sheet_metal_assembly"
        if any(k in blob for k in ("泵", "电机", "马达", "键槽", "阶梯轴", "接近开关", "圆柱传感器", "螺纹柱", "六角螺母", "pump", "motor", "shaft", "keyway", "proximity", "threaded", "locknut", "valve", "coupling")):
            return "stepped_shaft"
        if any(k in blob for k in ("仪表", "控制器", "流量计", "编码器", "执行器", "驱动器", "机加工壳体", "传感器盒", "controller", "meter", "encoder", "actuator", "housing", "enclosure", "manifold")):
            return "machined_housing"
        if any(k in blob for k in ("鼠标", "mouse", "流线", "鹅卵石", "人体工学", "loft")):
            return "freeform_shell"
        if any(k in blob for k in ("火锅", "保温杯", "水杯", "杯", "瓶", "碗", "壶", "罐", "revolve", "回转")):
            return "revolve_vessel"
        # Thin flat bbox heuristic
        dims = sorted([v for k, v in est_dims.items() if k in ("width", "depth", "length", "height") and v > 0])
        if len(dims) == 3 and dims[0] <= 10.0 and dims[2] / max(dims[0], 0.1) >= 8.0:
            return "planar_2p5d"
        return "prismatic_bracket"

    @staticmethod
    def _infer_primitives(parts: list[PartSpec], summary: str, paradigm: str) -> list[str]:
        blob = (summary + " " + " ".join(f"{p.name} {p.primitive_type}" for p in parts)).lower()
        if paradigm == "planar_2p5d":
            if any(k in blob for k in ("安装板", "定位板", "法兰板", "沉头", "沉孔", "中心孔", "mounting plate", "counterbore", "center bore", "bolt")):
                return ["perforated_plate_clamp"]
            return ["planar_contour_2p5d"]
        if paradigm == "sheet_metal_assembly":
            return ["sheet_metal_assembly"]
        if paradigm == "freeform_shell":
            return ["loft_freeform"]
        if paradigm == "machined_housing":
            return ["machined_housing"]
        if paradigm == "stepped_shaft":
            return ["stepped_shaft_flange"]
        chosen: list[str] = []
        if any(k in blob for k in ("sweep", "handle", "提手", "把手", "拎环", "火锅", "茶壶", "马克杯", "双耳", "锅")):
            chosen.append("sweep_handle")
        if any(k in blob for k in ("revolve", "杯", "瓶", "碗", "筒", "罐", "灯罩", "圆柱", "回转", "保温杯")):
            chosen.append("revolve_sweep")
        if any(k in blob for k in ("array", "pattern", "hole", "孔", "角码", "连接", "加强筋", "法兰", "bracket")):
            chosen.append("boolean_array")
        if any(k in blob for k in ("extrude", "shell", "slot", "盒", "槽", "支架", "壳", "托")):
            chosen.append("extrude_shell")
        return chosen[:2] if chosen else ["extrude_shell"]
