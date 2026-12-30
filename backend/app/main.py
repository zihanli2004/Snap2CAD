"""FastAPI entrypoint with CORS, /files static asset mounting, and startup recovery hook."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from typing import AsyncIterator, Optional

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app.agents.llm_client import MultimodalLLMClient
from app.api.v1.router import api_router
from app.config import Settings, get_settings
from app.services.storage import StorageService
from app.services.task_manager import TaskManager


logger = logging.getLogger("snap2cad")


def create_app(
    *,
    settings: Optional[Settings] = None,
    llm_client: Optional[MultimodalLLMClient] = None,
) -> FastAPI:
    cfg = settings or get_settings()
    cfg.ensure_directories()

    storage = StorageService(cfg)
    task_manager = TaskManager(storage=storage, settings=cfg, llm_client=llm_client)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        recovered = storage.recover_stale_running_tasks()
        if recovered:
            logger.warning("Recovered %d stale running tasks from previous server exit.", recovered)
        yield
        task_manager.shutdown()

    app = FastAPI(
        title="Snap2CAD API",
        description="面向随身智拍场景的生成式参数化三维 CAD 重建系统后端服务",
        version="1.0.0",
        lifespan=lifespan,
    )

    app.state.settings = cfg
    app.state.storage = storage
    app.state.task_manager = task_manager

    app.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.include_router(api_router)

    # Serve generated STEP/STL/GLB/PNG/input photos cleanly at /files
    app.mount("/files/workspace", StaticFiles(directory=str(cfg.workspace_dir)), name="files")

    # Optionally serve built frontend SPA if frontend/dist exists (single-port production mode)
    dist_dir = cfg.project_root / "frontend" / "dist"
    if (dist_dir / "index.html").exists():
        from fastapi.responses import FileResponse

        assets_dir = dist_dir / "assets"
        if assets_dir.exists():
            app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="frontend-assets")

        @app.get("/", include_in_schema=False)
        def serve_spa_root() -> FileResponse:
            return FileResponse(str(dist_dir / "index.html"))

        @app.get("/{full_path:path}", include_in_schema=False)
        def serve_spa_fallback(full_path: str) -> FileResponse:
            # Never hijack API, docs, or static file endpoints
            if full_path.startswith(("api/", "files/", "docs", "redoc", "openapi.json")):
                from fastapi import HTTPException

                raise HTTPException(status_code=404, detail="Not Found")
            return FileResponse(str(dist_dir / "index.html"))
    else:
        @app.get("/")
        def root() -> dict[str, str]:
            return {
                "service": "Snap2CAD Backend",
                "docs": "/docs",
                "health": "/api/v1/health",
            }

    return app


app = create_app()
