"""Transactional investigations with per-claim decisions and immutable delivery.

Source texts are stored only in workflow.Message/Claim. A case contains editable
interpretations, typed source links and an allow-listed approval snapshot. The
same SQLAlchemy transaction is shared with article dependency checks.
"""

from __future__ import annotations

from copy import deepcopy
import re
from typing import Any
from uuid import uuid4

from pydantic import ValidationError
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from ..workflow.models import Claim, Message
from ..workflow.schemas import IncomingMessage
from ..workflow.store import WorkflowError, WorkflowStore, _digest, _editor_name, _source_stamp, _stamp
from .fixtures import fixture_batch
from .matching import candidates
from .models import Case, CaseHistory, CaseLink, CasePublication, CaseSnapshot, PublishCommand, StartCommand
from .schemas import CaseDraft


def _id(prefix: str) -> str:
    return prefix + uuid4().hex


class CaseworkStore:
    def __init__(self, workflow: WorkflowStore):
        self.workflow = workflow

    @staticmethod
    def _case(session: Session, case_id: str) -> Case:
        value = session.get(Case, case_id)
        if value is None:
            raise WorkflowError(404, "case_not_found", "Розбір не знайдено.")
        return value

    @staticmethod
    def _bump(session: Session, value: Case, expected: int, *, invalidate: bool = True) -> None:
        result = session.execute(
            update(Case).where(Case.id == value.id, Case.working_version == expected)
            .values(working_version=Case.working_version + 1, updated_at=_stamp())
            .execution_options(synchronize_session=False)
        )
        if result.rowcount != 1:
            session.expire(value)
            raise WorkflowError(409, "version_conflict", "Розбір змінився. Завантажте поточну версію.", current_version=value.working_version)
        session.refresh(value)
        if invalidate:
            value.approved_version = None
            value.draft_status = "draft"

    @staticmethod
    def _links(session: Session, value: Case) -> list[CaseLink]:
        return list(session.scalars(select(CaseLink).where(CaseLink.case_id == value.id).order_by(CaseLink.message_id)).all())

    @staticmethod
    def _link_document(link: CaseLink) -> dict[str, Any]:
        return {key: deepcopy(getattr(link, key)) for key in (
            "id", "message_id", "kind", "status", "reason", "signals", "decided_by", "decided_at",
        )}

    def _record(self, session: Session, value: Case, action: str, actor: str, **details: Any) -> None:
        session.flush()
        session.add(CaseHistory(
            case_id=value.id, version=value.working_version, action=action, actor=actor, at=_stamp(),
            details=details, draft=deepcopy(value.draft),
            link_decisions=[self._link_document(link) for link in self._links(session, value)],
        ))
        session.flush()

    @staticmethod
    def _summary(value: Case) -> dict[str, Any]:
        return {"id": value.id, "title": value.title, "origin_stream": value.origin_stream,
                "working_version": value.working_version, "draft_status": value.draft_status,
                "approved_version": value.approved_version, "published_version": value.published_version,
                "publication_status": value.publication_status, "synthetic": value.synthetic,
                "location": value.draft["location"], "event_at": value.draft["event_at"],
                "created_at": value.created_at, "updated_at": value.updated_at}

    def _related(self, session: Session, message_id: str, *, exclude: str | None = None) -> list[dict[str, Any]]:
        result = []
        for link in session.scalars(select(CaseLink).where(CaseLink.message_id == message_id).order_by(CaseLink.case_id)).all():
            if link.case_id == exclude or link.status == "rejected":
                continue
            value = session.get(Case, link.case_id)
            if value is not None:
                result.append({"id": value.id, "title": value.title, "kind": link.kind, "status": link.status,
                               "reason": link.reason, "origin_stream": value.origin_stream})
        return result

    def _document(self, session: Session, value: Case) -> dict[str, Any]:
        session.flush()
        result = self._summary(value)
        result["seed_message_id"] = value.seed_message_id
        result["draft"] = deepcopy(value.draft)
        links = self._links(session, value)
        result["links"] = [self._link_document(link) for link in links]
        result["messages"] = [self.workflow._raw_document(session, session.get(Message, link.message_id)) for link in links]
        related = {}
        for link in links:
            for entry in self._related(session, link.message_id, exclude=value.id):
                related[entry["id"]] = entry
        result["related_cases"] = list(related.values())
        result["history"] = [
            {"version": entry.version, "action": entry.action, "actor": entry.actor, "at": entry.at,
             "details": deepcopy(entry.details), "draft": deepcopy(entry.draft),
             "link_decisions": deepcopy(entry.link_decisions)}
            for entry in session.scalars(select(CaseHistory).where(CaseHistory.case_id == value.id)
                                         .order_by(CaseHistory.version.desc())).all()
        ]
        return result

    def _feed(self, session: Session, stream: str | None = None, q: str = "") -> dict[str, Any]:
        query = select(Message).order_by(Message.published_at, Message.id)
        if stream:
            query = query.where(Message.stream == stream)
        all_messages = session.scalars(query).all()
        needle = q.casefold().strip()
        messages = [item for item in all_messages if not needle or needle in
                    (item.raw_text + " " + item.source_name + " " + item.location).casefold()]
        items = []
        for message in messages:
            document = self.workflow._raw_document(session, message)
            document["related_cases"] = self._related(session, message.id)
            items.append(document)
        working_messages = [message for message in all_messages if not message.synthetic]
        synthetic_messages = [message for message in all_messages if message.synthetic]
        if working_messages:
            source_message = "У сховищі є робочі матеріали. Статус останнього отримання показано окремо. Навчальні публікації мають власну позначку."
            adapter = "mixed-observations" if synthetic_messages else "legacy-mysql"
        else:
            source_message = "Вигадані навчальні матеріали. Відеофайла немає. Робочі підключення не перевірено." if self.workflow.demo_mode else "Показано лише вже імпортовані матеріали. Робоче з’єднання ще не перевірено."
            adapter = "casework-synthetic-fixtures" if self.workflow.demo_mode else "authorized-observations"
        return {
            "items": items, "synthetic": bool(synthetic_messages) and not working_messages if all_messages else self.workflow.demo_mode,
            "source_status": {
                "adapter": adapter,
                "connected": self.workflow.demo_mode and not working_messages, "live_verified": False,
                "last_import_at": max((item.received_at for item in all_messages), default=None),
                "message_count": len(all_messages),
                "synthetic_count": len(synthetic_messages), "working_count": len(working_messages),
                "message": source_message,
            },
        }

    def feed(self, stream: str | None = None, q: str = "") -> dict[str, Any]:
        if stream not in {None, "", "ru", "ua"}:
            raise WorkflowError(422, "invalid_stream", "Виберіть потік ru або ua.")
        with self.workflow._transaction() as session:
            return self._feed(session, stream, q)

    def list_cases(self) -> dict[str, Any]:
        with self.workflow._transaction() as session:
            return {"items": [self._summary(item) for item in session.scalars(select(Case).order_by(Case.updated_at.desc(), Case.id)).all()]}

    def get_case(self, case_id: str) -> dict[str, Any]:
        with self.workflow._transaction() as session:
            return self._document(session, self._case(session, case_id))

    @staticmethod
    def _proposed_evidence(message: Message) -> dict[str, Any]:
        metadata = message.source_metadata or {}
        kind = metadata.get("evidence_kind", "source_text")
        if not isinstance(kind, str) or kind not in {"source_text", "video_description", "document", "image_description", "other"}:
            kind = "other"
        return {
            "id": _id("ev_"), "message_id": message.id, "kind": kind,
            "locator": "Опис у публікації. Відеофайла немає." if kind == "video_description" else "Текст публікації. Межі фрагмента уточнює редактор.",
            "summary": str(metadata.get("evidence_summary") or "Публікація джерела. Редактор має описати, що вона дає для перевірки й що можна показати журналісту.")[:8000],
            "limitations": str(metadata.get("evidence_limitations") or "Зміст джерела та зв’язок з епізодом ще не перевірено.")[:8000],
            "checks": {name: {"status": "unreviewed", "note": ""} for name in ("origin", "location", "time", "integrity")},
        }

    def _append_proposals(self, session: Session, value: Case, message_ids: list[str], *, preserve_existing: bool = False) -> None:
        draft = deepcopy(value.draft)
        known_sources = {source_id for claim in draft["claims"] for source_id in claim["source_claim_ids"]}
        evidence_by_message = {evidence["message_id"]: evidence for evidence in draft["evidence"]}
        # A known claim-origin chain + exact structured predicate/value may
        # propose a common bucket. Wording alone never establishes equivalence.
        groups = {}
        for claim in ([] if preserve_existing else draft["claims"]):
            sources = [session.get(Claim, source_id) for source_id in claim["source_claim_ids"]]
            keys = {(item.chain_id, item.attributes.get("predicate"), _digest(item.attributes.get("value")))
                    for item in sources if item is not None and item.chain_id and item.attributes.get("predicate")}
            if len(keys) == 1:
                groups[next(iter(keys))] = claim
        for message_id in message_ids:
            message = session.get(Message, message_id)
            assert message is not None
            evidence = evidence_by_message.get(message.id)
            if evidence is None:
                evidence = self._proposed_evidence(message)
                draft["evidence"].append(evidence)
                evidence_by_message[message.id] = evidence
            for source in session.scalars(select(Claim).where(Claim.message_id == message.id).order_by(Claim.id)).all():
                if source.id in known_sources:
                    continue
                key = (source.chain_id, source.attributes.get("predicate"), _digest(source.attributes.get("value")))
                claim = groups.get(key) if source.chain_id and source.attributes.get("predicate") else None
                if claim is None:
                    claim = {"id": _id("cc_"), "text": source.text, "source_claim_ids": [],
                             "verdict": "unverified", "explanation": "", "limitations": "",
                             "next_step": "Перевірити формулювання, походження матеріалів та їхній зв’язок із твердженням.",
                             "evidence_links": []}
                    draft["claims"].append(claim)
                    if source.chain_id and source.attributes.get("predicate"):
                        groups[key] = claim
                else:
                    # A new attribution changes the working proposition. The
                    # prior published decision remains solely in its snapshot.
                    claim["verdict"] = "unverified"
                    claim["explanation"] = ""
                claim["source_claim_ids"].append(source.id)
                if not any(item["evidence_id"] == evidence["id"] for item in claim["evidence_links"]):
                    claim["evidence_links"].append({"evidence_id": evidence["id"], "relation": "context", "explanation": ""})
                known_sources.add(source.id)
        value.draft = draft

    @staticmethod
    def _collector_identity(message: Message) -> tuple[str, str, str] | None:
        metadata = message.source_metadata or {}
        if message.synthetic or message.adapter != "legacy-mysql":
            return None
        identity, table = metadata.get("collector_id"), metadata.get("source_table")
        if not isinstance(identity, (str, int)) or not str(identity) or table != f"content_items_{message.stream}":
            return None
        return message.stream, table, str(identity)

    def _on_collector_import(self, session: Session, new_messages: list[Message], actor: str) -> dict[str, int]:
        """Propose new immutable versions inside the source import transaction.

        Identity comes from the fixed collector table and row, never from
        semantic similarity. Earlier source links and per-claim decisions are
        retained verbatim; new versions start as separate unverified proposals.
        """
        incoming: dict[tuple[str, str, str], list[Message]] = {}
        for message in new_messages:
            identity = self._collector_identity(message)
            if identity is not None:
                incoming.setdefault(identity, []).append(message)
        counts = {"updated_cases": 0, "inserted_case_links": 0}
        if not incoming:
            return counts
        for value in session.scalars(select(Case).where(Case.synthetic.is_(False)).order_by(Case.id)).all():
            previous: dict[tuple[str, str, str], list[tuple[CaseLink, Message]]] = {}
            existing_ids = set()
            for link in self._links(session, value):
                message = session.get(Message, link.message_id)
                existing_ids.add(link.message_id)
                identity = self._collector_identity(message)
                if identity is not None:
                    previous.setdefault(identity, []).append((link, message))
            additions = []
            for identity, versions in incoming.items():
                if identity not in previous:
                    continue
                earlier = sorted(previous[identity], key=lambda entry: (entry[1].received_at, entry[1].id))
                previous_link = earlier[-1][0]
                for message in versions:
                    if message.id not in existing_ids:
                        additions.append((message, previous_link.kind, [entry[1].id for entry in earlier]))
                        existing_ids.add(message.id)
            if not additions:
                continue
            self._bump(session, value, value.working_version)
            for message, kind, prior_ids in additions:
                session.add(CaseLink(
                    id=_id("cl_"), case_id=value.id, message_id=message.id, kind=kind, status="pending",
                    reason="Збирач зберіг нову версію публікації, уже пов’язаної з розбором. Редактор ще не перевірив зміни та зв’язок.",
                    signals=["Збігаються потік, таблиця та ідентифікатор публікації збирача.",
                             "Зв’язок нової версії запропоновано для перевірки. Її зміст ще не підтверджено."],
                ))
            session.flush()
            self._append_proposals(session, value, [message.id for message, _kind, _prior in additions], preserve_existing=True)
            self._record(session, value, "source_imported", actor, adapter="legacy-mysql", stage="collector",
                         messages=[message.id for message, _kind, _prior in additions],
                         source_versions=[{"message_id": message.id, "previous_message_ids": prior_ids}
                                          for message, _kind, prior_ids in additions])
            counts["updated_cases"] += 1
            counts["inserted_case_links"] += len(additions)
        return counts

    def _search(self, session: Session, value: Case) -> list[str]:
        existing = {item.message_id: item for item in self._links(session, value)}
        seed = session.get(Message, value.seed_message_id)
        assert seed is not None
        messages = list(session.scalars(select(Message).where(Message.synthetic == value.synthetic).order_by(Message.id)).all())
        confirmed = [session.get(Message, link.message_id) for link in existing.values()
                     if link.kind == "about_event" and link.status == "confirmed"]
        proposals = candidates(seed, messages, confirmed)
        added = []
        for message_id, proposal in proposals.items():
            if message_id in existing:
                continue
            session.add(CaseLink(
                id=_id("cl_"), case_id=value.id, message_id=message_id, kind=proposal.kind,
                status="pending", reason="Система пропонує зв’язок. Редактор має його перевірити.",
                signals=list(proposal.signals),
            ))
            added.append(message_id)
        session.flush()
        self._append_proposals(session, value, added)
        return added

    @staticmethod
    def _remove_message_proposals(session: Session, value: Case, message_id: str) -> None:
        source_ids = set(session.scalars(select(Claim.id).where(Claim.message_id == message_id)).all())
        draft = deepcopy(value.draft)
        evidence_ids = {item["id"] for item in draft["evidence"] if item["message_id"] == message_id}
        draft["evidence"] = [item for item in draft["evidence"] if item["id"] not in evidence_ids]
        kept = []
        for claim in draft["claims"]:
            previous_sources, previous_evidence = claim["source_claim_ids"], claim["evidence_links"]
            claim["source_claim_ids"] = [source_id for source_id in previous_sources if source_id not in source_ids]
            claim["evidence_links"] = [item for item in previous_evidence if item["evidence_id"] not in evidence_ids]
            if not claim["source_claim_ids"] and not claim["evidence_links"]:
                continue
            if previous_sources != claim["source_claim_ids"] or previous_evidence != claim["evidence_links"]:
                claim["verdict"], claim["explanation"] = "unverified", ""
                claim["next_step"] = "Після відхилення матеріалу підстави змінилися. Потрібне нове рішення редактора."
            kept.append(claim)
        draft["claims"] = kept
        value.draft = draft

    def from_message(self, message_id: str, *, idempotency_key: str, create_separate: bool = False, actor: Any) -> dict[str, Any]:
        actor_name = _editor_name(actor)
        if not idempotency_key.strip() or len(idempotency_key) > 128:
            raise WorkflowError(422, "idempotency_key_required", "Щоб почати розбір, потрібен ключ запиту, який захищає від повторного виконання.")
        request_hash = _digest({"message_id": message_id, "create_separate": create_separate})
        with self.workflow._transaction() as session:
            command = session.get(StartCommand, (actor_name, idempotency_key))
            if command is not None:
                if command.request_hash != request_hash:
                    raise WorkflowError(409, "idempotency_conflict", "Цей ключ уже використано для іншого запиту.")
                return {"case": self._document(session, self._case(session, command.case_id)), "created": False,
                        "requires_choice": False, "suggestions": []}
            seed = session.get(Message, message_id)
            if seed is None:
                raise WorkflowError(404, "source_not_found", "Вихідну публікацію не знайдено.")
            same_seed = session.scalar(select(Case).where(Case.seed_message_id == message_id))
            if same_seed is not None:
                session.add(StartCommand(actor=actor_name, key=idempotency_key, request_hash=request_hash,
                                         case_id=same_seed.id, created_at=_stamp()))
                return {"case": self._document(session, same_seed), "created": False, "requires_choice": False, "suggestions": []}
            suggestions = []
            for related in self._related(session, message_id):
                if related["kind"] == "about_event":
                    suggestions.append({"id": related["id"], "title": related["title"],
                                        "reason": "Цю публікацію вже додано або запропоновано до розбору. Відкрийте наявний розбір або створіть окремий епізод."})
            suggested_ids = {item["id"] for item in suggestions}
            observations = list(session.scalars(select(Message).where(Message.synthetic == seed.synthetic).order_by(Message.id)).all())
            for existing_case in session.scalars(select(Case).where(Case.synthetic == seed.synthetic).order_by(Case.id)).all():
                if existing_case.id in suggested_ids:
                    continue
                existing_links = self._links(session, existing_case)
                if any(link.message_id == message_id for link in existing_links):
                    # Preserve explicit rejection and non-event link types.
                    continue
                existing_seed = session.get(Message, existing_case.seed_message_id)
                anchors = [session.get(Message, link.message_id) for link in existing_links
                           if link.status == "confirmed" and link.kind == "about_event"]
                proposed = candidates(existing_seed, observations, anchors).get(message_id)
                if proposed and proposed.kind == "about_event":
                    suggestions.append({"id": existing_case.id, "title": existing_case.title,
                                        "reason": "Знайдено можливий зв’язок із наявним розбором. Об’єднання потребує рішення редактора."})
            if suggestions and not create_separate:
                return {"case": None, "created": False, "requires_choice": True, "suggestions": suggestions}
            moment = _stamp()
            draft = CaseDraft(
                title=("Розбір публікації: " + seed.source_name)[:300], location=seed.location, event_at=seed.event_at,
                context_limitations="Початкові відомості про епізод взято з публікації джерела. Їх ще не перевірено.",
                unknowns="Час події не встановлено." if not seed.event_at else "",
            ).model_dump()
            value = Case(id=_id("case_"), seed_message_id=seed.id, origin_stream=seed.stream,
                         title=draft["title"], synthetic=seed.synthetic, working_version=1,
                         draft=draft, draft_status="draft", publication_status="unpublished",
                         created_at=moment, updated_at=moment)
            session.add(value)
            session.flush()
            session.add(CaseLink(id=_id("cl_"), case_id=value.id, message_id=seed.id, kind="about_event",
                                 status="pending", reason="Редактор вибрав початкову публікацію. Її зв’язок з епізодом ще не підтверджено.",
                                 signals=["З цієї публікації почався розбір. Потік джерела не визначає висновок."]))
            session.flush()
            self._append_proposals(session, value, [seed.id])
            additions = self._search(session, value)
            self._record(session, value, "case_started", actor_name, message_id=seed.id, proposed_messages=additions)
            session.add(StartCommand(actor=actor_name, key=idempotency_key, request_hash=request_hash,
                                     case_id=value.id, created_at=moment))
            return {"case": self._document(session, value), "created": True, "requires_choice": False, "suggestions": suggestions}

    def search(self, case_id: str, *, expected_version: int, actor: Any) -> dict[str, Any]:
        actor_name = _editor_name(actor)
        with self.workflow._transaction() as session:
            value = self._case(session, case_id)
            self._bump(session, value, expected_version)
            additions = self._search(session, value)
            self._record(session, value, "sources_searched", actor_name, proposed_messages=additions)
            return self._document(session, value)

    def decide_link(self, case_id: str, link_id: str, *, expected_version: int, status: str, kind: str, reason: str, actor: Any) -> dict[str, Any]:
        actor_name = _editor_name(actor)
        with self.workflow._transaction() as session:
            value = self._case(session, case_id)
            link = session.get(CaseLink, link_id)
            if link is None or link.case_id != case_id:
                raise WorkflowError(404, "link_not_found", "Запропонований зв’язок не знайдено в цьому розборі.")
            if status not in {"pending", "confirmed", "rejected", "uncertain"} or kind not in {"about_event", "reused_media", "narrative"}:
                raise WorkflowError(422, "invalid_link_decision", "Невідомий тип або статус зв’язку.")
            self._bump(session, value, expected_version)
            previous = {"status": link.status, "kind": link.kind}
            link.status, link.kind, link.reason = status, kind, reason.strip()
            link.decided_by, link.decided_at = actor_name, _stamp()
            if status == "rejected":
                self._remove_message_proposals(session, value, link.message_id)
            elif previous["status"] == "rejected":
                self._append_proposals(session, value, [link.message_id])
            # Raw observations and the prior draft remain in editor history;
            # rejecting a candidate cannot leak it into the active projection.
            self._record(session, value, "link_decided", actor_name, link_id=link.id, previous=previous,
                         status=status, kind=kind, reason=link.reason)
            return self._document(session, value)

    def add_link(self, case_id: str, *, expected_version: int, message_id: str, kind: str, reason: str, actor: Any) -> dict[str, Any]:
        actor_name = _editor_name(actor)
        with self.workflow._transaction() as session:
            value = self._case(session, case_id)
            message = session.get(Message, message_id)
            if message is None:
                raise WorkflowError(404, "source_not_found", "Вихідну публікацію не знайдено.")
            if message.synthetic != value.synthetic:
                raise WorkflowError(422, "source_class_mismatch", "Навчальні й робочі матеріали не можна змішувати в одному розборі.")
            if kind not in {"about_event", "reused_media", "narrative"} or not reason.strip():
                raise WorkflowError(422, "link_reason_required", "Виберіть тип зв’язку й поясніть, чому додаєте матеріал.")
            if any(link.message_id == message_id for link in self._links(session, value)):
                raise WorkflowError(409, "link_exists", "Публікація вже є в розборі. Змініть наявний зв’язок.")
            self._bump(session, value, expected_version)
            session.add(CaseLink(id=_id("cl_"), case_id=case_id, message_id=message_id, kind=kind,
                                 status="pending", reason=reason.strip(),
                                 signals=["Редактор додав матеріал вручну. Зв’язок ще потребує окремого рішення."]))
            session.flush()
            self._append_proposals(session, value, [message_id])
            self._record(session, value, "source_added", actor_name, message_id=message_id, kind=kind, reason=reason.strip())
            return self._document(session, value)

    def import_demo(self, stage: str, actor: Any) -> dict[str, Any]:
        actor_name = _editor_name(actor)
        if not self.workflow.demo_mode:
            raise WorkflowError(403, "demo_disabled", "Навчальні матеріали можна імпортувати лише в увімкненому навчальному режимі.")
        if stage not in {"initial", "late"}:
            raise WorkflowError(422, "invalid_stage", "Невідомий етап імпорту.")
        batch = fixture_batch(stage)
        incoming_messages = [IncomingMessage.model_validate(item) for item in batch["messages"]]
        counts = {"stage": stage, "inserted_messages": 0, "duplicate_messages": 0, "updated_cases": 0}
        with self.workflow._transaction() as session:
            if stage == "late" and session.get(Message, "I01") is None:
                raise WorkflowError(409, "initial_import_required", "Спочатку імпортуйте початкову навчальну стрічку.")
            for incoming in incoming_messages:
                material = incoming.model_dump()
                for key in ("published_at", "received_at", "event_at"):
                    material[key] = _source_stamp(material[key])
                fingerprint = _digest(material)
                previous = session.get(Message, incoming.id)
                if previous is not None:
                    if previous.fingerprint != fingerprint or previous.adapter != "casework-synthetic-fixtures":
                        raise WorkflowError(409, "source_revision_conflict", "Збережений матеріал джерела не можна переписати. Для виправлення потрібна нова версія джерела.")
                    counts["duplicate_messages"] += 1
                    continue
                message = Message(
                    **{key: deepcopy(material[key]) for key in (
                        "id", "source_id", "stream", "language", "source_name", "published_at", "event_at", "location",
                        "event_type", "raw_text", "raw_url", "raw_media", "source_metadata", "provenance", "synthetic", "late",
                    )}, adapter="casework-synthetic-fixtures", received_at=material["received_at"] or _stamp(), fingerprint=fingerprint,
                )
                session.add(message)
                session.flush()
                for incoming_claim in incoming.claims:
                    if session.get(Claim, incoming_claim.id) is not None:
                        raise WorkflowError(409, "claim_identity_conflict", "Ідентифікатор вихідного твердження вже використано.")
                    session.add(Claim(id=incoming_claim.id, message_id=message.id, question=incoming_claim.question,
                                      text=incoming_claim.text, chain_id=incoming_claim.chain_id, chain_basis=incoming_claim.chain_basis,
                                      attributes={"predicate": incoming_claim.predicate, "value": incoming_claim.value, "total": incoming_claim.total}))
                session.flush()
                counts["inserted_messages"] += 1
            if counts["inserted_messages"]:
                for value in session.scalars(select(Case).where(Case.synthetic.is_(True)).order_by(Case.id)).all():
                    # Search and mutation are in the same transaction as raw
                    # ingestion, so an import cannot leave half-applied drafts.
                    additions = self._search(session, value)
                    if additions:
                        draft = deepcopy(value.draft)
                        self._bump(session, value, value.working_version)
                        value.draft = draft
                        self._record(session, value, "source_imported", actor_name, stage=stage, proposed_messages=additions)
                        counts["updated_cases"] += 1
            response = self._feed(session)
            response["import"] = counts
            return response

    def _normalize(self, session: Session, value: Case, document: dict[str, Any]) -> dict[str, Any]:
        try:
            draft = CaseDraft.model_validate(document).model_dump()
        except ValidationError as exc:
            raise WorkflowError(422, "invalid_case_draft", "Перевірте структуру чернетки розбору.") from exc
        draft["event_at"] = _source_stamp(draft["event_at"] or None)
        allowed_messages = {link.message_id for link in self._links(session, value)}
        known_claims = {item["id"] for item in value.draft["claims"]}
        known_evidence = {item["id"]: item["message_id"] for item in value.draft["evidence"]}
        for history in session.scalars(select(CaseHistory).where(CaseHistory.case_id == value.id)).all():
            known_claims.update(item["id"] for item in history.draft["claims"])
            known_evidence.update((item["id"], item["message_id"]) for item in history.draft["evidence"])
        assigned_evidence = {}
        seen_evidence = set()
        for evidence in draft["evidence"]:
            old_id = evidence["id"]
            if old_id in seen_evidence:
                raise WorkflowError(422, "duplicate_evidence_id", "Підстава повторюється в чернетці.")
            seen_evidence.add(old_id)
            if re.fullmatch(r"new_evidence_[A-Za-z0-9_-]{1,90}", old_id):
                evidence["id"] = _id("ev_")
            elif old_id not in known_evidence or known_evidence[old_id] != evidence["message_id"]:
                raise WorkflowError(422, "unknown_evidence_id", "Підстава не належить до цього розбору або посилається на інший вихідний матеріал.")
            assigned_evidence[old_id] = evidence["id"]
            if evidence["message_id"] not in allowed_messages:
                raise WorkflowError(422, "unlinked_evidence", "Підстава має стосуватися матеріалу, пов’язаного з цим розбором.")
        seen_claims = set()
        for claim in draft["claims"]:
            old_id = claim["id"]
            if old_id in seen_claims:
                raise WorkflowError(422, "duplicate_claim_id", "Редакційне твердження повторюється в чернетці.")
            seen_claims.add(old_id)
            if re.fullmatch(r"new_claim_[A-Za-z0-9_-]{1,90}", old_id):
                claim["id"] = _id("cc_")
            elif old_id not in known_claims:
                raise WorkflowError(422, "unknown_case_claim", "Редакційне твердження не належить до цього розбору.")
            if len(claim["source_claim_ids"]) != len(set(claim["source_claim_ids"])):
                raise WorkflowError(422, "duplicate_source_reference", "Вихідне твердження не можна враховувати двічі в одному пункті.")
            for source_id in claim["source_claim_ids"]:
                source = session.get(Claim, source_id)
                if source is None or source.message_id not in allowed_messages:
                    raise WorkflowError(422, "unlinked_source_claim", "Вихідне твердження має стосуватися матеріалу цього розбору.")
            seen_links = set()
            for link in claim["evidence_links"]:
                evidence_id = assigned_evidence.get(link["evidence_id"])
                if evidence_id is None:
                    raise WorkflowError(422, "unknown_evidence_reference", "Посилання веде на підставу, якої немає в розборі.")
                if evidence_id in seen_links:
                    raise WorkflowError(422, "duplicate_evidence_reference", "Зв’язок з однією підставою не можна враховувати двічі в твердженні.")
                seen_links.add(evidence_id)
                link["evidence_id"] = evidence_id
        return draft

    def save_draft(self, case_id: str, *, expected_version: int, document: dict[str, Any], actor: Any) -> dict[str, Any]:
        actor_name = _editor_name(actor)
        with self.workflow._transaction() as session:
            value = self._case(session, case_id)
            draft = self._normalize(session, value, document)
            self._bump(session, value, expected_version)
            value.draft, value.title = draft, draft["title"]
            self._record(session, value, "draft_saved", actor_name)
            return self._document(session, value)

    def _validate_approval(self, session: Session, value: Case, draft: dict[str, Any]) -> None:
        if not draft["summary"]:
            raise WorkflowError(422, "summary_required", "Перед затвердженням заповніть редакційний підсумок.")
        if not draft["claims"]:
            raise WorkflowError(422, "claim_required", "Розбір має містити хоча б одне окреме твердження.")
        links = {item.message_id: item for item in self._links(session, value)}
        evidence = {item["id"]: item for item in draft["evidence"]}
        for claim in draft["claims"]:
            if not claim["explanation"]:
                raise WorkflowError(422, "claim_explanation_required", "Поясніть редакційний висновок щодо кожного твердження.")
            if not claim["source_claim_ids"] and not claim["evidence_links"]:
                raise WorkflowError(422, "claim_references_required", "Додайте до твердження перевірювані посилання на джерела або матеріали перевірки.")
            if claim["verdict"] in {"unverified", "unsupported", "insufficient"} and not (claim["limitations"] or claim["next_step"]):
                raise WorkflowError(422, "claim_limits_required", "Якщо твердження ще не перевірено або даних замало, укажіть обмеження чи наступний крок.")
            for source_id in claim["source_claim_ids"]:
                source = session.get(Claim, source_id)
                if source is None or source.message_id not in links or links[source.message_id].status != "confirmed":
                    raise WorkflowError(422, "link_unconfirmed", "Підтвердьте тип зв’язку кожного використаного повідомлення джерела.")
            required_relation = {"supported": "supports", "refuted": "contradicts"}.get(claim["verdict"])
            if required_relation and not any(item["relation"] == required_relation and item["explanation"] for item in claim["evidence_links"]):
                raise WorkflowError(422, "verdict_evidence_required", "Щоб підтвердити або спростувати твердження, додайте відповідну підставу й поясніть, що саме вона доводить.")
            for evidence_link in claim["evidence_links"]:
                item = evidence[evidence_link["evidence_id"]]
                if links[item["message_id"]].status != "confirmed":
                    raise WorkflowError(422, "evidence_link_unconfirmed", "Підтвердьте зв’язок матеріалу, який використано як підставу.")
                if not item["summary"] or not item["locator"]:
                    raise WorkflowError(422, "evidence_description_required", "Додайте дозволений до показу опис підстави й укажіть фрагмент.")
                if evidence_link["relation"] in {"supports", "contradicts"} and not evidence_link["explanation"]:
                    raise WorkflowError(422, "evidence_scope_required", "Поясніть, яку частину твердження підтверджує або спростовує підстава.")
                for check in item["checks"].values():
                    if check["status"] == "confirmed" and not check["note"]:
                        raise WorkflowError(422, "check_basis_required", "Поясніть, на чому ґрунтується підтвердження походження, місця, часу або цілісності матеріалу.")

    @staticmethod
    def _reporting_role(message: Message, source_id: str | None = None) -> str:
        metadata = message.source_metadata or {}
        roles = metadata.get("claim_reporting_roles") or {}
        role = roles.get(source_id) if source_id and isinstance(roles, dict) else metadata.get("reporting_role") if not source_id else None
        return role if isinstance(role, str) and role in {"assertion", "reprint", "translation", "citation", "correction"} else "unknown"

    @staticmethod
    def _projection(session: Session, value: Case, draft: dict[str, Any], actor: str, approved_at: str) -> dict[str, Any]:
        visible = {key: deepcopy(draft[key]) for key in ("title", "summary", "location", "event_at", "context_limitations", "unknowns", "delivery_class")}
        visible.update({"id": value.id, "revision": value.working_version, "origin_stream": value.origin_stream,
                        "synthetic": value.synthetic, "approved_at": approved_at, "approved_by": actor, "claims": []})
        evidence = {item["id"]: item for item in draft["evidence"]}
        links = {item.message_id: item for item in session.scalars(select(CaseLink).where(CaseLink.case_id == value.id)).all()}
        message_ids, chains = set(), set()
        message_claim_texts: dict[str, list[str]] = {}
        message_chains: dict[str, set[str]] = {}
        approved_evidence_summaries: dict[str, list[str]] = {}
        for claim in draft["claims"]:
            item = {key: deepcopy(claim[key]) for key in ("id", "text", "verdict", "explanation", "limitations", "next_step")}
            attributions, seen_attributions = [], set()
            for source_id in claim["source_claim_ids"]:
                source = session.get(Claim, source_id)
                message = session.get(Message, source.message_id)
                message_ids.add(message.id)
                if source.chain_id:
                    chains.add(source.chain_id)
                    message_chains.setdefault(message.id, set()).add(source.chain_id)
                message_claim_texts.setdefault(message.id, []).append(claim["text"])
                reviewed_role = source.attributes.get("reporting_role") if (
                    source.attributes.get("derived_origin") == "ai_review" and source.attributes.get("reviewed_by")
                ) else None
                if reviewed_role not in {"assertion", "reprint", "translation", "citation", "correction", "unknown"}:
                    reviewed_role = None
                attribution = {"source_name": message.source_name, "stream": message.stream,
                               "published_at": message.published_at, "chain_id": source.chain_id,
                               "reporting_role": reviewed_role or CaseworkStore._reporting_role(message, source.id),
                               "material_relation": links[message.id].kind}
                fingerprint = _digest(attribution)
                if fingerprint not in seen_attributions:
                    seen_attributions.add(fingerprint)
                    attributions.append(attribution)
            item["attributions"] = attributions
            item["evidence_summaries"] = []
            for link in claim["evidence_links"]:
                entry = evidence[link["evidence_id"]]
                message = session.get(Message, entry["message_id"])
                message_ids.add(message.id)
                approved_evidence_summaries.setdefault(message.id, []).append(entry["summary"])
                item["evidence_summaries"].append({
                    "id": entry["id"], "relation": link["relation"], "summary": entry["summary"],
                    "limitations": entry["limitations"], "source_name": message.source_name,
                    "stream": message.stream, "published_at": message.published_at,
                    "locator": entry["locator"], "checks": deepcopy(entry["checks"]),
                    "explanation": link["explanation"],
                    "material_relation": links[message.id].kind,
                })
            visible["claims"].append(item)
        visible.update({"publication_count": len(message_ids), "chain_count": len(chains)})
        visible["timeline"] = []
        for message in sorted((session.get(Message, message_id) for message_id in message_ids), key=lambda row: (row.published_at, row.id)):
            summaries = approved_evidence_summaries.get(message.id)
            if summaries:
                summary = " ".join(dict.fromkeys(summaries))
            else:
                # Only already approved editorial propositions are reused.
                # Neither raw text nor a private source claim is copied.
                summary = "Твердження на перевірці: " + " ".join(dict.fromkeys(message_claim_texts.get(message.id, [])))
            visible["timeline"].append({
                "id": _id("tl_"), "source_name": message.source_name, "stream": message.stream,
                "published_at": message.published_at, "received_at": message.received_at, "event_at": message.event_at,
                "relation_type": CaseworkStore._reporting_role(message), "material_relation": links[message.id].kind,
                "chain_ids": sorted(message_chains.get(message.id, set())), "summary": summary,
            })
        return visible

    def approve(self, case_id: str, *, expected_version: int, actor: Any) -> dict[str, Any]:
        actor_name = _editor_name(actor)
        with self.workflow._transaction() as session:
            value = self._case(session, case_id)
            draft = self._normalize(session, value, value.draft)
            self._validate_approval(session, value, draft)
            self._bump(session, value, expected_version, invalidate=False)
            moment = _stamp()
            session.add(CaseSnapshot(case_id=value.id, revision=value.working_version, approved_at=moment,
                                     approved_by=actor_name, payload=self._projection(session, value, draft, actor_name, moment)))
            value.approved_version, value.draft_status = value.working_version, "approved"
            self._record(session, value, "approved", actor_name, snapshot_revision=value.approved_version)
            return self._document(session, value)

    def publish(self, case_id: str, *, expected_version: int, idempotency_key: str, actor: Any) -> dict[str, Any]:
        actor_name = _editor_name(actor)
        if not idempotency_key.strip() or len(idempotency_key) > 128:
            raise WorkflowError(422, "idempotency_key_required", "Для публікації потрібен ключ запиту, який захищає від повторного виконання.")
        with self.workflow._transaction() as session:
            value = self._case(session, case_id)
            command = session.get(PublishCommand, (case_id, idempotency_key))
            if command is not None:
                if command.expected_version != expected_version:
                    raise WorkflowError(409, "idempotency_conflict", "Цей ключ уже використано для іншої версії запиту.")
                return self._document(session, value)
            if value.approved_version is None or value.draft_status != "approved":
                raise WorkflowError(422, "approval_required", "Спочатку затвердьте поточну редакційну версію розбору.")
            snapshot = session.get(CaseSnapshot, (case_id, value.approved_version))
            if snapshot is None:
                raise WorkflowError(409, "approval_unavailable", "Затверджена версія недоступна.")
            if value.published_version == snapshot.revision and value.publication_status == "published":
                if expected_version != value.working_version:
                    raise WorkflowError(409, "version_conflict", "Розбір змінився. Завантажте поточну версію.", current_version=value.working_version)
                session.add(PublishCommand(case_id=case_id, key=idempotency_key, expected_version=expected_version,
                                           snapshot_revision=snapshot.revision, actor=actor_name, created_at=_stamp()))
                return self._document(session, value)
            if session.get(CasePublication, (case_id, snapshot.revision)) is not None:
                raise WorkflowError(409, "snapshot_already_used", "Щоб знову надати доступ до відкликаної версії, потрібне нове затвердження.")
            self._bump(session, value, expected_version, invalidate=False)
            moment, delivery = _stamp(), snapshot.payload["delivery_class"]
            for previous in session.scalars(select(CasePublication).where(CasePublication.case_id == case_id)).all():
                if previous.status == "published":
                    previous.status = "superseded"
                if delivery != "PERSONAL_SUMMARY" and previous.delivery_class == "PERSONAL_SUMMARY":
                    previous.status, previous.withdrawn_at = "withdrawn", moment
                    previous.withdrawal_reason = "Рівень доступу обмежено. Попередній доступ із особистих пристроїв закрито."
            session.add(CasePublication(case_id=case_id, revision=snapshot.revision, status="published", delivery_class=delivery,
                                       published_at=moment, published_by=actor_name))
            session.add(PublishCommand(case_id=case_id, key=idempotency_key, expected_version=expected_version,
                                       snapshot_revision=snapshot.revision, actor=actor_name, created_at=moment))
            value.published_version, value.publication_status = snapshot.revision, "published"
            self._record(session, value, "published", actor_name, snapshot_revision=snapshot.revision, delivery_class=delivery)
            return self._document(session, value)

    def revoke(self, case_id: str, *, expected_version: int, reason: str, actor: Any) -> dict[str, Any]:
        actor_name = _editor_name(actor)
        if not reason.strip():
            raise WorkflowError(422, "reason_required", "Укажіть причину відкликання.")
        with self.workflow._transaction() as session:
            value = self._case(session, case_id)
            if value.publication_status != "published" or value.published_version is None:
                raise WorkflowError(409, "publication_unavailable", "Немає чинної публікації, яку можна відкликати.")
            self._bump(session, value, expected_version)
            publication = session.get(CasePublication, (case_id, value.published_version))
            assert publication is not None
            publication.status, publication.withdrawn_at = "withdrawn", _stamp()
            publication.withdrawal_reason = reason.strip()
            value.publication_status = "withdrawn"
            self._record(session, value, "withdrawn", actor_name, reason=reason.strip(), snapshot_revision=value.published_version)
            return self._document(session, value)

    @staticmethod
    def _public(snapshot: CaseSnapshot, publication: CasePublication) -> dict[str, Any]:
        """Positive projection even though the persisted snapshot is already safe."""
        payload = snapshot.payload
        result = {key: deepcopy(payload[key]) for key in (
            "id", "revision", "title", "summary", "origin_stream", "location", "event_at", "context_limitations", "unknowns",
            "delivery_class", "synthetic", "approved_at", "approved_by", "publication_count", "chain_count",
        )}
        result["published_at"] = publication.published_at
        result["claims"] = []
        for claim in payload["claims"]:
            visible = {key: deepcopy(claim[key]) for key in ("id", "text", "verdict", "explanation", "limitations", "next_step")}
            visible["attributions"] = []
            for item in claim["attributions"]:
                attribution = {key: deepcopy(item[key]) for key in ("source_name", "stream", "published_at", "chain_id")}
                attribution["reporting_role"] = item.get("reporting_role", "unknown")
                attribution["material_relation"] = item.get("material_relation", "unknown")
                visible["attributions"].append(attribution)
            visible["evidence_summaries"] = []
            for item in claim["evidence_summaries"]:
                evidence = {key: deepcopy(item[key]) for key in (
                    "id", "relation", "summary", "limitations", "source_name", "stream", "published_at", "locator", "explanation",
                )}
                evidence["checks"] = {name: {key: deepcopy(item["checks"][name][key]) for key in ("status", "note")}
                                      for name in ("origin", "location", "time", "integrity")}
                evidence["material_relation"] = item.get("material_relation", "unknown")
                visible["evidence_summaries"].append(evidence)
            result["claims"].append(visible)
        result["timeline"] = [{key: deepcopy(entry[key]) for key in (
            "id", "source_name", "stream", "published_at", "received_at", "event_at", "relation_type", "material_relation", "chain_ids", "summary",
        )} for entry in payload.get("timeline", [])]
        return result

    def current_public_case(self, session: Session, case_id: str) -> dict[str, Any]:
        """Use in the caller's existing transaction; never read mutable drafts."""
        value = session.get(Case, case_id)
        if value is None or value.published_version is None:
            raise WorkflowError(404, "case_unavailable", "Опублікований розбір недоступний.")
        if value.publication_status == "withdrawn":
            raise WorkflowError(410, "case_withdrawn", "Редакція відкликала розбір.")
        publication = session.get(CasePublication, (case_id, value.published_version))
        snapshot = session.get(CaseSnapshot, (case_id, value.published_version))
        if publication is None or snapshot is None or publication.status != "published":
            raise WorkflowError(404, "case_unavailable", "Опублікований розбір недоступний.")
        if publication.delivery_class != "PERSONAL_SUMMARY" or snapshot.payload["delivery_class"] != "PERSONAL_SUMMARY":
            raise WorkflowError(403, "delivery_restricted", "Цей розбір недоступний в інтерфейсі для особистих пристроїв.")
        return self._public(snapshot, publication)

    def public_cases(self) -> dict[str, Any]:
        with self.workflow._transaction() as session:
            items = []
            for value in session.scalars(select(Case).where(Case.publication_status == "published").order_by(Case.updated_at.desc(), Case.id)).all():
                try:
                    items.append(self.current_public_case(session, value.id))
                except WorkflowError as error:
                    if error.status_code not in {403, 404, 410}:
                        raise
            return {"items": items, "synthetic": self.workflow.demo_mode}

    def public_case(self, case_id: str) -> dict[str, Any]:
        with self.workflow._transaction() as session:
            result = self.current_public_case(session, case_id)
            return {"case": result, "lease": self.workflow._lease(result["revision"])}

    def renew_lease(self, case_id: str, revision: int) -> dict[str, Any]:
        with self.workflow._transaction() as session:
            result = self.current_public_case(session, case_id)
            if revision != result["revision"]:
                raise WorkflowError(409, "case_replaced", "Опубліковано нову версію розбору. Завантажте її знову.", latest_revision=result["revision"])
            return {"lease": self.workflow._lease(result["revision"])}
