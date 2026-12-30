"""Case state and immutable approvals; source observations stay in workflow."""

from __future__ import annotations

from typing import Any

from sqlalchemy import Boolean, ForeignKey, Integer, JSON, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from ..workflow.models import Base


class Case(Base):
    __tablename__ = "casework_cases"

    id: Mapped[str] = mapped_column(String(96), primary_key=True)
    seed_message_id: Mapped[str] = mapped_column(ForeignKey("workflow_messages.id"), unique=True)
    origin_stream: Mapped[str] = mapped_column(String(8))
    title: Mapped[str] = mapped_column(String(300))
    synthetic: Mapped[bool] = mapped_column(Boolean, default=False)
    working_version: Mapped[int] = mapped_column(Integer, default=1)
    draft: Mapped[dict[str, Any]] = mapped_column(JSON)
    draft_status: Mapped[str] = mapped_column(String(24), default="draft")
    approved_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    published_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    publication_status: Mapped[str] = mapped_column(String(24), default="unpublished")
    created_at: Mapped[str] = mapped_column(String(40))
    updated_at: Mapped[str] = mapped_column(String(40))


class CaseLink(Base):
    __tablename__ = "casework_links"
    __table_args__ = (UniqueConstraint("case_id", "message_id", name="uq_casework_material"),)

    id: Mapped[str] = mapped_column(String(96), primary_key=True)
    case_id: Mapped[str] = mapped_column(ForeignKey("casework_cases.id"), index=True)
    message_id: Mapped[str] = mapped_column(ForeignKey("workflow_messages.id"), index=True)
    kind: Mapped[str] = mapped_column(String(24))
    status: Mapped[str] = mapped_column(String(24), default="pending")
    reason: Mapped[str] = mapped_column(Text, default="")
    signals: Mapped[list[str]] = mapped_column(JSON, default=list)
    decided_by: Mapped[str | None] = mapped_column(String(200), nullable=True)
    decided_at: Mapped[str | None] = mapped_column(String(40), nullable=True)


class CaseSnapshot(Base):
    __tablename__ = "casework_snapshots"

    case_id: Mapped[str] = mapped_column(ForeignKey("casework_cases.id"), primary_key=True)
    revision: Mapped[int] = mapped_column(Integer, primary_key=True)
    approved_by: Mapped[str] = mapped_column(String(200))
    approved_at: Mapped[str] = mapped_column(String(40))
    payload: Mapped[dict[str, Any]] = mapped_column(JSON)


class CasePublication(Base):
    __tablename__ = "casework_publications"

    case_id: Mapped[str] = mapped_column(ForeignKey("casework_cases.id"), primary_key=True)
    revision: Mapped[int] = mapped_column(Integer, primary_key=True)
    status: Mapped[str] = mapped_column(String(24))
    delivery_class: Mapped[str] = mapped_column(String(32))
    published_at: Mapped[str] = mapped_column(String(40))
    published_by: Mapped[str] = mapped_column(String(200))
    withdrawn_at: Mapped[str | None] = mapped_column(String(40), nullable=True)
    withdrawal_reason: Mapped[str | None] = mapped_column(Text, nullable=True)


class CaseHistory(Base):
    __tablename__ = "casework_history"

    case_id: Mapped[str] = mapped_column(ForeignKey("casework_cases.id"), primary_key=True)
    version: Mapped[int] = mapped_column(Integer, primary_key=True)
    action: Mapped[str] = mapped_column(String(48))
    actor: Mapped[str] = mapped_column(String(200))
    at: Mapped[str] = mapped_column(String(40))
    details: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    draft: Mapped[dict[str, Any]] = mapped_column(JSON)
    link_decisions: Mapped[list[dict[str, Any]]] = mapped_column(JSON)


class StartCommand(Base):
    __tablename__ = "casework_start_commands"

    actor: Mapped[str] = mapped_column(String(200), primary_key=True)
    key: Mapped[str] = mapped_column(String(128), primary_key=True)
    request_hash: Mapped[str] = mapped_column(String(64))
    case_id: Mapped[str] = mapped_column(ForeignKey("casework_cases.id"))
    created_at: Mapped[str] = mapped_column(String(40))


class PublishCommand(Base):
    __tablename__ = "casework_publish_commands"

    case_id: Mapped[str] = mapped_column(ForeignKey("casework_cases.id"), primary_key=True)
    key: Mapped[str] = mapped_column(String(128), primary_key=True)
    expected_version: Mapped[int] = mapped_column(Integer)
    snapshot_revision: Mapped[int] = mapped_column(Integer)
    actor: Mapped[str] = mapped_column(String(200))
    created_at: Mapped[str] = mapped_column(String(40))
