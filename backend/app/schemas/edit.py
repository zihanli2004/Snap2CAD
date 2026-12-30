"""Request and response schemas for interactive parameter/NL editing and runtime settings."""

from __future__ import annotations

from typing import Any, Optional

from pydantic import BaseModel, Field


class ParamEditRequest(BaseModel):
    base_version: int = Field(..., ge=1, description="基于哪个版本号进行参数修改")
    params: dict[str, float | int] = Field(..., min_length=1, description="要修改的参数键值对")


class NLEditRequest(BaseModel):
    base_version: int = Field(..., ge=1, description="基于哪个版本号进行自然语言修改")
    instruction: str = Field(..., min_length=1, max_length=600, description="用户自然语言修改指令")


class EditResponse(BaseModel):
    task_id: str
    version: int
    edit_type: str
    instruction: str = ""
    change_summary: str
    param_diffs: dict[str, list[float | int]] = Field(default_factory=dict)
    glb_url: Optional[str] = None
    preview_4view_url: Optional[str] = None
    thumbnail_url: Optional[str] = None
    params: dict[str, float | int] = Field(default_factory=dict)
    params_meta: list[dict[str, Any]] = Field(default_factory=list)
    code: str
    validation: dict[str, Any] = Field(default_factory=dict)
    created_at: str


class RuntimeConfigUpdateRequest(BaseModel):
    vlm_base_url: Optional[str] = None
    vlm_api_key: Optional[str] = None
    vlm_model: Optional[str] = None
    code_llm_base_url: Optional[str] = None
    code_llm_api_key: Optional[str] = None
    code_llm_model: Optional[str] = None


class SystemStatusResponse(BaseModel):
    status: str = "ok"
    vlm_configured: bool
    cadquery_ready: bool
    active_tasks: int
    max_compile_retries: int
    max_visual_rounds: int
