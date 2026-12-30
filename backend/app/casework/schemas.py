"""Bounded editorial inputs for investigations; no raw source writes here."""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from ..workflow.schemas import DeliveryClass, StrictInput, VersionAction


Verdict = Literal["unverified", "supported", "refuted", "unsupported", "insufficient"]
LinkKind = Literal["about_event", "reused_media", "narrative"]
EvidenceRelation = Literal["supports", "contradicts", "context", "inconclusive"]


class EvidenceCheck(StrictInput):
    status: Literal["unreviewed", "confirmed", "inconclusive"] = "unreviewed"
    note: str = Field(default="", max_length=4000)


class EvidenceChecks(StrictInput):
    origin: EvidenceCheck = Field(default_factory=EvidenceCheck)
    location: EvidenceCheck = Field(default_factory=EvidenceCheck)
    time: EvidenceCheck = Field(default_factory=EvidenceCheck)
    integrity: EvidenceCheck = Field(default_factory=EvidenceCheck)


class Evidence(StrictInput):
    id: str = Field(min_length=1, max_length=128)
    message_id: str = Field(min_length=1, max_length=128)
    kind: Literal["source_text", "video_description", "document", "image_description", "other"] = "source_text"
    locator: str = Field(default="", max_length=1000)
    summary: str = Field(default="", max_length=8000)
    limitations: str = Field(default="", max_length=8000)
    checks: EvidenceChecks = Field(default_factory=EvidenceChecks)


class EvidenceLink(StrictInput):
    evidence_id: str = Field(min_length=1, max_length=128)
    relation: EvidenceRelation = "inconclusive"
    explanation: str = Field(default="", max_length=8000)


class InvestigatedClaim(StrictInput):
    id: str = Field(min_length=1, max_length=128)
    text: str = Field(min_length=1, max_length=8000)
    source_claim_ids: list[str] = Field(default_factory=list, max_length=100)
    verdict: Verdict = "unverified"
    explanation: str = Field(default="", max_length=8000)
    limitations: str = Field(default="", max_length=8000)
    next_step: str = Field(default="", max_length=8000)
    evidence_links: list[EvidenceLink] = Field(default_factory=list, max_length=100)


class CaseDraft(StrictInput):
    title: str = Field(min_length=1, max_length=300)
    summary: str = Field(default="", max_length=12000)
    location: str = Field(default="", max_length=500)
    event_at: str | None = Field(default=None, max_length=40)
    context_limitations: str = Field(default="", max_length=8000)
    unknowns: str = Field(default="", max_length=8000)
    delivery_class: DeliveryClass = "PERSONAL_SUMMARY"
    claims: list[InvestigatedClaim] = Field(default_factory=list, max_length=200)
    evidence: list[Evidence] = Field(default_factory=list, max_length=200)


class DraftUpdate(CaseDraft):
    expected_version: int = Field(ge=1)


class StartAction(StrictInput):
    message_id: str = Field(min_length=1, max_length=128)
    idempotency_key: str = Field(min_length=1, max_length=128)
    create_separate: bool = False


class LinkDecision(VersionAction):
    status: Literal["pending", "confirmed", "rejected", "uncertain"]
    kind: LinkKind
    reason: str = Field(default="", max_length=4000)


class AddLink(VersionAction):
    message_id: str = Field(min_length=1, max_length=128)
    kind: LinkKind = "about_event"
    reason: str = Field(min_length=1, max_length=4000)
