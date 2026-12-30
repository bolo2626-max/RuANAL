"""Article revisions are independent from investigation approval snapshots."""
from __future__ import annotations

from typing import Any
from sqlalchemy import ForeignKey, Integer, JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column
from ..workflow.models import Base


class Article(Base):
    __tablename__ = "article_drafts"
    id: Mapped[str] = mapped_column(String(96), primary_key=True)
    owner: Mapped[str] = mapped_column(String(200), index=True)
    case_id: Mapped[str] = mapped_column(String(96), index=True)
    source_revision: Mapped[int] = mapped_column(Integer)
    source_snapshot: Mapped[dict[str, Any]] = mapped_column(JSON)
    working_version: Mapped[int] = mapped_column(Integer, default=1)
    review_status: Mapped[str] = mapped_column(String(32), default="draft")
    approved_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    document: Mapped[dict[str, Any]] = mapped_column(JSON)
    reviews: Mapped[dict[str, Any]] = mapped_column(JSON)
    generator: Mapped[str] = mapped_column(String(100))
    variant_of: Mapped[str | None] = mapped_column(String(96), nullable=True)
    created_at: Mapped[str] = mapped_column(String(40))
    updated_at: Mapped[str] = mapped_column(String(40))


class ArticleRevision(Base):
    __tablename__ = "article_revisions"
    article_id: Mapped[str] = mapped_column(ForeignKey("article_drafts.id"), primary_key=True)
    version: Mapped[int] = mapped_column(Integer, primary_key=True)
    source_revision: Mapped[int] = mapped_column(Integer)
    document: Mapped[dict[str, Any]] = mapped_column(JSON)
    reviews: Mapped[dict[str, Any]] = mapped_column(JSON)
    review_status: Mapped[str] = mapped_column(String(32))
    action: Mapped[str] = mapped_column(String(48))
    actor: Mapped[str] = mapped_column(String(200))
    note: Mapped[str] = mapped_column(Text, default="")
    at: Mapped[str] = mapped_column(String(40))


class ArticleApproval(Base):
    __tablename__ = "article_approvals"
    article_id: Mapped[str] = mapped_column(ForeignKey("article_drafts.id"), primary_key=True)
    version: Mapped[int] = mapped_column(Integer, primary_key=True)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON)
    approved_by: Mapped[str] = mapped_column(String(200))
    approved_at: Mapped[str] = mapped_column(String(40))


class ArticleCommand(Base):
    __tablename__ = "article_commands"
    owner: Mapped[str] = mapped_column(String(200), primary_key=True)
    key: Mapped[str] = mapped_column(String(128), primary_key=True)
    request_digest: Mapped[str] = mapped_column(String(64))
    article_id: Mapped[str] = mapped_column(ForeignKey("article_drafts.id"))
