"""Task lifecycle, version history, and progress tracking schemas."""

from __future__ import annotations

from enum import Enum
from typing import Any, Optional

from pydantic import BaseModel, Field


class TaskStatus(str, Enum):
    QUEUED = "queued"
    PREPROCESSING = "preprocessing"
    PARSING = "parsing"
    SYNTHESIZING = "synthesizing"
    VERIFYING = "verifying"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class PipelineMode(str, Enum):
    FULL = "full"
    SSR = "ssr"
    ZEROSHOT = "zeroshot"


class ProgressEvent(BaseModel):
    ts: str
    stage: str
    message: str
    level: str = "info"  # info | success | warning | error


class LiveProgress(BaseModel):
    stage: str = "queued"
    stage_index: int = 0  # 0: queued/prep, 1: parse, 2: synth, 3: compile, 4: visual, 5: done
    outer_round: int = 0
    max_visual_rounds: int = 3
    inner_attempt: int = 0
    max_compile_retries: int = 4
    progress_pct: int = 0
    message: str = "任务已排队"
    latest_preview_url: Optional[str] = None
    elapsed_s: float = 0.0
    events: list[ProgressEvent] = Field(default_factory=list)


class IterationRecord(BaseModel):
    outer_round: int = 1
    inner_attempt: int = 1
    phase: str = "compile"  # compile | visual | fallback
    ok: bool = False
    error_summary: str = ""
    duration_s: float = 0.0
    validation: dict[str, Any] = Field(default_factory=dict)
    vqga_report: Optional[dict[str, Any]] = None
    composite_score: Optional[float] = None
    preview_url: Optional[str] = None
    code_file: Optional[str] = None


class VersionSummary(BaseModel):
    version: int
    edit_type: str
    instruction: str = ""
    change_summary: str = ""
    bbox_mm: list[float] = Field(default_factory=list)
    is_valid_brep: bool = True
    mean_rel_error_pct: Optional[float] = None
    created_at: str


class VersionDetail(BaseModel):
    version: int
    edit_type: str
    instruction: str = ""
    change_summary: str = ""
    params: dict[str, float | int] = Field(default_factory=dict)
    params_meta: list[dict[str, Any]] = Field(default_factory=list)
    code: str = ""
    validation: dict[str, Any] = Field(default_factory=dict)
    vqga_report: Optional[dict[str, Any]] = None
    iterations: list[dict[str, Any]] = Field(default_factory=list)
    glb_url: Optional[str] = None
    preview_4view_url: Optional[str] = None
    thumbnail_url: Optional[str] = None
    created_at: str


class CreateTaskResponse(BaseModel):
    task_id: str
    status: str


class TaskListItem(BaseModel):
    id: str
    name: str
    object_summary: str = ""
    status: str
    mode: str
    latest_version: int
    current_step_msg: str = ""
    bbox_mm: list[float] = Field(default_factory=list)
    thumbnail_url: Optional[str] = None
    preview_4view_url: Optional[str] = None
    input_url: Optional[str] = None
    is_valid_brep: Optional[bool] = None
    created_at: str
    updated_at: str


class TaskListResponse(BaseModel):
    items: list[TaskListItem]
    total: int


class TaskDetailResponse(BaseModel):
    id: str
    name: str
    object_summary: str = ""
    description: str = ""
    dimensions: dict[str, float] = Field(default_factory=dict)
    mode: str
    status: str
    current_step_msg: str = ""
    latest_version: int
    error_msg: str = ""
    object_plan: Optional[dict[str, Any]] = None
    live_progress: LiveProgress = Field(default_factory=LiveProgress)
    input_urls: list[str] = Field(default_factory=list)
    versions: list[VersionSummary] = Field(default_factory=list)
    active_version: Optional[VersionDetail] = None
    created_at: str
    updated_at: str
