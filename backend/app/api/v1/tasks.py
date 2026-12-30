"""Task creation, polling, history listing, cancellation, deletion, and sample seeding endpoints."""

from __future__ import annotations

import json
from typing import Any, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile

from app.api.v1.deps import get_storage, get_task_manager
from app.cad.exporter import extract_params_metadata
from app.schemas.task import (
    CreateTaskResponse,
    LiveProgress,
    TaskDetailResponse,
    TaskListItem,
    TaskListResponse,
    VersionDetail,
    VersionSummary,
)
from app.services.storage import StorageService
from app.services.task_manager import SAMPLE_PRESETS, TaskManager


router = APIRouter(prefix="/tasks", tags=["tasks"])


def _safe_json_loads(raw: Optional[str], default: Any) -> Any:
    if not raw:
        return default
    try:
        return json.loads(raw)
    except Exception:
        return default


@router.post("", response_model=CreateTaskResponse)
async def create_task(
    images: list[UploadFile] = File(..., description="1~3 张实物实拍图，第 1 张为主图"),
    description: str = Form(default=""),
    dimensions_json: str = Form(default="{}"),
    mode: str = Form(default="full"),
    enable_foreground_cleanup: Optional[bool] = Form(default=None),
    tm: TaskManager = Depends(get_task_manager),
) -> CreateTaskResponse:
    if not images:
        raise HTTPException(status_code=400, detail="请至少上传 1 张实物照片")
    if len(images) > 3:
        raise HTTPException(status_code=400, detail="最多支持上传 3 张视角照片")

    raw_dimensions: dict[str, Any] = {}
    if dimensions_json and dimensions_json.strip():
        try:
            parsed = json.loads(dimensions_json)
            if isinstance(parsed, dict):
                raw_dimensions = parsed
        except json.JSONDecodeError as exc:
            raise HTTPException(status_code=400, detail=f"dimensions_json 格式非法: {exc}") from exc

    clean_dims: dict[str, float] = {}
    for k, v in raw_dimensions.items():
        if v is None or v == "":
            continue
        try:
            fv = float(v)
            if fv <= 0 or fv > 5000:
                raise ValueError(f"尺寸 {k}={fv} 超出合理范围 (0~5000 mm)")
            clean_dims[str(k)] = fv
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    raw_bytes_list: list[bytes] = []
    for upload in images:
        data = await upload.read()
        if len(data) > 20 * 1024 * 1024:
            raise HTTPException(status_code=413, detail=f"图片 {upload.filename} 超过 20MB 限制")
        raw_bytes_list.append(data)

    try:
        row = tm.submit_reconstruction_task(
            image_files=raw_bytes_list,
            description=description,
            dimensions=clean_dims,
            mode=mode,
            enable_foreground_cleanup=enable_foreground_cleanup,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return CreateTaskResponse(task_id=row["id"], status=row["status"])


@router.get("/samples")
def list_sample_presets() -> dict[str, Any]:
    return {
        "samples": [
            {
                "key": key,
                "name": val["name"],
                "summary": val["summary"],
                "dimensions": val["hard_dimensions_mm"],
            }
            for key, val in SAMPLE_PRESETS.items()
        ]
    }


@router.post("/sample/{sample_key}", response_model=CreateTaskResponse)
def create_sample_task(
    sample_key: str,
    tm: TaskManager = Depends(get_task_manager),
) -> CreateTaskResponse:
    try:
        row = tm.create_sample_asset(sample_key)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"编译示例模型失败: {exc}") from exc
    return CreateTaskResponse(task_id=row["id"], status=row["status"])


@router.get("", response_model=TaskListResponse)
def list_tasks(
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    search: str = Query(default=""),
    status: str = Query(default="all"),
    storage: StorageService = Depends(get_storage),
) -> TaskListResponse:
    rows, total = storage.list_tasks(limit=limit, offset=offset, search=search, status_filter=status)
    items: list[TaskListItem] = []

    for row in rows:
        task_id = row["id"]
        latest_ver = int(row["latest_version"] or 0)
        bbox_mm: list[float] = []
        is_valid: Optional[bool] = None
        thumb_url: Optional[str] = None
        four_view_url: Optional[str] = None

        if latest_ver >= 1:
            ver_row = storage.get_version(task_id, latest_ver)
            if ver_row:
                val = _safe_json_loads(ver_row.get("validation_json"), {})
                bbox_mm = val.get("bbox_mm") or []
                if "is_valid_brep" in val:
                    is_valid = bool(val["is_valid_brep"])
            vdir = storage.workspace_dir / task_id / f"v{latest_ver}"
            thumb_url = storage.to_file_url(vdir / "thumbnail.png")
            four_view_url = storage.to_file_url(vdir / "preview_4view.png")

        inputs = storage.get_input_image_paths(task_id)
        input_url = storage.to_file_url(inputs[0]) if inputs else None

        items.append(
            TaskListItem(
                id=task_id,
                name=row["name"],
                object_summary=row["object_summary"] or "",
                status=row["status"],
                mode=row["mode"],
                latest_version=latest_ver,
                current_step_msg=row["current_step_msg"] or "",
                bbox_mm=bbox_mm,
                thumbnail_url=thumb_url,
                preview_4view_url=four_view_url,
                input_url=input_url,
                is_valid_brep=is_valid,
                created_at=row["created_at"],
                updated_at=row["updated_at"],
            )
        )

    return TaskListResponse(items=items, total=total)


