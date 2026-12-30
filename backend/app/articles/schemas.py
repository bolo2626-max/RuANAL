from __future__ import annotations
from typing import Literal
from pydantic import Field
from ..workflow.schemas import StrictInput, VersionAction


class ArticleBlock(StrictInput):
    id: str = Field(min_length=1, max_length=96, pattern=r"^[A-Za-z0-9_-]+$")
    heading: str = Field(default="", max_length=300)
    text: str = Field(min_length=1, max_length=16000)
    basis_claim_ids: list[str] = Field(default_factory=list, max_length=100)


class ArticleDocument(StrictInput):
    title: str = Field(min_length=1, max_length=500)
    title_basis: list[str] = Field(default_factory=list, max_length=100)
    lead: str = Field(min_length=1, max_length=12000)
    lead_basis: list[str] = Field(default_factory=list, max_length=100)
    blocks: list[ArticleBlock] = Field(min_length=1, max_length=100)


class ArticleUpdate(ArticleDocument):
    expected_version: int = Field(ge=1)


class ArticleCreate(StrictInput):
    case_id: str = Field(min_length=1, max_length=96)
    case_revision: int = Field(ge=1)
    idempotency_key: str = Field(min_length=1, max_length=128)


class ArticleRegenerate(VersionAction):
    idempotency_key: str = Field(min_length=1, max_length=128)


class ArticleRebase(VersionAction):
    case_revision: int = Field(ge=1)


class SectionReview(StrictInput):
    section_id: str = Field(min_length=1, max_length=96)
    status: Literal["reviewed", "needs_review"]
    note: str = Field(default="", max_length=4000)


class ArticleReview(VersionAction):
    reviews: list[SectionReview] = Field(default_factory=list, max_length=102)
    decision: Literal["review", "changes_requested"] = "review"
    note: str = Field(default="", max_length=4000)


class ArticleLease(StrictInput):
    revision: int = Field(ge=1)
    case_revision: int = Field(ge=1)
