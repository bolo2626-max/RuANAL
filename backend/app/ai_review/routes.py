"""Private editorial jobs; no AI plan or source quote is a journalist endpoint."""

from __future__ import annotations

from typing import Any, Callable

from fastapi import APIRouter, Depends, HTTPException, Request

from ..auth import Actor, require_editor
from ..workflow.store import WorkflowError
from .schemas import AnalysisAction, ApplyAnalysisAction, CollectorImportAction
from .store import AiReviewStore


router = APIRouter(prefix="/api", tags=["ai-editorial-preparation"])


def _store(request: Request) -> AiReviewStore:
    return request.app.state.ai_review


def _call(operation: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
    try:
        return operation(*args, **kwargs)
    except WorkflowError as error:
        raise HTTPException(status_code=error.status_code, detail=error.detail,
                            headers={"Cache-Control": "no-store"}) from error


@router.get("/editor/ai/status")
def status(request: Request, _actor: Actor = Depends(require_editor)) -> dict[str, Any]:
    return _call(_store(request).status)


@router.post("/editor/cases/{case_id}/analysis")
def start(case_id: str, body: AnalysisAction, request: Request, actor: Actor = Depends(require_editor)) -> dict[str, Any]:
    return _call(_store(request).enqueue, case_id, **body.model_dump(), actor=actor)


@router.get("/editor/cases/{case_id}/analysis")
def latest(case_id: str, request: Request, actor: Actor = Depends(require_editor)) -> dict[str, Any]:
    return _call(_store(request).latest, case_id, actor)


@router.get("/editor/analysis-jobs/{job_id}")
def detail(job_id: str, request: Request, actor: Actor = Depends(require_editor)) -> dict[str, Any]:
    return _call(_store(request).get_job, job_id, actor)


@router.post("/editor/analysis-jobs/{job_id}/apply")
def apply(job_id: str, body: ApplyAnalysisAction, request: Request, actor: Actor = Depends(require_editor)) -> dict[str, Any]:
    return _call(_store(request).apply, job_id, **body.model_dump(), actor=actor)


@router.get("/editor/casework/collector/status")
def collector_status(request: Request, _actor: Actor = Depends(require_editor)) -> dict[str, Any]:
    return _call(request.app.state.collector.status)


@router.post("/editor/casework/collector/import")
def collector_import(body: CollectorImportAction, request: Request, actor: Actor = Depends(require_editor)) -> dict[str, Any]:
    return _call(request.app.state.collector.import_recent, **body.model_dump(), actor=actor)
