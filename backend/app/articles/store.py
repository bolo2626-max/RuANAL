"""Versioned authoring with permission checks inherited from source cases."""
from __future__ import annotations

from copy import deepcopy
from typing import Any
from uuid import uuid4

from pydantic import ValidationError
from sqlalchemy import select, update

from ..workflow.store import WorkflowError, _digest, _stamp
from .generation import TemplateArticleGenerator, permitted_context
from .models import Article, ArticleApproval, ArticleCommand, ArticleRevision
from .schemas import ArticleDocument


def _sections(document: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {
        "title": {"text": document["title"], "basis_claim_ids": document["title_basis"]},
        "lead": {"text": document["lead"], "basis_claim_ids": document["lead_basis"]},
        **{block["id"]: block for block in document["blocks"]},
    }


def _pending(document: dict[str, Any]) -> dict[str, Any]:
    return {key: {"status": "needs_review", "note": ""} for key in _sections(document)}


class ArticleStore:
    def __init__(self, workflow, casework):
        self.workflow = workflow
        self.casework = casework
        self.generator = TemplateArticleGenerator()

    @property
    def generator_status(self):
        return {"adapter": self.generator.name, "mode": "test_template", "live_model_connected": False,
                "message": "Черновик составлен по шаблону из утверждённых сведений. ИИ для написания текста здесь не используется."}

    @staticmethod
    def _actor(actor):
        if getattr(actor, "role", None) not in {"editor", "journalist"}:
            raise WorkflowError(403, "article_access_denied", "Материал недоступен.")

    def _row(self, session, article_id, actor):
        self._actor(actor)
        row = session.get(Article, article_id)
        if row is None:
            raise WorkflowError(404, "article_not_found", "Материал не найден.")
        if actor.role != "editor" and row.owner != actor.username:
            raise WorkflowError(403, "article_owner_required", "Материал доступен только автору и редактору.")
        return row

    @staticmethod
    def _expected(row, expected):
        if row.working_version != expected:
            raise WorkflowError(409, "article_version_conflict", "Материал изменился. Загрузите текущую версию.", current_version=row.working_version)

    def _bump(self, session, row, expected):
        self._expected(row, expected)
        result = session.execute(update(Article).where(Article.id == row.id, Article.working_version == expected)
                                 .values(working_version=expected + 1, updated_at=_stamp()).execution_options(synchronize_session=False))
        if result.rowcount != 1:
            raise WorkflowError(409, "article_version_conflict", "Материал изменился. Загрузите текущую версию.")
        session.refresh(row)

    def _current(self, session, row, actor, *, allow_editor_archive=False):
        try:
            return self.casework.current_public_case(session, row.case_id)
        except WorkflowError as error:
            if allow_editor_archive and actor.role == "editor" and error.status_code in {403, 404, 410}:
                return None
            raise WorkflowError(error.status_code, "article_basis_unavailable", "Основание материала недоступно. Дальнейшая выдача текста закрыта.") from error

    @staticmethod
    def _require_current(row, current):
        if current is None or current["revision"] != row.source_revision:
            raise WorkflowError(409, "article_basis_changed", "Опубликована новая версия основания. Обновите основание и повторно проверьте текст.")

    @staticmethod
    def _normalize(document, snapshot):
        try:
            result = ArticleDocument.model_validate(document).model_dump()
        except ValidationError as error:
            raise WorkflowError(422, "invalid_article", "Поля материала не соответствуют контракту.") from error
        ids = {claim["id"] for claim in snapshot.get("claims", [])}
        block_ids = [block["id"] for block in result["blocks"]]
        if len(set(block_ids)) != len(block_ids) or {"title", "lead"}.intersection(block_ids):
            raise WorkflowError(422, "duplicate_article_section", "Идентификаторы разделов должны различаться и не совпадать с title/lead.")
        for section in _sections(result).values():
            refs = section["basis_claim_ids"]
            if len(set(refs)) != len(refs) or not set(refs) <= ids:
                raise WorkflowError(422, "invalid_article_basis", "Основание должно ссылаться на утверждения выбранной версии разбора.")
        return result

    @staticmethod
    def _complete_references(row):
        ids = {claim["id"] for claim in row.source_snapshot.get("claims", [])}
        for section in _sections(row.document).values():
            refs = section["basis_claim_ids"]
            if not refs or not set(refs) <= ids:
                raise WorkflowError(422, "article_basis_required", "Укажите действующее основание для заголовка, лида и каждого раздела.")

    @staticmethod
    def _record(session, row, actor, action, note=""):
        session.add(ArticleRevision(article_id=row.id, version=row.working_version, source_revision=row.source_revision,
                                    document=deepcopy(row.document), reviews=deepcopy(row.reviews), review_status=row.review_status,
                                    action=action, actor=actor.username, note=note, at=_stamp()))
        session.flush()

    @staticmethod
    def _summary(row, current):
        basis_status = "access_blocked" if current is None else "current" if current["revision"] == row.source_revision else "recheck_required"
        return {"id": row.id, "title": row.document["title"], "case_id": row.case_id,
                "source_revision": row.source_revision, "current_case_revision": current["revision"] if current else None,
                "working_version": row.working_version, "revision": row.working_version,
                "review_status": row.review_status, "basis_status": basis_status,
                "approved_version": row.approved_version,
                "effective_approved": row.review_status == "approved" and row.approved_version == row.working_version and basis_status == "current",
                "owner": row.owner, "updated_at": row.updated_at, "created_at": row.created_at,
                "synthetic": bool(row.source_snapshot.get("synthetic")), "variant_of": row.variant_of,
                "generator": row.generator}

    def _document(self, session, row, actor):
        current = self._current(session, row, actor, allow_editor_archive=True)
        article = self._summary(row, current)
        article.update(document=deepcopy(row.document), reviews=deepcopy(row.reviews),
                       source_snapshot=deepcopy(row.source_snapshot), generator_status=self.generator_status)
        article["history"] = [{"version": entry.version, "source_revision": entry.source_revision,
                                "action": entry.action, "actor": entry.actor, "at": entry.at,
                                "note": entry.note}
                               for entry in session.scalars(select(ArticleRevision).where(ArticleRevision.article_id == row.id)
                                                            .order_by(ArticleRevision.version)).all()]
        # These are explicit messages to the author, not private investigation
        # notes. The review UI labels their audience before the editor saves.
        article["review_note"] = next((entry["note"] for entry in reversed(article["history"])
                                       if entry["action"] in {"reviewed", "changes_requested"}), "")
        lease = self.workflow._lease(row.working_version)
        lease["case_revision"] = current["revision"] if current else row.source_revision
        return {"article": article, "lease": lease}

    def list(self, actor):
        self._actor(actor)
        with self.workflow._transaction() as session:
            query = select(Article).order_by(Article.updated_at.desc(), Article.id)
            if actor.role != "editor":
                query = query.where(Article.owner == actor.username)
            items = []
            for row in session.scalars(query).all():
                try:
                    current = self._current(session, row, actor, allow_editor_archive=True)
                except WorkflowError as error:
                    if error.status_code in {403, 404, 410}:
                        continue
                    raise
                items.append(self._summary(row, current))
            return {"items": items, "generator_status": self.generator_status}

    def get(self, article_id, actor):
        with self.workflow._transaction() as session:
            return self._document(session, self._row(session, article_id, actor), actor)

    def _create(self, session, *, case_id, case_revision, key, actor, variant_of=None):
        self._actor(actor)
        command_payload = {"case_id": case_id, "case_revision": case_revision, "variant_of": variant_of}
        digest = _digest(command_payload)
        previous = session.get(ArticleCommand, (actor.username, key))
        if previous:
            if previous.request_digest != digest:
                raise WorkflowError(409, "article_idempotency_conflict", "Этот ключ уже использован для другой команды.")
            return self._document(session, self._row(session, previous.article_id, actor), actor)
        public_case = self.casework.current_public_case(session, case_id)
        if public_case["revision"] != case_revision:
            raise WorkflowError(409, "article_basis_changed", "Выбранная опубликованная версия изменилась. Обновите разбор.")
        snapshot = permitted_context(public_case)
        if not snapshot.get("claims"):
            raise WorkflowError(422, "article_claims_required", "Для материала нужны проверяемые утверждения в опубликованном разборе.")
        try:
            generated = self.generator.generate(deepcopy(snapshot))
        except Exception as error:
            raise WorkflowError(503, "article_generator_unavailable", "Составитель текста недоступен. Сохранённые материалы остаются в прежних версиях.") from error
        document = self._normalize(generated, snapshot)
        # A future asynchronous/model adapter may take time: do not save a result
        # after its source was replaced or withdrawn while generating.
        session.expire_all()
        if self.casework.current_public_case(session, case_id)["revision"] != case_revision:
            raise WorkflowError(409, "article_basis_changed", "Основание изменилось во время подготовки текста. Повторите после проверки новой версии.")
        now = _stamp()
        row = Article(id="art_" + uuid4().hex, owner=actor.username, case_id=case_id,
                      source_revision=case_revision, source_snapshot=snapshot, working_version=1,
                      review_status="draft", approved_version=None, document=document, reviews=_pending(document),
                      generator=self.generator.name, variant_of=variant_of, created_at=now, updated_at=now)
        session.add(row)
        session.flush()
        session.add(ArticleCommand(owner=actor.username, key=key, request_digest=digest, article_id=row.id))
        self._record(session, row, actor, "generated")
        return self._document(session, row, actor)

    def create(self, *, case_id, case_revision, idempotency_key, actor):
        with self.workflow._transaction() as session:
            return self._create(session, case_id=case_id, case_revision=case_revision, key=idempotency_key, actor=actor)

    def save(self, article_id, *, expected_version, document, actor):
        with self.workflow._transaction() as session:
            row = self._row(session, article_id, actor)
            self._current(session, row, actor)
            self._expected(row, expected_version)
            normalized = self._normalize(document, row.source_snapshot)
            if normalized == row.document:
                return self._document(session, row, actor)
            previous_sections = _sections(row.document)
            reviews = deepcopy(row.reviews)
            self._bump(session, row, expected_version)
            row.document = normalized
            row.reviews = {key: reviews.get(key, {"status": "needs_review", "note": ""})
                           if previous_sections.get(key) == section else {"status": "needs_review", "note": ""}
                           for key, section in _sections(normalized).items()}
            row.review_status = "draft"
            row.approved_version = None
            self._record(session, row, actor, "edited")
            return self._document(session, row, actor)

    def submit(self, article_id, *, expected_version, actor):
        with self.workflow._transaction() as session:
            row = self._row(session, article_id, actor)
            self._require_current(row, self._current(session, row, actor))
            self._complete_references(row)
            self._bump(session, row, expected_version)
            row.review_status = "in_review"
            row.approved_version = None
            self._record(session, row, actor, "submitted")
            return self._document(session, row, actor)

    def review(self, article_id, *, expected_version, reviews, decision, note, actor):
        if actor.role != "editor":
            raise WorkflowError(403, "editor_required", "Проверка материала доступна редактору.")
        with self.workflow._transaction() as session:
            row = self._row(session, article_id, actor)
            self._require_current(row, self._current(session, row, actor))
            if row.review_status != "in_review":
                raise WorkflowError(409, "article_not_in_review", "Сначала передайте текущую версию материала на проверку.")
            self._complete_references(row)
            next_reviews = deepcopy(row.reviews)
            seen = set()
            for check in reviews:
                key = check["section_id"]
                if key not in next_reviews or key in seen:
                    raise WorkflowError(422, "invalid_section_review", "Укажите каждый существующий раздел не более одного раза.")
                seen.add(key)
                if check["status"] == "reviewed" and not check["note"].strip():
                    raise WorkflowError(422, "article_review_note_required", "Укажите основание редакционной проверки формулировки.")
                next_reviews[key] = {"status": check["status"], "note": check["note"].strip(),
                                     "reviewed_by": actor.username, "reviewed_at": _stamp()}
            if decision == "changes_requested" and not note.strip():
                raise WorkflowError(422, "article_changes_note_required", "Укажите, какие правки нужны.")
            self._bump(session, row, expected_version)
            row.reviews = next_reviews
            row.approved_version = None
            if decision == "changes_requested":
                row.review_status = "changes_requested"
            self._record(session, row, actor, "changes_requested" if decision == "changes_requested" else "reviewed", note)
            return self._document(session, row, actor)

    def approve(self, article_id, *, expected_version, actor):
        if actor.role != "editor":
            raise WorkflowError(403, "editor_required", "Утверждение материала доступно редактору.")
        with self.workflow._transaction() as session:
            row = self._row(session, article_id, actor)
            self._require_current(row, self._current(session, row, actor))
            if row.review_status != "in_review":
                raise WorkflowError(409, "article_not_in_review", "Сначала передайте текущую версию материала на проверку.")
            self._complete_references(row)
            if any(row.reviews.get(key, {}).get("status") != "reviewed" or not row.reviews.get(key, {}).get("note", "").strip()
                   for key in _sections(row.document)):
                raise WorkflowError(422, "article_sections_unreviewed", "Проверьте формулировку и основание каждого раздела, включая заголовок и лид.")
            self._bump(session, row, expected_version)
            row.review_status = "approved"
            row.approved_version = row.working_version
            session.add(ArticleApproval(article_id=row.id, version=row.working_version,
                                        payload={"document": deepcopy(row.document), "reviews": deepcopy(row.reviews),
                                                 "source_snapshot": deepcopy(row.source_snapshot)},
                                        approved_by=actor.username, approved_at=_stamp()))
            self._record(session, row, actor, "approved")
            return self._document(session, row, actor)

    def rebase(self, article_id, *, expected_version, case_revision, actor):
        with self.workflow._transaction() as session:
            row = self._row(session, article_id, actor)
            current = self._current(session, row, actor)
            if current["revision"] != case_revision:
                raise WorkflowError(409, "article_basis_changed", "Выберите текущую опубликованную версию разбора.")
            self._bump(session, row, expected_version)
            row.source_snapshot = permitted_context(current)
            row.source_revision = case_revision
            row.reviews = _pending(row.document)
            row.review_status = "draft"
            row.approved_version = None
            self._record(session, row, actor, "basis_updated")
            return self._document(session, row, actor)

    def regenerate(self, article_id, *, expected_version, idempotency_key, actor):
        with self.workflow._transaction() as session:
            row = self._row(session, article_id, actor)
            self._expected(row, expected_version)
            current = self._current(session, row, actor)
            return self._create(session, case_id=row.case_id, case_revision=current["revision"], key=idempotency_key,
                                actor=actor, variant_of=row.id)

    def renew(self, article_id, *, revision, case_revision, actor):
        with self.workflow._transaction() as session:
            row = self._row(session, article_id, actor)
            current = self._current(session, row, actor, allow_editor_archive=True)
            current_revision = current["revision"] if current else row.source_revision
            if revision != row.working_version or case_revision != current_revision:
                raise WorkflowError(409, "article_view_changed", "Материал или его опубликованное основание изменились. Обновите просмотр.")
            lease = self.workflow._lease(row.working_version)
            lease["case_revision"] = current_revision
            return {"lease": lease}

    def history(self, article_id, actor):
        if actor.role != "editor":
            raise WorkflowError(403, "editor_required", "История материала доступна редактору.")
        with self.workflow._transaction() as session:
            self._row(session, article_id, actor)
            return {"items": [{"version": entry.version, "source_revision": entry.source_revision,
                                "document": deepcopy(entry.document), "reviews": deepcopy(entry.reviews),
                                "review_status": entry.review_status, "action": entry.action,
                                "actor": entry.actor, "note": entry.note, "at": entry.at}
                               for entry in session.scalars(select(ArticleRevision).where(ArticleRevision.article_id == article_id)
                                                            .order_by(ArticleRevision.version)).all()]}
