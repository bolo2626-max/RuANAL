"""Authenticated casework endpoints; session/CSRF/no-store middleware is shared."""

from __future__ import annotations

from typing import Any, Callable

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from ..auth import Actor, get_actor, require_editor
from ..workflow.schemas import ImportAction, LeaseAction, PublishAction, RevokeAction, VersionAction
from ..workflow.store import WorkflowError
from .schemas import AddLink, DraftUpdate, LinkDecision, StartAction
from .store import CaseworkStore


router = APIRouter(prefix="/api", tags=["casework"])


def _store(request: Request) -> CaseworkStore:
    return request.app.state.casework


def _call(operation: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
    try:
        return operation(*args, **kwargs)
    except WorkflowError as error:
        raise HTTPException(status_code=error.status_code, detail=error.detail,
                            headers={"Cache-Control": "no-store"}) from error


@router.get("/editor/casework/feed")
def feed(request: Request, stream: str | None = Query(default=None, max_length=8),
         q: str = Query(default="", max_length=300), _actor: Actor = Depends(require_editor)) -> dict[str, Any]:
    return _call(_store(request).feed, stream, q)


@router.post("/editor/casework/demo/import")
def import_demo(body: ImportAction, request: Request, actor: Actor = Depends(require_editor)) -> dict[str, Any]:
    return _call(_store(request).import_demo, body.stage, actor)


@router.get("/editor/cases")
def list_cases(request: Request, _actor: Actor = Depends(require_editor)) -> dict[str, Any]:
    return _call(_store(request).list_cases)


@router.post("/editor/cases/from-message")
def from_message(body: StartAction, request: Request, actor: Actor = Depends(require_editor)) -> dict[str, Any]:
    return _call(_store(request).from_message, **body.model_dump(), actor=actor)


@router.get("/editor/cases/{case_id}")
def detail(case_id: str, request: Request, _actor: Actor = Depends(require_editor)) -> dict[str, Any]:
    return _call(_store(request).get_case, case_id)


@router.post("/editor/cases/{case_id}/search")
def search(case_id: str, body: VersionAction, request: Request, actor: Actor = Depends(require_editor)) -> dict[str, Any]:
    return _call(_store(request).search, case_id, **body.model_dump(), actor=actor)


@router.post("/editor/cases/{case_id}/links/{link_id}")
def decide_link(case_id: str, link_id: str, body: LinkDecision, request: Request,
                actor: Actor = Depends(require_editor)) -> dict[str, Any]:
    return _call(_store(request).decide_link, case_id, link_id, **body.model_dump(), actor=actor)


@router.post("/editor/cases/{case_id}/links")
def add_link(case_id: str, body: AddLink, request: Request, actor: Actor = Depends(require_editor)) -> dict[str, Any]:
    return _call(_store(request).add_link, case_id, **body.model_dump(), actor=actor)


@router.put("/editor/cases/{case_id}/draft")
def save_draft(case_id: str, body: DraftUpdate, request: Request, actor: Actor = Depends(require_editor)) -> dict[str, Any]:
    return _call(_store(request).save_draft, case_id, expected_version=body.expected_version,
                 document=body.model_dump(exclude={"expected_version"}), actor=actor)


@router.post("/editor/cases/{case_id}/approve")
def approve(case_id: str, body: VersionAction, request: Request, actor: Actor = Depends(require_editor)) -> dict[str, Any]:
    return _call(_store(request).approve, case_id, **body.model_dump(), actor=actor)


@router.post("/editor/cases/{case_id}/publish")
def publish(case_id: str, body: PublishAction, request: Request, actor: Actor = Depends(require_editor)) -> dict[str, Any]:
    return _call(_store(request).publish, case_id, **body.model_dump(), actor=actor)


@router.post("/editor/cases/{case_id}/revoke")
def revoke(case_id: str, body: RevokeAction, request: Request, actor: Actor = Depends(require_editor)) -> dict[str, Any]:
    return _call(_store(request).revoke, case_id, **body.model_dump(), actor=actor)


@router.get("/journalist/cases")
def public_cases(request: Request, _actor: Actor = Depends(get_actor)) -> dict[str, Any]:
    return _call(_store(request).public_cases)


@router.get("/journalist/cases/{case_id}")
def public_case(case_id: str, request: Request, _actor: Actor = Depends(get_actor)) -> dict[str, Any]:
    return _call(_store(request).public_case, case_id)


@router.post("/journalist/cases/{case_id}/lease")
def lease(case_id: str, body: LeaseAction, request: Request, _actor: Actor = Depends(get_actor)) -> dict[str, Any]:
    return _call(_store(request).renew_lease, case_id, body.revision)
