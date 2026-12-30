"""Persistence for the editorial pilot.

Source observations and approval payloads are insert-only. Publication state is
kept separately so withdrawing access never requires rewriting the evidence or
an approved snapshot. These tables deliberately do not share the legacy schema.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import Boolean, Float, ForeignKey, Integer, JSON, String, Text, UniqueConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class Event(Base):
    __tablename__ = "workflow_events"

    id: Mapped[str] = mapped_column(String(96), primary_key=True)
    title: Mapped[str] = mapped_column(String(300))
    location: Mapped[str] = mapped_column(String(500))
    event_at: Mapped[str | None] = mapped_column(String(40), nullable=True)
    event_type: Mapped[str] = mapped_column(String(100), default="unknown")
    synthetic: Mapped[bool] = mapped_column(Boolean, default=False)
    working_version: Mapped[int] = mapped_column(Integer, default=1)
    draft: Mapped[dict[str, Any]] = mapped_column(JSON)
    draft_status: Mapped[str] = mapped_column(String(24), default="draft")
    approved_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    published_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    publication_status: Mapped[str] = mapped_column(String(24), default="unpublished")
    created_at: Mapped[str] = mapped_column(String(40))
    updated_at: Mapped[str] = mapped_column(String(40))


class Message(Base):
    __tablename__ = "workflow_messages"

    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    adapter: Mapped[str] = mapped_column(String(64))
    source_id: Mapped[str] = mapped_column(String(200))
    stream: Mapped[str] = mapped_column(String(8))
    language: Mapped[str | None] = mapped_column(String(20), nullable=True)
    source_name: Mapped[str] = mapped_column(String(300))
    published_at: Mapped[str] = mapped_column(String(40))
    received_at: Mapped[str] = mapped_column(String(40))
    event_at: Mapped[str | None] = mapped_column(String(40), nullable=True)
    location: Mapped[str] = mapped_column(String(500))
    event_type: Mapped[str] = mapped_column(String(100))
    raw_text: Mapped[str] = mapped_column(Text)
    raw_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    raw_media: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    source_metadata: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    provenance: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    synthetic: Mapped[bool] = mapped_column(Boolean, default=False)
    late: Mapped[bool] = mapped_column(Boolean, default=False)
    fingerprint: Mapped[str] = mapped_column(String(64))


class Claim(Base):
    __tablename__ = "workflow_claims"

    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    message_id: Mapped[str] = mapped_column(ForeignKey("workflow_messages.id"), index=True)
    question: Mapped[str] = mapped_column(String(500))
    text: Mapped[str] = mapped_column(Text)
    chain_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    chain_basis: Mapped[str] = mapped_column(Text, default="")
    attributes: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)


class Candidate(Base):
    __tablename__ = "workflow_candidates"
    __table_args__ = (UniqueConstraint("event_id", "message_id", name="uq_workflow_candidate_pair"),)

    id: Mapped[str] = mapped_column(String(96), primary_key=True)
    event_id: Mapped[str] = mapped_column(ForeignKey("workflow_events.id"), index=True)
    message_id: Mapped[str] = mapped_column(ForeignKey("workflow_messages.id"), index=True)
    status: Mapped[str] = mapped_column(String(24), default="pending")
    reason: Mapped[str] = mapped_column(Text, default="")
    score: Mapped[float] = mapped_column(Float)
    signals: Mapped[list[str]] = mapped_column(JSON, default=list)
    decided_by: Mapped[str | None] = mapped_column(String(200), nullable=True)
    decided_at: Mapped[str | None] = mapped_column(String(40), nullable=True)


class ApprovalSnapshot(Base):
    __tablename__ = "workflow_approval_snapshots"

    event_id: Mapped[str] = mapped_column(ForeignKey("workflow_events.id"), primary_key=True)
    revision: Mapped[int] = mapped_column(Integer, primary_key=True)
    approved_by: Mapped[str] = mapped_column(String(200))
    approved_at: Mapped[str] = mapped_column(String(40))
    payload: Mapped[dict[str, Any]] = mapped_column(JSON)


class Publication(Base):
    __tablename__ = "workflow_publications"

    event_id: Mapped[str] = mapped_column(ForeignKey("workflow_events.id"), primary_key=True)
    revision: Mapped[int] = mapped_column(Integer, primary_key=True)
    status: Mapped[str] = mapped_column(String(24))
    delivery_class: Mapped[str] = mapped_column(String(32))
    published_at: Mapped[str] = mapped_column(String(40))
    published_by: Mapped[str] = mapped_column(String(200))
    withdrawn_at: Mapped[str | None] = mapped_column(String(40), nullable=True)
    withdrawal_reason: Mapped[str | None] = mapped_column(Text, nullable=True)


class AuditEntry(Base):
    __tablename__ = "workflow_audit"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    event_id: Mapped[str] = mapped_column(ForeignKey("workflow_events.id"), index=True)
    version: Mapped[int] = mapped_column(Integer)
    action: Mapped[str] = mapped_column(String(48))
    actor: Mapped[str] = mapped_column(String(200))
    at: Mapped[str] = mapped_column(String(40))
    details: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)


class DraftRevision(Base):
    __tablename__ = "workflow_draft_revisions"

    event_id: Mapped[str] = mapped_column(ForeignKey("workflow_events.id"), primary_key=True)
    version: Mapped[int] = mapped_column(Integer, primary_key=True)
    draft: Mapped[dict[str, Any]] = mapped_column(JSON)
    link_decisions: Mapped[list[dict[str, Any]]] = mapped_column(JSON)
    action: Mapped[str] = mapped_column(String(48))
    actor: Mapped[str] = mapped_column(String(200))
    at: Mapped[str] = mapped_column(String(40))


class PublicationCommand(Base):
    __tablename__ = "workflow_publication_commands"

    event_id: Mapped[str] = mapped_column(ForeignKey("workflow_events.id"), primary_key=True)
    key: Mapped[str] = mapped_column(String(128), primary_key=True)
    expected_version: Mapped[int] = mapped_column(Integer)
    snapshot_revision: Mapped[int] = mapped_column(Integer)
    actor: Mapped[str] = mapped_column(String(200))
    created_at: Mapped[str] = mapped_column(String(40))

