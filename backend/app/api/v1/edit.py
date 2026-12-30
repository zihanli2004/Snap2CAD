"""Interactive parameter form direct-edit and natural-language targeted CAD edit endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from app.agents.llm_client import LLMConfigurationError
from app.api.v1.deps import get_task_manager
from app.schemas.edit import EditResponse, NLEditRequest, ParamEditRequest
from app.services.task_manager import TaskManager


router = APIRouter(prefix="/tasks", tags=["edit"])


@router.post("/{task_id}/edit/params", response_model=EditResponse)
def edit_task_params(
    task_id: str,
    body: ParamEditRequest,
    tm: TaskManager = Depends(get_task_manager),
) -> EditResponse:
    try:
        result = tm.apply_param_edit(task_id, body.base_version, body.params)
        return EditResponse(**result)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/{task_id}/edit/nl", response_model=EditResponse)
def edit_task_nl(
    task_id: str,
    body: NLEditRequest,
    tm: TaskManager = Depends(get_task_manager),
) -> EditResponse:
    try:
        result = tm.apply_nl_edit(task_id, body.base_version, body.instruction)
        return EditResponse(**result)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except LLMConfigurationError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
