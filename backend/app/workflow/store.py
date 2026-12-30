"""Transactional editorial workflow over an isolated SQLAlchemy database.

Every editor command uses the event's working-version compare-and-swap. Approved
content is insert-only, and publication points at that immutable snapshot.
Journalist reads never join a mutable draft or a raw source into their response.
"""

from __future__ import annotations

from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
from pathlib import Path
from threading import RLock
from typing import Any, Callable, Iterator

from pydantic import ValidationError
from sqlalchemy import create_engine, event as sqlalchemy_event, func, select, update
from sqlalchemy.engine import make_url
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from .adapters import SyntheticAdapter
from .matching import propose
from .models import (
    ApprovalSnapshot,
    AuditEntry,
    Base,
    Candidate,
    Claim,
    DraftRevision,
    Event,
    Message,
    Publication,
    PublicationCommand,
)
from .schemas import DraftDocument, IncomingEvent, IncomingMessage


class WorkflowError(Exception):
    def __init__(self, status_code: int, code: str, message: str, **details: Any):
        super().__init__(message)
        self.status_code = status_code
        self.detail = {"code": code, "message": message, **details}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _stamp(value: datetime | None = None) -> str:
    return (value or _now()).astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _source_stamp(value: str | None) -> str | None:
    if value is None:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            raise ValueError("Timezone is required")
        return parsed.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    except (ValueError, TypeError) as exc:
        raise WorkflowError(422, "invalid_source_time", "Укажіть дату, час і часовий пояс джерела.") from exc


def _digest(value: Any) -> str:
    return sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _editor_name(actor: Any) -> str:
    if getattr(actor, "role", None) != "editor":
        raise WorkflowError(403, "editor_required", "Ця дія доступна редактору.")
    return str(actor.username)


