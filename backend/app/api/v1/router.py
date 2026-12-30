"""API v1 router aggregation, health check, and runtime LLM configuration endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request

from app.api.v1 import edit, export, tasks
from app.api.v1.deps import get_task_manager
from app.config import Settings
from app.schemas.edit import RuntimeConfigUpdateRequest, SystemStatusResponse
from app.services.task_manager import TaskManager


api_router = APIRouter(prefix="/api/v1")


def _check_cadquery_ready() -> bool:
    try:
        import cadquery  # noqa: F401

        return True
    except Exception:
        return False


def _app_settings(request: Request) -> Settings:
    return request.app.state.settings


@api_router.get("/health", response_model=SystemStatusResponse, tags=["system"])
def health_status(
    request: Request,
    tm: TaskManager = Depends(get_task_manager),
) -> SystemStatusResponse:
    s = _app_settings(request)
    return SystemStatusResponse(
        status="ok",
        vlm_configured=s.is_vlm_configured,
        cadquery_ready=_check_cadquery_ready(),
        active_tasks=tm.active_task_count,
        max_compile_retries=s.max_compile_retries,
        max_visual_rounds=s.max_visual_rounds,
    )


@api_router.post("/config/runtime", response_model=SystemStatusResponse, tags=["system"])
def update_runtime_config(
    request: Request,
    body: RuntimeConfigUpdateRequest,
    tm: TaskManager = Depends(get_task_manager),
) -> SystemStatusResponse:
    """Update VLM/Code LLM credentials in memory for the running server session."""
    s = _app_settings(request)
    if body.vlm_base_url is not None:
        s.vlm_base_url = body.vlm_base_url.strip()
    if body.vlm_api_key is not None:
        s.vlm_api_key = body.vlm_api_key.strip()
    if body.vlm_model is not None:
        s.vlm_model = body.vlm_model.strip()
    if body.code_llm_base_url is not None:
        s.code_llm_base_url = body.code_llm_base_url.strip()
    if body.code_llm_api_key is not None:
        s.code_llm_api_key = body.code_llm_api_key.strip()
    if body.code_llm_model is not None:
        s.code_llm_model = body.code_llm_model.strip()
    tm.llm_client.settings = s
    return SystemStatusResponse(
        status="ok",
        vlm_configured=s.is_vlm_configured,
        cadquery_ready=_check_cadquery_ready(),
        active_tasks=tm.active_task_count,
        max_compile_retries=s.max_compile_retries,
        max_visual_rounds=s.max_visual_rounds,
    )


api_router.include_router(tasks.router)
api_router.include_router(edit.router)
api_router.include_router(export.router)
