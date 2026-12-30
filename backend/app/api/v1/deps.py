"""Dependency helpers for API routes."""

from __future__ import annotations

from fastapi import Request

from app.services.storage import StorageService
from app.services.task_manager import TaskManager


def get_storage(request: Request) -> StorageService:
    return request.app.state.storage


def get_task_manager(request: Request) -> TaskManager:
    return request.app.state.task_manager