class WorkflowStore:
    def __init__(self, settings: Any):
        self.demo_mode = bool(settings.demo_mode)
        self.lease_seconds = int(settings.lease_seconds)
        self.renew_seconds = int(settings.renew_seconds)
        if self.lease_seconds <= 0 or self.renew_seconds <= 0:
            raise ValueError("Строк дозволеного перегляду та інтервал оновлення мають бути додатними")
        database_url = str(settings.workflow_database_url)
        kwargs: dict[str, Any] = {"pool_pre_ping": True, "hide_parameters": True}
        if database_url.startswith("sqlite"):
            kwargs["connect_args"] = {"check_same_thread": False, "timeout": 10}
            sqlite_path = make_url(database_url).database
            if sqlite_path and sqlite_path != ":memory:" and not sqlite_path.startswith("file:"):
                Path(sqlite_path).expanduser().parent.mkdir(parents=True, exist_ok=True)
            if ":memory:" in database_url or database_url.rstrip("/") in {"sqlite:", "sqlite+pysqlite:"}:
                kwargs["poolclass"] = StaticPool
        self.engine = create_engine(database_url, **kwargs)
        if self.engine.dialect.name == "sqlite":
            @sqlalchemy_event.listens_for(self.engine, "connect")
            def set_sqlite_foreign_keys(connection: Any, _record: Any) -> None:
                cursor = connection.cursor()
                cursor.execute("PRAGMA foreign_keys=ON")
                cursor.close()
        Base.metadata.create_all(self.engine)
        self.Session = sessionmaker(self.engine, expire_on_commit=False)
        # A StaticPool has one DBAPI connection. Never let concurrent requests
        # overlap transactions on it. Database CAS still covers other workers.
        self._lock = RLock()

    def close(self) -> None:
        self.engine.dispose()

    @contextmanager
    def _transaction(self) -> Iterator[Session]:
        with self._lock:
            with self.Session() as session:
                try:
                    with session.begin():
                        yield session
                except IntegrityError as exc:
                    raise WorkflowError(409, "write_conflict", "Дані вже змінилися. Оновіть картку.") from exc
                except OperationalError as exc:
                    if self.engine.dialect.name == "sqlite" and "locked" in str(exc.orig).lower():
                        raise WorkflowError(409, "write_conflict", "Картку зараз змінює інший запит. Оновіть її та повторіть дію.") from exc
                    raise WorkflowError(503, "storage_unavailable", "Сховище тимчасово недоступне. Дані не передано.") from exc

    @staticmethod
    def _event(session: Session, event_id: str) -> Event:
        value = session.get(Event, event_id)
        if value is None:
            raise WorkflowError(404, "event_not_found", "Подію не знайдено.")
        return value

    @staticmethod
    def _bump(session: Session, value: Event, expected: int, *, invalidate: bool = True) -> None:
        result = session.execute(
            update(Event)
            .where(Event.id == value.id, Event.working_version == expected)
            .values(working_version=Event.working_version + 1, updated_at=_stamp())
            .execution_options(synchronize_session=False)
        )
        if result.rowcount != 1:
            session.expire(value)
            raise WorkflowError(
                409,
                "version_conflict",
                "Картка змінилася. Завантажте поточну версію перед збереженням.",
                current_version=value.working_version,
            )
        session.refresh(value)
        if invalidate:
            value.approved_version = None
            value.draft_status = "draft"

    @staticmethod
    def _claim_side(claim: Claim, message: Message, *, text: str | None = None) -> dict[str, Any]:
        return {
            "claim_id": claim.id,
            "text": claim.text if text is None else text,
            "source_name": message.source_name,
            "published_at": message.published_at,
            "chain_id": claim.chain_id,
        }

    def _append_proposals(self, session: Session, value: Event, message_ids: list[str]) -> None:
        draft = deepcopy(value.draft)
        items = draft["items"]
        known_claims = {side["claim_id"] for item in items for stream in ("ru", "ua") for side in item[stream]}
        for message_id in message_ids:
            message = session.get(Message, message_id)
            assert message is not None
            claims = session.scalars(select(Claim).where(Claim.message_id == message_id).order_by(Claim.id)).all()
            for claim in claims:
                if claim.id in known_claims:
                    continue
                # This is only an editable comparison bucket; same question is
                # not a verified relation, agreement, or independent source.
                item_id = "item_" + _digest({"event": value.id, "question": claim.question})[:20]
                item = next((entry for entry in items if entry["id"] == item_id), None)
                if item is None:
                    item = {
                        "id": item_id,
                        "question": claim.question,
                        "relation": "unreviewed",
                        "verification": "unverified",
                        "evidence_note": "",
                        "ru": [],
                        "ua": [],
                    }
                    items.append(item)
                else:
                    item["relation"] = "unreviewed"
                    item["verification"] = "unverified"
                    item["evidence_note"] = ""
                item[message.stream].append(self._claim_side(claim, message))
                known_claims.add(claim.id)
        value.draft = draft

    @staticmethod
    def _remove_message_proposals(session: Session, value: Event, message_id: str) -> None:
        ids = set(session.scalars(select(Claim.id).where(Claim.message_id == message_id)).all())
        draft = deepcopy(value.draft)
        kept_items = []
        for item in draft["items"]:
            changed = False
            for stream in ("ru", "ua"):
                previous = item[stream]
                item[stream] = [side for side in previous if side["claim_id"] not in ids]
                changed |= len(item[stream]) != len(previous)
            if not item["ru"] and not item["ua"]:
                continue
            if changed:
                item["relation"] = "unreviewed"
                item["verification"] = "unverified"
                item["evidence_note"] = ""
            kept_items.append(item)
        draft["items"] = kept_items
        value.draft = draft

    @staticmethod
    def _record(session: Session, value: Event, action: str, actor: str, **details: Any) -> None:
        session.flush()
        moment = _stamp()
        decisions = [
            {"candidate_id": row.id, "message_id": row.message_id, "status": row.status, "reason": row.reason}
            for row in session.scalars(select(Candidate).where(Candidate.event_id == value.id).order_by(Candidate.id)).all()
        ]
        session.add(AuditEntry(
            event_id=value.id, version=value.working_version, action=action, actor=actor, at=moment, details=details,
        ))
        session.add(DraftRevision(
            event_id=value.id, version=value.working_version, draft=deepcopy(value.draft),
            link_decisions=decisions, action=action, actor=actor, at=moment,
        ))
        session.flush()

    def import_demo(self, stage: str, actor: Any) -> dict[str, Any]:
        _editor_name(actor)
        if not self.demo_mode:
            raise WorkflowError(403, "demo_disabled", "Навчальні матеріали можна імпортувати лише в увімкненому навчальному режимі.")
        if stage not in {"initial", "late"}:
            raise WorkflowError(422, "invalid_stage", "Невідомий етап імпорту.")
        if stage == "late":
            with self._transaction() as session:
                if session.scalar(select(func.count()).select_from(Event)) == 0:
                    raise WorkflowError(409, "initial_import_required", "Спочатку імпортуйте початкову навчальну вибірку.")
        adapter = SyntheticAdapter()
        return self.import_batch(adapter.read_batch(stage), actor=actor, adapter_name=adapter.name)

    def import_batch(self, batch: dict[str, Any], *, actor: Any, adapter_name: str,
                     on_imported: Callable[[Session, list[Message], str, dict[str, Any]], dict[str, int] | None] | None = None) -> dict[str, Any]:
        """Idempotently ingest already-authorized source observations.

        There is deliberately no public route accepting arbitrary URLs/SQL or
        arbitrary source batches. The optional trusted callback is internal
        integration code, never a request field. It shares this transaction;
        any callback failure rolls back observations and downstream changes.
        """
        actor_name = _editor_name(actor)
        try:
            event_inputs = [IncomingEvent.model_validate(item) for item in batch.get("events", [])]
            message_inputs = [IncomingMessage.model_validate(item) for item in batch.get("messages", [])]
        except ValidationError as exc:
            raise WorkflowError(422, "invalid_source_batch", "Дані джерела мають неправильну структуру. Пакет не імпортовано.") from exc
        if len(event_inputs) > 500 or len(message_inputs) > 2000:
            raise WorkflowError(422, "batch_too_large", "Пакет містить більше матеріалів, ніж дозволяє пілотна версія.")
        synthetic = bool(batch.get("synthetic", False))
        if synthetic and not self.demo_mode:
            raise WorkflowError(403, "demo_disabled", "Навчальні матеріали доступні лише в навчальному режимі.")
        counts = {"stage": batch.get("stage", "supplied"), "inserted_messages": 0, "inserted_events": 0,
                  "inserted_candidates": 0, "duplicate_messages": 0}
        with self._transaction() as session:
            new_event_ids: set[str] = set()
            for incoming in event_inputs:
                if session.get(Event, incoming.id) is not None:
                    continue
                event_at = _source_stamp(incoming.event_at)
                now = _stamp()
                value = Event(
                    id=incoming.id, title=incoming.title, location=incoming.location, event_at=event_at,
                    event_type=incoming.event_type, synthetic=synthetic, working_version=1,
                    draft={"title": incoming.title, "summary": incoming.summary,
                           "delivery_class": "PERSONAL_SUMMARY", "items": []},
                    draft_status="draft", publication_status="unpublished", created_at=now, updated_at=now,
                )
                session.add(value)
                new_event_ids.add(value.id)
                counts["inserted_events"] += 1
            session.flush()
            new_messages: list[Message] = []
            for incoming in message_inputs:
                if incoming.synthetic != synthetic:
                    raise WorkflowError(422, "source_class_mismatch", "Навчальні й робочі матеріали не можна змішувати в одному пакеті.")
                material = incoming.model_dump()
                material["published_at"] = _source_stamp(incoming.published_at)
                material["event_at"] = _source_stamp(incoming.event_at)
                material["received_at"] = _source_stamp(incoming.received_at)
                fingerprint = _digest(material)
                previous = session.get(Message, incoming.id)
                if previous is not None:
                    if previous.fingerprint != fingerprint or previous.adapter != adapter_name:
                        raise WorkflowError(409, "source_revision_conflict", "Збережений матеріал джерела не можна переписати. Для виправлення потрібен новий ідентифікатор версії.")
                    counts["duplicate_messages"] += 1
                    continue
                message = Message(
                    id=incoming.id, adapter=adapter_name, source_id=incoming.source_id, stream=incoming.stream,
                    language=incoming.language, source_name=incoming.source_name,
                    published_at=material["published_at"], received_at=material["received_at"] or _stamp(),
                    event_at=material["event_at"], location=incoming.location, event_type=incoming.event_type,
                    raw_text=incoming.raw_text, raw_url=incoming.raw_url, raw_media=deepcopy(incoming.raw_media),
                    source_metadata=deepcopy(incoming.source_metadata),
                    provenance=deepcopy(incoming.provenance), synthetic=incoming.synthetic, late=incoming.late,
                    fingerprint=fingerprint,
                )
                session.add(message)
                session.flush()
                seen: set[str] = set()
                for claim_input in incoming.claims:
                    if claim_input.id in seen or session.get(Claim, claim_input.id) is not None:
                        raise WorkflowError(409, "claim_identity_conflict", "Цей ідентифікатор твердження вже використано в іншому матеріалі джерела.")
                    seen.add(claim_input.id)
                    session.add(Claim(
                        id=claim_input.id, message_id=message.id, question=claim_input.question, text=claim_input.text,
                        chain_id=claim_input.chain_id or None, chain_basis=claim_input.chain_basis,
                        attributes={"predicate": claim_input.predicate, "value": claim_input.value, "total": claim_input.total},
                    ))
                session.flush()
                new_messages.append(message)
                counts["inserted_messages"] += 1
            all_events = list(session.scalars(select(Event).order_by(Event.id)).all())
            additions: dict[str, list[str]] = {}
            # New anchors also consider previously unmatched observations.
            all_messages = list(session.scalars(select(Message).order_by(Message.id)).all()) if new_event_ids else new_messages
            new_message_ids = {message.id for message in new_messages}
            for value in all_events:
                for message in all_messages:
                    if value.id not in new_event_ids and message.id not in new_message_ids:
                        continue
                    if value.synthetic != message.synthetic:
                        continue
                    proposal = propose(value, message)
                    if proposal is None:
                        continue
                    candidate_id = "cand_" + _digest({"event": value.id, "message": message.id})[:24]
                    if session.get(Candidate, candidate_id) is not None:
                        continue
                    session.add(Candidate(
                        id=candidate_id, event_id=value.id, message_id=message.id, status="pending",
                        reason="Система пропонує зв’язок. Редактор має його перевірити.",
                        score=proposal.score, signals=list(proposal.signals),
                    ))
                    additions.setdefault(value.id, []).append(message.id)
                    counts["inserted_candidates"] += 1
            session.flush()
            for value in all_events:
                if value.id not in additions and value.id not in new_event_ids:
                    continue
                if value.id not in new_event_ids:
                    self._bump(session, value, value.working_version)
                self._append_proposals(session, value, additions.get(value.id, []))
                self._record(session, value, "source_imported", actor_name,
                             adapter=adapter_name, stage=counts["stage"], messages=additions.get(value.id, []))
            if on_imported is not None:
                downstream_counts = on_imported(session, new_messages, actor_name, deepcopy(counts))
                if downstream_counts:
                    counts.update(downstream_counts)
            response = self._workspace(session)
            response["import"] = counts
            return response

    @staticmethod
    def _candidate_document(session: Session, value: Candidate) -> dict[str, Any]:
        message = session.get(Message, value.message_id)
        assert message is not None
        return {
            "id": value.id, "event_id": value.event_id, "message_id": value.message_id,
            "status": value.status, "reason": value.reason, "source_name": message.source_name,
            "stream": message.stream, "score": value.score, "signals": deepcopy(value.signals),
            "decided_by": value.decided_by, "decided_at": value.decided_at,
        }

    @staticmethod
    def _raw_document(session: Session, value: Message) -> dict[str, Any]:
        claims = session.scalars(select(Claim).where(Claim.message_id == value.id).order_by(Claim.id)).all()
        return {
            "id": value.id, "source_id": value.source_id, "stream": value.stream, "language": value.language,
            "source_name": value.source_name, "published_at": value.published_at, "received_at": value.received_at,
            "event_at": value.event_at, "location": value.location, "event_type": value.event_type,
            "raw_text": value.raw_text, "raw_url": value.raw_url, "raw_media": deepcopy(value.raw_media),
            "source_metadata": deepcopy(value.source_metadata),
            "provenance": deepcopy(value.provenance), "synthetic": value.synthetic, "late": value.late,
            "claims": [{"id": claim.id, "claim_id": claim.id, "question": claim.question, "text": claim.text,
                        "chain_id": claim.chain_id, "chain_basis": claim.chain_basis, **deepcopy(claim.attributes)}
                       for claim in claims],
        }

    @staticmethod
    def _event_summary(value: Event) -> dict[str, Any]:
        return {
            "id": value.id, "title": value.draft["title"], "location": value.location, "event_at": value.event_at,
            "event_type": value.event_type, "working_version": value.working_version,
            "publication_status": value.publication_status, "published_version": value.published_version,
            "approved_version": value.approved_version, "draft_status": value.draft_status,
            "draft": deepcopy(value.draft), "synthetic": value.synthetic, "updated_at": value.updated_at,
        }

    def _event_document(self, session: Session, value: Event) -> dict[str, Any]:
        session.flush()
        result = self._event_summary(value)
        candidates = session.scalars(select(Candidate).where(Candidate.event_id == value.id).order_by(Candidate.message_id)).all()
        result["candidates"] = [self._candidate_document(session, entry) for entry in candidates]
        result["messages"] = [self._raw_document(session, session.get(Message, entry.message_id)) for entry in candidates]
        history = []
        for entry in session.scalars(select(AuditEntry).where(AuditEntry.event_id == value.id).order_by(AuditEntry.id.desc())).all():
            revision = session.get(DraftRevision, (value.id, entry.version))
            history.append({
                "id": entry.id, "version": entry.version, "action": entry.action, "actor": entry.actor, "at": entry.at,
                "reason": entry.details.get("reason", ""), "details": deepcopy(entry.details),
                "draft": deepcopy(revision.draft) if revision else None,
                "link_decisions": deepcopy(revision.link_decisions) if revision else [],
            })
        result["history"] = history
        return result

    def _workspace(self, session: Session) -> dict[str, Any]:
        session.flush()
        values = session.scalars(select(Event).order_by(Event.event_at, Event.id)).all()
        candidates = session.scalars(select(Candidate).order_by(Candidate.event_id, Candidate.message_id)).all()
        linked_ids = {candidate.message_id for candidate in candidates}
        messages = session.scalars(select(Message).order_by(Message.published_at, Message.id)).all()
        return {
            "synthetic": self.demo_mode,
            "source_status": {
                "adapter": "synthetic-fixtures" if self.demo_mode else "legacy-mysql",
                "connected": self.demo_mode,
                "live_verified": False,
                "last_import_at": max((message.received_at for message in messages), default=None),
                "message_count": len(messages),
                "message": "Навчальний набір даних. Підключення робочих джерел ще не перевірено."
                           if self.demo_mode else "Робоче джерело не підключено. Автоматичного доступу до збирача немає.",
            },
            "events": [self._event_summary(value) for value in values],
            "candidates": [self._candidate_document(session, value) for value in candidates],
            "unmatched_messages": [self._raw_document(session, message) for message in messages if message.id not in linked_ids],
        }

    def workspace(self) -> dict[str, Any]:
        with self._transaction() as session:
            return self._workspace(session)

    def get_event(self, event_id: str) -> dict[str, Any]:
        with self._transaction() as session:
            return self._event_document(session, self._event(session, event_id))

    def get_raw(self, message_id: str) -> dict[str, Any]:
        with self._transaction() as session:
            message = session.get(Message, message_id)
            if message is None:
                raise WorkflowError(404, "message_not_found", "Матеріал джерела не знайдено.")
            return self._raw_document(session, message)

    def decide_candidate(self, candidate_id: str, *, status: str, reason: str, expected_version: int, actor: Any) -> dict[str, Any]:
        actor_name = _editor_name(actor)
        if status not in {"confirmed", "rejected", "uncertain"}:
            raise WorkflowError(422, "invalid_link_status", "Невідомий статус зв’язку.")
        if status != "confirmed" and not reason.strip():
            raise WorkflowError(422, "reason_required", "Поясніть, чому відхиляєте зв’язок або сумніваєтеся в ньому.")
        with self._transaction() as session:
            candidate = session.get(Candidate, candidate_id)
            if candidate is None:
                raise WorkflowError(404, "candidate_not_found", "Пропозицію зв’язку не знайдено.")
            value = self._event(session, candidate.event_id)
            self._bump(session, value, expected_version)
            candidate.status = status
            candidate.reason = reason.strip() or "Редактор підтвердив зв’язок із подією."
            candidate.decided_by = actor_name
            candidate.decided_at = _stamp()
            if status == "rejected":
                self._remove_message_proposals(session, value, candidate.message_id)
            else:
                self._append_proposals(session, value, [candidate.message_id])
            self._record(session, value, "link_decided", actor_name, candidate_id=candidate.id,
                         message_id=candidate.message_id, status=status, reason=candidate.reason)
            return self._event_document(session, value)

    def _normalize_draft(self, session: Session, value: Event, document: dict[str, Any]) -> dict[str, Any]:
        try:
            draft = DraftDocument.model_validate(document).model_dump()
        except ValidationError as exc:
            raise WorkflowError(422, "invalid_draft", "Перевірте заповнення полів картки.") from exc
        candidates = {entry.message_id: entry for entry in session.scalars(select(Candidate).where(Candidate.event_id == value.id)).all()}
        seen_claims: set[str] = set()
        seen_items: set[str] = set()
        for item in draft["items"]:
            if item["id"] in seen_items:
                raise WorkflowError(422, "duplicate_item", "Ідентифікатори пунктів порівняння мають відрізнятися.")
            seen_items.add(item["id"])
            for stream in ("ru", "ua"):
                canonical_sides = []
                for side in item[stream]:
                    claim = session.get(Claim, side["claim_id"])
                    if claim is None or claim.message_id not in candidates:
                        raise WorkflowError(422, "unlinked_claim", "Це твердження не належить до матеріалів, запропонованих для цієї події.")
                    if candidates[claim.message_id].status == "rejected":
                        raise WorkflowError(422, "rejected_evidence", "Відхилене джерело не можна включати до картки.")
                    if claim.id in seen_claims:
                        raise WorkflowError(422, "duplicate_claim", "Одне твердження не можна враховувати в картці двічі.")
                    seen_claims.add(claim.id)
                    message = session.get(Message, claim.message_id)
                    assert message is not None
                    if message.stream != stream:
                        raise WorkflowError(422, "stream_mismatch", "Потік джерела не можна змінювати в редакційній картці.")
                    if side.get("source_name") is not None and side["source_name"] != message.source_name:
                        raise WorkflowError(422, "source_metadata_mismatch", "Назва джерела має збігатися з вихідним матеріалом.")
                    if side.get("published_at") is not None and _source_stamp(side["published_at"]) != message.published_at:
                        raise WorkflowError(422, "source_metadata_mismatch", "Час повідомлення має збігатися з вихідним матеріалом.")
                    if side.get("chain_id") is not None and side["chain_id"] != claim.chain_id:
                        raise WorkflowError(422, "source_metadata_mismatch", "Ланцюжок походження має збігатися з вихідним матеріалом.")
                    canonical_sides.append(self._claim_side(claim, message, text=side["text"]))
                item[stream] = canonical_sides
        return draft

    def save_draft(self, event_id: str, *, expected_version: int, document: dict[str, Any], actor: Any) -> dict[str, Any]:
        actor_name = _editor_name(actor)
        with self._transaction() as session:
            value = self._event(session, event_id)
            draft = self._normalize_draft(session, value, document)
            self._bump(session, value, expected_version)
            value.draft = draft
            value.title = draft["title"]
            self._record(session, value, "draft_saved", actor_name)
            return self._event_document(session, value)

    @staticmethod
    def _validate_approval(session: Session, value: Event, draft: dict[str, Any]) -> None:
        if not draft["summary"].strip():
            raise WorkflowError(422, "summary_required", "Перед затвердженням заповніть редакційний підсумок.")
        if not draft["items"]:
            raise WorkflowError(422, "evidence_required", "Картка має містити хоча б один пункт із джерелом.")
        candidates = {entry.message_id: entry for entry in session.scalars(select(Candidate).where(Candidate.event_id == value.id)).all()}
        for item in draft["items"]:
            if item["relation"] == "unreviewed":
                raise WorkflowError(422, "relation_unreviewed", "Редактор має перевірити співвідношення тверджень у кожному пункті.")
            if not item["ru"] and not item["ua"]:
                raise WorkflowError(422, "empty_comparison", "Пункт порівняння не може бути порожнім.")
            if item["relation"] in {"agrees", "contradicts"} and len(item["ru"]) + len(item["ua"]) < 2:
                # Relations describe claims, not national streams. Two sources
                # within one stream can disagree while the other side is absent.
                raise WorkflowError(422, "missing_comparable_claim", "Щоб визначити згоду або суперечність, потрібні щонайменше два твердження.")
            if item["relation"] == "missing" and bool(item["ru"]) == bool(item["ua"]):
                raise WorkflowError(422, "invalid_missing_relation", "Статус відсутньої сторони можна вибрати, коли є відомості лише з одного потоку.")
            if item["verification"] in {"verified", "refuted"} and not item["evidence_note"].strip():
                raise WorkflowError(422, "verification_basis_required", "Укажіть підставу для підтвердження або спростування деталі.")
            for stream in ("ru", "ua"):
                for side in item[stream]:
                    claim = session.get(Claim, side["claim_id"])
                    if claim is None or claim.message_id not in candidates or candidates[claim.message_id].status != "confirmed":
                        raise WorkflowError(422, "link_unconfirmed", "Підтвердьте зв’язок кожного доданого повідомлення з подією.")

    @staticmethod
    def _counts(session: Session, draft: dict[str, Any]) -> dict[str, int]:
        messages: set[str] = set()
        chains: set[str] = set()
        unknown_claims: set[str] = set()
        for item in draft["items"]:
            for stream in ("ru", "ua"):
                for side in item[stream]:
                    claim = session.get(Claim, side["claim_id"])
                    assert claim is not None
                    messages.add(claim.message_id)
                    if claim.chain_id:
                        chains.add(claim.chain_id)
                    else:
                        unknown_claims.add(claim.id)
        return {"publication_count": len(messages), "chain_count": len(chains), "unknown_chain_count": len(unknown_claims)}

    def approve(self, event_id: str, *, expected_version: int, actor: Any) -> dict[str, Any]:
        actor_name = _editor_name(actor)
        with self._transaction() as session:
            value = self._event(session, event_id)
            draft = self._normalize_draft(session, value, value.draft)
            self._validate_approval(session, value, draft)
            self._bump(session, value, expected_version, invalidate=False)
            approved_at = _stamp()
            payload = {
                "id": value.id, "revision": value.working_version,
                "title": draft["title"], "summary": draft["summary"],
                "location": value.location, "event_at": value.event_at,
                "approved_at": approved_at, "approved_by": actor_name,
                "delivery_class": draft["delivery_class"], "synthetic": value.synthetic,
                "items": deepcopy(draft["items"]), **self._counts(session, draft),
            }
            session.add(ApprovalSnapshot(
                event_id=value.id, revision=value.working_version,
                approved_by=actor_name, approved_at=approved_at, payload=payload,
            ))
            value.approved_version = value.working_version
            value.draft_status = "approved"
            self._record(session, value, "approved", actor_name, snapshot_revision=value.approved_version)
            return self._event_document(session, value)

    def publish(self, event_id: str, *, expected_version: int, idempotency_key: str, actor: Any) -> dict[str, Any]:
        actor_name = _editor_name(actor)
        if not idempotency_key.strip() or len(idempotency_key) > 128:
            raise WorkflowError(422, "idempotency_key_required", "Для публікації потрібен ключ запиту, який захищає від повторного виконання.")
        with self._transaction() as session:
            value = self._event(session, event_id)
            command = session.get(PublicationCommand, (event_id, idempotency_key))
            if command is not None:
                if command.expected_version != expected_version:
                    raise WorkflowError(409, "idempotency_conflict", "Цей ключ уже використано для іншої версії запиту.")
                # Return the current editorial state; never resurrect a withdrawn
                # publication or replace a newer snapshot on a delayed retry.
                return self._event_document(session, value)
            if value.approved_version is None or value.draft_status != "approved":
                raise WorkflowError(422, "approval_required", "Перед публікацією затвердьте поточну редакційну версію.")
            snapshot = session.get(ApprovalSnapshot, (event_id, value.approved_version))
            if snapshot is None:
                raise WorkflowError(409, "approval_unavailable", "Затверджена версія недоступна.")
            if value.published_version == value.approved_version and value.publication_status == "published":
                if value.working_version != expected_version:
                    raise WorkflowError(409, "version_conflict", "Картка змінилася. Завантажте поточну версію.", current_version=value.working_version)
                session.add(PublicationCommand(
                    event_id=event_id, key=idempotency_key, expected_version=expected_version,
                    snapshot_revision=snapshot.revision, actor=actor_name, created_at=_stamp(),
                ))
                return self._event_document(session, value)
            if session.get(Publication, (event_id, snapshot.revision)) is not None:
                raise WorkflowError(409, "snapshot_already_used", "Щоб знову надати доступ до відкликаної версії, потрібне нове затвердження.")
            self._bump(session, value, expected_version, invalidate=False)
            published_at = _stamp()
            delivery_class = snapshot.payload["delivery_class"]
            for previous in session.scalars(select(Publication).where(Publication.event_id == event_id)).all():
                if previous.status == "published":
                    previous.status = "superseded"
                if delivery_class != "PERSONAL_SUMMARY" and previous.delivery_class == "PERSONAL_SUMMARY":
                    previous.status = "withdrawn"
                    previous.withdrawn_at = published_at
                    previous.withdrawal_reason = "Рівень доступу обмежено. Попередній доступ із особистих пристроїв закрито."
            session.add(Publication(
                event_id=event_id, revision=snapshot.revision, status="published", delivery_class=delivery_class,
                published_at=published_at, published_by=actor_name,
            ))
            session.add(PublicationCommand(
                event_id=event_id, key=idempotency_key, expected_version=expected_version,
                snapshot_revision=snapshot.revision, actor=actor_name, created_at=published_at,
            ))
            value.published_version = snapshot.revision
            value.publication_status = "published"
            self._record(session, value, "published", actor_name, snapshot_revision=snapshot.revision, delivery_class=delivery_class)
            return self._event_document(session, value)

    def revoke(self, event_id: str, *, expected_version: int, reason: str, actor: Any) -> dict[str, Any]:
        actor_name = _editor_name(actor)
        if not reason.strip():
            raise WorkflowError(422, "reason_required", "Укажіть причину відкликання картки.")
        with self._transaction() as session:
            value = self._event(session, event_id)
            if value.published_version is None or value.publication_status != "published":
                raise WorkflowError(409, "publication_unavailable", "Подія не має чинної публікації, яку можна відкликати.")
            self._bump(session, value, expected_version)
            publication = session.get(Publication, (event_id, value.published_version))
            assert publication is not None
            publication.status = "withdrawn"
            publication.withdrawn_at = _stamp()
            publication.withdrawal_reason = reason.strip()
            value.publication_status = "withdrawn"
            self._record(session, value, "withdrawn", actor_name, snapshot_revision=value.published_version, reason=reason.strip())
            return self._event_document(session, value)

    def _current_allowed(self, session: Session, event_id: str) -> tuple[ApprovalSnapshot, Publication]:
        value = session.get(Event, event_id)
        if value is None or value.published_version is None:
            raise WorkflowError(404, "card_unavailable", "Опублікована картка недоступна.")
        if value.publication_status == "withdrawn":
            raise WorkflowError(410, "card_withdrawn", "Редакція відкликала картку.")
        publication = session.get(Publication, (event_id, value.published_version))
        snapshot = session.get(ApprovalSnapshot, (event_id, value.published_version))
        if publication is None or snapshot is None or publication.status != "published":
            raise WorkflowError(404, "card_unavailable", "Опублікована картка недоступна.")
        if publication.delivery_class != "PERSONAL_SUMMARY" or snapshot.payload.get("delivery_class") != "PERSONAL_SUMMARY":
            # No browser parameter, header, editor role, or guessed historical
            # revision is treated as proof of a managed remote environment.
            raise WorkflowError(403, "delivery_restricted", "Цей матеріал недоступний в інтерфейсі для особистих пристроїв.")
        return snapshot, publication

    @staticmethod
    def _public_card(snapshot: ApprovalSnapshot, publication: Publication) -> dict[str, Any]:
        """Positive field list. Never return the persistence payload wholesale."""
        payload = snapshot.payload
        fields = (
            "id", "revision", "title", "summary", "location", "event_at", "approved_at", "approved_by",
            "delivery_class", "synthetic", "publication_count", "chain_count", "unknown_chain_count",
        )
        result = {key: deepcopy(payload[key]) for key in fields if key in payload}
        result["published_at"] = publication.published_at
        result["items"] = []
        for item in payload["items"]:
            visible = {key: deepcopy(item[key]) for key in ("id", "question", "relation", "verification", "evidence_note")}
            for stream in ("ru", "ua"):
                visible[stream] = [
                    {key: deepcopy(side[key]) for key in ("text", "source_name", "published_at", "chain_id")}
                    for side in item[stream]
                ]
            result["items"].append(visible)
        return result

    def _lease(self, revision: int) -> dict[str, Any]:
        now = _now()
        return {
            "revision": revision, "server_time": _stamp(now),
            "expires_at": _stamp(now + timedelta(seconds=self.lease_seconds)),
            "expires_in": self.lease_seconds,
            "renew_after": min(self.renew_seconds, max(1, self.lease_seconds - 1)),
        }

    def cards(self) -> dict[str, Any]:
        with self._transaction() as session:
            items = []
            for value in session.scalars(select(Event).where(Event.publication_status == "published").order_by(Event.event_at.desc(), Event.id)).all():
                try:
                    snapshot, publication = self._current_allowed(session, value.id)
                except WorkflowError as error:
                    if error.status_code in {403, 404, 410}:
                        continue
                    raise
                items.append(self._public_card(snapshot, publication))
            return {"items": items, "synthetic": self.demo_mode}

    def get_card(self, event_id: str) -> dict[str, Any]:
        with self._transaction() as session:
            snapshot, publication = self._current_allowed(session, event_id)
            return {"card": self._public_card(snapshot, publication), "lease": self._lease(snapshot.revision)}

    def renew_lease(self, event_id: str, revision: int) -> dict[str, Any]:
        with self._transaction() as session:
            snapshot, _publication = self._current_allowed(session, event_id)
            if revision != snapshot.revision:
                raise WorkflowError(409, "card_replaced", "Опубліковано нову редакційну версію. Завантажте картку знову.", latest_revision=snapshot.revision)
            return {"lease": self._lease(snapshot.revision)}
