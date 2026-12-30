"""SQLite (WAL mode) persistence and task/version workspace archival."""

from __future__ import annotations

import json
import shutil
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator, Optional

from app.config import Settings, get_settings


RUNNING_STATUSES = ("queued", "preprocessing", "parsing", "synthesizing", "verifying")


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


class StorageService:
    """Thread-safe SQLite WAL repository + disk workspace manager."""

    def __init__(self, settings: Optional[Settings] = None) -> None:
        self.settings = settings or get_settings()
        self.settings.ensure_directories()
        self.db_path = self.settings.db_path
        self.workspace_dir = self.settings.workspace_dir
        self._init_db()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.db_path), timeout=15.0, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute("PRAGMA busy_timeout=10000;")
            conn.execute("PRAGMA foreign_keys=ON;")
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS tasks (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL DEFAULT '未命名器物',
                    object_summary TEXT NOT NULL DEFAULT '',
                    description TEXT NOT NULL DEFAULT '',
                    dimensions_json TEXT NOT NULL DEFAULT '{}',
                    mode TEXT NOT NULL DEFAULT 'full',
                    status TEXT NOT NULL DEFAULT 'queued',
                    current_step_msg TEXT NOT NULL DEFAULT '任务已排队',
                    latest_version INTEGER NOT NULL DEFAULT 0,
                    object_plan_json TEXT,
                    live_progress_json TEXT,
                    error_msg TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS versions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    task_id TEXT NOT NULL,
                    version INTEGER NOT NULL,
                    edit_type TEXT NOT NULL DEFAULT 'initial',
                    instruction TEXT NOT NULL DEFAULT '',
                    change_summary TEXT NOT NULL DEFAULT '',
                    params_json TEXT NOT NULL DEFAULT '{}',
                    validation_json TEXT NOT NULL DEFAULT '{}',
                    vqga_report_json TEXT,
                    iterations_json TEXT NOT NULL DEFAULT '[]',
                    created_at TEXT NOT NULL,
                    UNIQUE(task_id, version),
                    FOREIGN KEY(task_id) REFERENCES tasks(id) ON DELETE CASCADE
                );

                CREATE INDEX IF NOT EXISTS idx_tasks_created_at ON tasks(created_at DESC);
                CREATE INDEX IF NOT EXISTS idx_versions_task_ver ON versions(task_id, version DESC);
                """
            )

    def recover_stale_running_tasks(self) -> int:
        """Mark any leftover running/queued tasks from an abrupt restart as failed."""
        now = utc_now_iso()
        placeholders = ",".join("?" for _ in RUNNING_STATUSES)
        with self._connect() as conn:
            cur = conn.execute(
                f"""
                UPDATE tasks
                SET status = 'failed',
                    current_step_msg = '服务重启中断',
                    error_msg = '后端服务重启导致上次重建任务意外中断，请重新提交。',
                    updated_at = ?
                WHERE status IN ({placeholders})
                """,
                (now, *RUNNING_STATUSES),
            )
            return cur.rowcount

    # --- Workspace filesystem helpers ---

    def task_dir(self, task_id: str) -> Path:
        d = self.workspace_dir / task_id
        d.mkdir(parents=True, exist_ok=True)
        return d

    def version_dir(self, task_id: str, version: int) -> Path:
        d = self.task_dir(task_id) / f"v{version}"
        d.mkdir(parents=True, exist_ok=True)
        return d

    def attempts_dir(self, task_id: str, version: int = 1) -> Path:
        d = self.version_dir(task_id, version) / "attempts"
        d.mkdir(parents=True, exist_ok=True)
        return d

    def to_file_url(self, file_path: Optional[Path]) -> Optional[str]:
        if file_path is None or not file_path.exists():
            return None
        try:
            rel = file_path.resolve().relative_to(self.settings.data_path.resolve())
            return f"/files/{rel.as_posix()}"
        except ValueError:
            return None

    def get_input_image_paths(self, task_id: str) -> list[Path]:
        tdir = self.workspace_dir / task_id
        if not tdir.exists():
            return []
        paths: list[Path] = []
        for idx in range(5):
            for ext in ("jpg", "jpeg", "png", "webp"):
                cand = tdir / f"input_{idx}.{ext}"
                if cand.exists():
                    paths.append(cand)
                    break
        return paths

    # --- Task CRUD ---

    def create_task(
        self,
        *,
        task_id: str,
        name: str = "识别中...",
        description: str = "",
        dimensions: dict[str, float] | None = None,
        mode: str = "full",
        status: str = "queued",
        current_step_msg: str = "任务已排队，准备处理图像",
        live_progress: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        now = utc_now_iso()
        self.task_dir(task_id)
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO tasks (
                    id, name, object_summary, description, dimensions_json,
                    mode, status, current_step_msg, latest_version,
                    object_plan_json, live_progress_json, error_msg, created_at, updated_at
                ) VALUES (?, ?, '', ?, ?, ?, ?, ?, 0, NULL, ?, '', ?, ?)
                """,
                (
                    task_id,
                    name,
                    description,
                    json.dumps(dimensions or {}, ensure_ascii=False),
                    mode,
                    status,
                    current_step_msg,
                    json.dumps(live_progress or {}, ensure_ascii=False),
                    now,
                    now,
                ),
            )
        return self.get_task(task_id)  # type: ignore[return-value]

    def update_task(self, task_id: str, **fields: Any) -> None:
        if not fields:
            return
        allowed = {
            "name",
            "object_summary",
            "description",
            "dimensions_json",
            "mode",
            "status",
            "current_step_msg",
            "latest_version",
            "object_plan_json",
            "live_progress_json",
            "error_msg",
        }
        assignments: list[str] = []
        values: list[Any] = []
        for k, v in fields.items():
            if k not in allowed:
                continue
            if k.endswith("_json") and v is not None and not isinstance(v, str):
                v = json.dumps(v, ensure_ascii=False)
            assignments.append(f"{k} = ?")
            values.append(v)
        if not assignments:
            return
        assignments.append("updated_at = ?")
        values.append(utc_now_iso())
        values.append(task_id)

        with self._connect() as conn:
            conn.execute(
                f"UPDATE tasks SET {', '.join(assignments)} WHERE id = ?",
                values,
            )

    def get_task(self, task_id: str) -> Optional[dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
            return dict(row) if row else None

    def list_tasks(
        self,
        *,
        limit: int = 20,
        offset: int = 0,
        search: str = "",
        status_filter: str = "",
    ) -> tuple[list[dict[str, Any]], int]:
        clauses: list[str] = []
        params: list[Any] = []
        if search.strip():
            like = f"%{search.strip()}%"
            clauses.append("(name LIKE ? OR object_summary LIKE ? OR description LIKE ?)")
            params.extend([like, like, like])
        if status_filter.strip() and status_filter != "all":
            if status_filter == "running":
                ph = ",".join("?" for _ in RUNNING_STATUSES)
                clauses.append(f"status IN ({ph})")
                params.extend(RUNNING_STATUSES)
            else:
                clauses.append("status = ?")
                params.append(status_filter)

        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with self._connect() as conn:
            total = conn.execute(f"SELECT COUNT(*) FROM tasks {where}", params).fetchone()[0]
            rows = conn.execute(
                f"SELECT * FROM tasks {where} ORDER BY created_at DESC LIMIT ? OFFSET ?",
                (*params, limit, offset),
            ).fetchall()
            return [dict(r) for r in rows], int(total)

    def delete_task(self, task_id: str) -> bool:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM tasks WHERE id = ?", (task_id,))
            deleted = cur.rowcount > 0
        tdir = self.workspace_dir / task_id
        if tdir.exists():
            shutil.rmtree(tdir, ignore_errors=True)
        return deleted

    # --- Version CRUD ---

    def add_version(
        self,
        *,
        task_id: str,
        version: int,
        edit_type: str,
        instruction: str = "",
        change_summary: str = "",
        params: dict[str, Any] | None = None,
        validation: dict[str, Any] | None = None,
        vqga_report: dict[str, Any] | None = None,
        iterations: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        now = utc_now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO versions (
                    task_id, version, edit_type, instruction, change_summary,
                    params_json, validation_json, vqga_report_json, iterations_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    task_id,
                    version,
                    edit_type,
                    instruction,
                    change_summary,
                    json.dumps(params or {}, ensure_ascii=False),
                    json.dumps(validation or {}, ensure_ascii=False),
                    json.dumps(vqga_report, ensure_ascii=False) if vqga_report is not None else None,
                    json.dumps(iterations or [], ensure_ascii=False),
                    now,
                ),
            )
            conn.execute(
                "UPDATE tasks SET latest_version = MAX(latest_version, ?), updated_at = ? WHERE id = ?",
                (version, now, task_id),
            )
        return self.get_version(task_id, version)  # type: ignore[return-value]

    def get_version(self, task_id: str, version: int) -> Optional[dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM versions WHERE task_id = ? AND version = ?",
                (task_id, version),
            ).fetchone()
            return dict(row) if row else None

    def list_versions(self, task_id: str) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM versions WHERE task_id = ? ORDER BY version ASC",
                (task_id,),
            ).fetchall()
            return [dict(r) for r in rows]