@router.get("/{task_id}", response_model=TaskDetailResponse)
def get_task_detail(
    task_id: str,
    version: Optional[int] = Query(default=None, ge=1),
    storage: StorageService = Depends(get_storage),
) -> TaskDetailResponse:
    row = storage.get_task(task_id)
    if not row:
        raise HTTPException(status_code=404, detail=f"任务不存在: {task_id}")

    ver_rows = storage.list_versions(task_id)
    version_summaries: list[VersionSummary] = []
    for vr in ver_rows:
        val = _safe_json_loads(vr.get("validation_json"), {})
        version_summaries.append(
            VersionSummary(
                version=int(vr["version"]),
                edit_type=vr["edit_type"],
                instruction=vr["instruction"] or "",
                change_summary=vr["change_summary"] or "",
                bbox_mm=val.get("bbox_mm") or [],
                is_valid_brep=bool(val.get("is_valid_brep", True)),
                mean_rel_error_pct=val.get("mean_rel_error_pct"),
                created_at=vr["created_at"],
            )
        )

    target_ver_num = version if version is not None else int(row["latest_version"] or 0)
    active_version: Optional[VersionDetail] = None
    if target_ver_num >= 1:
        vr = storage.get_version(task_id, target_ver_num)
        if not vr and version is not None:
            raise HTTPException(status_code=404, detail=f"版本 v{version} 不存在")
        if vr:
            vdir = storage.workspace_dir / task_id / f"v{target_ver_num}"
            code_path = vdir / "model.py"
            code = code_path.read_text(encoding="utf-8") if code_path.exists() else ""
            params = _safe_json_loads(vr.get("params_json"), {})
            params_meta: list[dict[str, Any]] = []
            if code:
                try:
                    params_meta = extract_params_metadata(code)
                except Exception:
                    params_meta = []

            active_version = VersionDetail(
                version=int(vr["version"]),
                edit_type=vr["edit_type"],
                instruction=vr["instruction"] or "",
                change_summary=vr["change_summary"] or "",
                params=params,
                params_meta=params_meta,
                code=code,
                validation=_safe_json_loads(vr.get("validation_json"), {}),
                vqga_report=_safe_json_loads(vr.get("vqga_report_json"), None),
                iterations=_safe_json_loads(vr.get("iterations_json"), []),
                glb_url=storage.to_file_url(vdir / "model.glb"),
                preview_4view_url=storage.to_file_url(vdir / "preview_4view.png"),
                thumbnail_url=storage.to_file_url(vdir / "thumbnail.png"),
                created_at=vr["created_at"],
            )

    input_urls = [u for p in storage.get_input_image_paths(task_id) if (u := storage.to_file_url(p))]
    lp_raw = _safe_json_loads(row.get("live_progress_json"), {})
    try:
        live_progress = LiveProgress(**lp_raw) if lp_raw else LiveProgress(stage=row["status"], message=row["current_step_msg"] or "")
    except Exception:
        live_progress = LiveProgress(stage=row["status"], message=row["current_step_msg"] or "")

    return TaskDetailResponse(
        id=row["id"],
        name=row["name"],
        object_summary=row["object_summary"] or "",
        description=row["description"] or "",
        dimensions=_safe_json_loads(row.get("dimensions_json"), {}),
        mode=row["mode"],
        status=row["status"],
        current_step_msg=row["current_step_msg"] or "",
        latest_version=int(row["latest_version"] or 0),
        error_msg=row["error_msg"] or "",
        object_plan=_safe_json_loads(row.get("object_plan_json"), None),
        live_progress=live_progress,
        input_urls=input_urls,
        versions=version_summaries,
        active_version=active_version,
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


@router.post("/{task_id}/cancel")
def cancel_task(
    task_id: str,
    tm: TaskManager = Depends(get_task_manager),
) -> dict[str, str]:
    try:
        return tm.cancel_task(task_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.delete("/{task_id}")
def delete_task(
    task_id: str,
    storage: StorageService = Depends(get_storage),
    tm: TaskManager = Depends(get_task_manager),
) -> dict[str, bool]:
    try:
        tm.cancel_task(task_id)
    except KeyError:
        pass
    deleted = storage.delete_task(task_id)
    if not deleted:
        raise HTTPException(status_code=404, detail=f"任务不存在: {task_id}")
    return {"deleted": True}
