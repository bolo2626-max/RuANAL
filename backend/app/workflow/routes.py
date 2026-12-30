"""Authenticated API boundary for the editorial pilot."""

from __future__ import annotations

from typing import Any, Callable

from fastapi import APIRouter, Depends, HTTPException, Request

from ..auth import Actor, get_actor, require_editor
from .schemas import CandidateDecision, DraftUpdate, ImportAction, LeaseAction, PublishAction, RevokeAction, VersionAction
from .store import WorkflowError, WorkflowStore


router = APIRouter(prefix="/api", tags=["editorial-workflow"])


def _store(request: Request) -> WorkflowStore:
    return request.app.state.workflow


def _call(operation: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
    try:
        return operation(*args, **kwargs)
    except WorkflowError as error:
        raise HTTPException(status_code=error.status_code, detail=error.detail, headers={"Cache-Control": "no-store"}) from error


@router.get("/editor/workspace")
def workspace(request: Request, _actor: Actor = Depends(require_editor)) -> dict[str, Any]:
    return _call(_store(request).workspace)


@router.post("/editor/demo/import")
def import_demo(body: ImportAction, request: Request, actor: Actor = Depends(require_editor)) -> dict[str, Any]:
    return _call(_store(request).import_demo, body.stage, actor)


@router.get("/editor/events/{event_id}")
def event_detail(event_id: str, request: Request, _actor: Actor = Depends(require_editor)) -> dict[str, Any]:
    return _call(_store(request).get_event, event_id)


@router.get("/editor/raw/{message_id}")
def raw_detail(message_id: str, request: Request, _actor: Actor = Depends(require_editor)) -> dict[str, Any]:
    return _call(_store(request).get_raw, message_id)


@router.post("/editor/candidates/{candidate_id}/decision")
def candidate_decision(candidate_id: str, body: CandidateDecision, request: Request, actor: Actor = Depends(require_editor)) -> dict[str, Any]:
    return _call(_store(request).decide_candidate, candidate_id, **body.model_dump(), actor=actor)


@router.put("/editor/events/{event_id}/draft")
def save_draft(event_id: str, body: DraftUpdate, request: Request, actor: Actor = Depends(require_editor)) -> dict[str, Any]:
    return _call(_store(request).save_draft, event_id, expected_version=body.expected_version,
                 document=body.model_dump(exclude={"expected_version"}), actor=actor)


@router.post("/editor/events/{event_id}/approve")
def approve(event_id: str, body: VersionAction, request: Request, actor: Actor = Depends(require_editor)) -> dict[str, Any]:
    return _call(_store(request).approve, event_id, expected_version=body.expected_version, actor=actor)


@router.post("/editor/events/{event_id}/publish")
def publish(event_id: str, body: PublishAction, request: Request, actor: Actor = Depends(require_editor)) -> dict[str, Any]:
    return _call(_store(request).publish, event_id, **body.model_dump(), actor=actor)


@router.post("/editor/events/{event_id}/revoke")
def revoke(event_id: str, body: RevokeAction, request: Request, actor: Actor = Depends(require_editor)) -> dict[str, Any]:
    return _call(_store(request).revoke, event_id, **body.model_dump(), actor=actor)


@router.get("/journalist/cards")
def cards(request: Request, _actor: Actor = Depends(get_actor)) -> dict[str, Any]:
    return _call(_store(request).cards)


@router.get("/journalist/cards/{event_id}")
def card_detail(event_id: str, request: Request, _actor: Actor = Depends(get_actor)) -> dict[str, Any]:
    return _call(_store(request).get_card, event_id)


@router.post("/journalist/cards/{event_id}/lease")
def renew_lease(event_id: str, body: LeaseAction, request: Request, _actor: Actor = Depends(get_actor)) -> dict[str, Any]:
    return _call(_store(request).renew_lease, event_id, body.revision)
