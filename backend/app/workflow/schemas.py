"""Bounded API inputs; unrecognized fields never enter editorial snapshots."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


Relation = Literal["unreviewed", "agrees", "contradicts", "updates", "complements", "not_comparable", "missing"]
Verification = Literal["unverified", "verified", "refuted", "insufficient"]
DeliveryClass = Literal["PERSONAL_SUMMARY", "MANAGED_REMOTE", "EDITOR_ONLY"]


class StrictInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class SourceSide(StrictInput):
    claim_id: str = Field(min_length=1, max_length=128)
    text: str = Field(min_length=1, max_length=8000)
    source_name: str | None = Field(default=None, max_length=300)
    published_at: str | None = Field(default=None, max_length=40)
    chain_id: str | None = Field(default=None, max_length=128)


class ComparisonItem(StrictInput):
    id: str = Field(min_length=1, max_length=128)
    question: str = Field(min_length=1, max_length=500)
    relation: Relation = "unreviewed"
    verification: Verification = "unverified"
    evidence_note: str = Field(default="", max_length=8000)
    ru: list[SourceSide] = Field(default_factory=list, max_length=100)
    ua: list[SourceSide] = Field(default_factory=list, max_length=100)


class DraftDocument(StrictInput):
    title: str = Field(min_length=1, max_length=300)
    summary: str = Field(default="", max_length=12000)
    delivery_class: DeliveryClass = "PERSONAL_SUMMARY"
    items: list[ComparisonItem] = Field(default_factory=list, max_length=100)


class DraftUpdate(DraftDocument):
    expected_version: int = Field(ge=1)


class VersionAction(StrictInput):
    expected_version: int = Field(ge=1)


class CandidateDecision(VersionAction):
    status: Literal["confirmed", "rejected", "uncertain"]
    reason: str = Field(default="", max_length=4000)


class PublishAction(VersionAction):
    idempotency_key: str = Field(min_length=1, max_length=128)


class RevokeAction(VersionAction):
    reason: str = Field(min_length=1, max_length=4000)


class ImportAction(StrictInput):
    stage: Literal["initial", "late"] = "initial"


class LeaseAction(StrictInput):
    revision: int = Field(ge=1)


class IncomingClaim(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    id: str = Field(min_length=1, max_length=128)
    question: str = Field(min_length=1, max_length=500)
    text: str = Field(min_length=1, max_length=8000)
    chain_id: str | None = Field(default=None, max_length=128)
    chain_basis: str = Field(default="", max_length=8000)
    predicate: str | None = Field(default=None, max_length=200)
    value: str | int | float | bool | None = None
    total: int | None = None


class IncomingMessage(BaseModel):
    # Preserve the original source text, including leading/trailing whitespace.
    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1, max_length=128)
    source_id: str = Field(min_length=1, max_length=200)
    stream: Literal["ru", "ua"]
    language: str | None = Field(default=None, max_length=20)
    source_name: str = Field(min_length=1, max_length=300)
    published_at: str
    received_at: str | None = None
    event_at: str | None = None
    location: str = Field(default="", max_length=500)
    event_type: str = Field(default="unknown", max_length=100)
    raw_text: str = Field(min_length=1, max_length=200000)
    raw_url: str | None = Field(default=None, max_length=4000)
    raw_media: list[dict[str, Any]] = Field(default_factory=list, max_length=50)
    source_metadata: dict[str, Any] = Field(default_factory=dict)
    provenance: list[dict[str, Any]] = Field(default_factory=list, max_length=100)
    claims: list[IncomingClaim] = Field(default_factory=list, max_length=100)
    late: bool = False
    synthetic: bool = False


class IncomingEvent(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    id: str = Field(min_length=1, max_length=96)
    title: str = Field(min_length=1, max_length=300)
    location: str = Field(min_length=1, max_length=500)
    event_at: str | None = None
    event_type: str = Field(default="unknown", max_length=100)
    summary: str = Field(default="", max_length=12000)

