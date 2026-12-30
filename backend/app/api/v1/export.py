"""Multi-format engineering CAD asset export endpoints (STEP / STL / GLB / PY / 4-view PNG)."""

from __future__ import annotations

import re
from typing import Optional
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse

from app.api.v1.deps import get_storage
from app.services.storage import StorageService


router = APIRouter(prefix="/tasks", tags=["export"])

FORMAT_MAP: dict[str, tuple[str, str, str]] = {
    "step": ("model.step", "application/step", "step"),
    "stl": ("model.stl", "model/stl", "stl"),
    "glb": ("model.glb", "model/gltf-binary", "glb"),
    "py": ("model.py", "text/x-python; charset=utf-8", "py"),
    "preview": ("preview_4view.png", "image/png", "png"),
}


def _safe_ascii_slug(name: str, fallback: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9_-]+", "_", name).strip("_")
    return cleaned[:32] if cleaned else fallback


@router.get("/{task_id}/export/{fmt}")
def export_model_file(
    task_id: str,
    fmt: str,
    version: Optional[int] = Query(default=None, ge=1),
    storage: StorageService = Depends(get_storage),
) -> FileResponse:
    fmt_key = fmt.lower().strip()
    if fmt_key not in FORMAT_MAP:
        raise HTTPException(status_code=400, detail=f"不支持的导出格式: {fmt}，可选: step, stl, glb, py, preview")

    task = storage.get_task(task_id)
    if not task:
        raise HTTPException(status_code=404, detail=f"任务不存在: {task_id}")

    ver_num = version if version is not None else int(task["latest_version"] or 0)
    if ver_num < 1:
        raise HTTPException(status_code=404, detail="当前任务尚未生成可导出的三维版本")

    src_filename, media_type, ext = FORMAT_MAP[fmt_key]
    file_path = storage.workspace_dir / task_id / f"v{ver_num}" / src_filename
    if not file_path.exists():
        raise HTTPException(status_code=404, detail=f"版本 v{ver_num} 缺少文件 {src_filename}")

    ascii_base = _safe_ascii_slug(task["name"], task_id)
    download_ascii = f"snap2cad_{ascii_base}_v{ver_num}.{ext}"
    download_utf8 = quote(f"Snap2CAD_{task['name']}_v{ver_num}.{ext}")

    headers = {
        "Content-Disposition": f"attachment; filename=\"{download_ascii}\"; filename*=UTF-8''{download_utf8}",
        "Cache-Control": "no-cache",
    }
    return FileResponse(path=str(file_path), media_type=media_type, headers=headers)
