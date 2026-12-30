"""The provider plan contains grounded quotations, not trusted editorial facts."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictInt, model_validator

from ..casework.schemas import EvidenceRelation, LinkKind, Verdict
from ..workflow.schemas import StrictInput, VersionAction


ReportingRole = Literal["assertion", "reprint", "translation", "citation", "correction", "unknown"]


class ExactQuote(BaseModel):
    # Quote whitespace must survive validation for exact raw_text[start:end].
    model_config = ConfigDict(extra="forbid")

    message_id: str = Field(min_length=1, max_length=128)
    start: StrictInt = Field(ge=0)
    end: StrictInt = Field(ge=1)
    text: str = Field(min_length=1, max_length=8000)

    @model_validator(mode="after")
    def ordered_span(self):
        if self.end <= self.start:
            raise ValueError("Кінець цитати має бути після її початку")
        return self


class SourceQuote(ExactQuote):
    reporting_role: ReportingRole = "unknown"


class EvidenceQuote(ExactQuote):
    relation: EvidenceRelation = "inconclusive"
    explanation: str = Field(default="", max_length=8000)
    summary: str = Field(default="", max_length=8000)


class CandidateProposal(StrictInput):
    message_id: str = Field(min_length=1, max_length=128)
    kind: LinkKind
    relevance: Literal["high", "medium", "low"]
    reason: str = Field(min_length=1, max_length=4000)
    signals: list[str] = Field(default_factory=list, max_length=12)
    quotes: list[ExactQuote] = Field(default_factory=list, max_length=10)


class ClaimProposal(StrictInput):
    # No provider/model ID. The store assigns a private proposal ID after all
    # source identities and spans have been checked against immutable input.
    text: str = Field(min_length=1, max_length=8000)
    sources: list[SourceQuote] = Field(min_length=1, max_length=30)
    suggested_verdict: Verdict = "unverified"
    explanation: str = Field(min_length=1, max_length=8000)
    limitations: str = Field(default="", max_length=8000)
    next_step: str = Field(default="", max_length=8000)
    evidence: list[EvidenceQuote] = Field(default_factory=list, max_length=30)


class AnalysisMetadata(StrictInput):
    mode: str = Field(default="unknown", min_length=1, max_length=64)
    model: str | None = Field(default=None, max_length=200)
    resolved_model: str | None = Field(default=None, max_length=200)
    configuration_digest: str | None = Field(default=None, max_length=128)
    prompt_version: str | None = Field(default=None, max_length=100)
    embedding_model: str | None = Field(default=None, max_length=200)
    corpus_count: int = Field(default=0, ge=0)
    searched_count: int = Field(default=0, ge=0)
    selected_count: int = Field(default=0, ge=0)
    truncated_message_ids: list[str] = Field(default_factory=list, max_length=10000)
    retrieval_method: str = Field(default="unspecified", max_length=200)


class AnalysisPlan(StrictInput):
    title: str = Field(min_length=1, max_length=300)
    summary: str = Field(min_length=1, max_length=12000)
    unknowns: str = Field(default="", max_length=8000)
    limitations: str = Field(default="", max_length=8000)
    candidates: list[CandidateProposal] = Field(default_factory=list, max_length=200)
    claims: list[ClaimProposal] = Field(min_length=1, max_length=100)
    metadata: AnalysisMetadata = Field(default_factory=AnalysisMetadata)


class AnalysisAction(VersionAction):
    idempotency_key: str = Field(min_length=1, max_length=128)


class ClaimEdit(StrictInput):
    """Explicit human wording/decision only; grounding is deliberately absent."""

    id: str = Field(min_length=1, max_length=128)
    text: str = Field(min_length=1, max_length=8000)
    suggested_verdict: Verdict
    explanation: str = Field(min_length=1, max_length=8000)
    limitations: str = Field(max_length=8000)
    next_step: str = Field(max_length=8000)


class ApplyAnalysisAction(VersionAction):
    selected_message_ids: list[str] = Field(default_factory=list, max_length=200)
    reviewed_claim_ids: list[str] = Field(min_length=1, max_length=100)
    claim_edits: list[ClaimEdit] = Field(default_factory=list, max_length=100)


class CollectorImportAction(StrictInput):
    start_at: str | None = Field(default=None, max_length=40)
    end_at: str | None = Field(default=None, max_length=40)
    limit_per_stream: int | None = Field(default=None, ge=1, le=500)
