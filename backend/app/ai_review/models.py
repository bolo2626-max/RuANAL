"""Persistent private jobs over references to the sole source observation store."""

from __future__ import annotations

from typing import Any

from sqlalchemy import Boolean, ForeignKey, Integer, JSON, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from ..workflow.models import Base


class AnalysisJob(Base):
    __tablename__ = "ai_review_jobs"
    __table_args__ = (UniqueConstraint("case_id", "requested_by", "idempotency_key", name="uq_ai_review_request"),)

    id: Mapped[str] = mapped_column(String(96), primary_key=True)
    case_id: Mapped[str] = mapped_column(ForeignKey("casework_cases.id"), index=True)
    requested_by: Mapped[str] = mapped_column(String(200))
    idempotency_key: Mapped[str] = mapped_column(String(128))
    request_hash: Mapped[str] = mapped_column(String(64))
    base_version: Mapped[int] = mapped_column(Integer)
    synthetic: Mapped[bool] = mapped_column(Boolean)
    status: Mapped[str] = mapped_column(String(24), index=True)
    progress: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    source_manifest: Mapped[dict[str, Any]] = mapped_column(JSON)
    corpus_ids: Mapped[list[str]] = mapped_column(JSON)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    result: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    error: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[str] = mapped_column(String(40))
    started_at: Mapped[str | None] = mapped_column(String(40), nullable=True)
    finished_at: Mapped[str | None] = mapped_column(String(40), nullable=True)
    applied_at: Mapped[str | None] = mapped_column(String(40), nullable=True)
    applied_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    apply_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)


class CollectorImportRun(Base):
    __tablename__ = "ai_review_collector_imports"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    actor: Mapped[str] = mapped_column(String(200))
    imported_at: Mapped[str] = mapped_column(String(40))
    start_at: Mapped[str] = mapped_column(String(40))
    end_at: Mapped[str] = mapped_column(String(40))
    counts: Mapped[dict[str, Any]] = mapped_column(JSON)
