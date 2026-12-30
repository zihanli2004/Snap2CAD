"""Geometry planning, part decomposition, and VQGA verification schemas."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class PartSpec(BaseModel):
    name: str = Field(..., description="部件中文或中英名称")
    role: str = Field(default="", description="功能说明")
    primitive_type: str = Field(
        default="extrude",
        description="主建模原语: extrude / revolve / sweep / loft / shell / boolean / pattern",
    )
    spatial_relation: str = Field(default="", description="与其他部件的空间连接关系")
    key_dimensions_mm: dict[str, float] = Field(default_factory=dict)


class VQGAQuestion(BaseModel):
    id: str = Field(..., description="问题编号，如 Q1")
    question: str = Field(..., description="面向四视图与原图对照的可视觉判定是非题")
    focus_feature: str = Field(default="", description="重点检查的几何特征")


class VQGAItemResult(BaseModel):
    id: str = Field(default="")
    question: str = Field(...)
    answer: Literal["Yes", "No", "Unclear"] = Field(default="Unclear")
    reason: str = Field(default="")


class VQGAReport(BaseModel):
    round: int = Field(default=1)
    visual_score: float = Field(default=5.0, ge=0.0, le=10.0)
    yes_count: int = Field(default=0, ge=0)
    total_count: int = Field(default=0, ge=0)
    yes_ratio: float = Field(default=0.0, ge=0.0, le=1.0)
    items: list[VQGAItemResult] = Field(default_factory=list)
    overall_feedback: str = Field(default="")
    refinement_mode: Literal["param_only", "structural_rewrite"] = Field(default="structural_rewrite")
    passed: bool = Field(default=False)


class CameraPoseEstimate(BaseModel):
    view_type: Literal["top_down", "front_oblique", "side_oblique", "three_quarter"] = Field(default="three_quarter")
    azimuth_deg: float = Field(default=35.0, ge=-180.0, le=180.0)
    elevation_deg: float = Field(default=28.0, ge=-10.0, le=90.0)


class ObjectPlan(BaseModel):
    object_name: str = Field(default="日常参数化模型", description="简短准确的器物中文名（2~10字）")
    object_summary: str = Field(default="", description="一句话结构概括")
    modeling_paradigm: Literal[
        "planar_2p5d",
        "sheet_metal_assembly",
        "revolve_vessel",
        "freeform_shell",
        "prismatic_bracket",
        "machined_housing",
        "stepped_shaft",
    ] = Field(
        default="prismatic_bracket",
        description="主建模范式分类，用于驱动工具链与拓扑校验",
    )
    expected_through_holes: int = Field(
        default=0,
        ge=0,
        le=20,
        description="主主体板上清晰可见的贯通孔/镂空槽数量（用于拓扑防漏切校验）",
    )
    camera_pose: CameraPoseEstimate = Field(default_factory=CameraPoseEstimate)
    is_multi_part: bool = Field(default=False, description="是否为有意分离的多独立构件")
    scale_source: Literal["hard", "estimated"] = Field(default="estimated")
    hard_dimensions_mm: dict[str, float] = Field(default_factory=dict)
    estimated_dimensions_mm: dict[str, float] = Field(
        default_factory=lambda: {"width": 80.0, "depth": 80.0, "height": 80.0}
    )
    parts: list[PartSpec] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)
    ssr_plan: list[str] = Field(default_factory=list)
    verification_questions: list[VQGAQuestion] = Field(default_factory=list)
    recommended_primitives: list[str] = Field(
        default_factory=lambda: ["extrude_shell"],
        description="1~2 个最相关通用原语名",
    )
