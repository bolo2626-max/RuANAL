"""Persistent asynchronous preparation and explicit, versioned human acceptance.

No provider request runs while the shared SQLAlchemy transaction or database
lock is held. A completed plan is private, not an approved/public case. Only a
separate apply command can transfer explicitly reviewed proposals to a draft.
"""

from __future__ import annotations

from concurrent.futures import Future, ThreadPoolExecutor
from copy import deepcopy
from threading import RLock
from typing import Any
from uuid import uuid4

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..casework.models import Case, CaseHistory, CaseLink
from ..casework.schemas import CaseDraft
from ..casework.store import CaseworkStore
from ..workflow.models import Claim, Message
from ..workflow.store import WorkflowError, WorkflowStore, _digest, _editor_name, _stamp
from .models import AnalysisJob
from .schemas import AnalysisPlan, ClaimEdit


_ACTIVE = {"queued", "running"}
_METADATA_FIELDS = (
    "mode", "model", "resolved_model", "configuration_digest", "prompt_version", "embedding_model", "corpus_count", "searched_count",
    "selected_count", "truncated_message_ids", "retrieval_method",
)
_SOURCE_METADATA_FIELDS = (
    "declared_media_ids", "referenced_message_ids", "narrative_tags", "reporting_role",
    "claim_reporting_roles", "evidence_kind", "evidence_summary", "evidence_limitations",
    "media_identity_verified", "source_version",
)


def _id(prefix: str) -> str:
    return prefix + uuid4().hex


class AiReviewStore:
    """One background worker for the single-process pilot server.

    Jobs/results survive restarts. An interrupted external request is reported
    as interrupted rather than silently repeated (and potentially billed twice).
    """

    def __init__(self, workflow: WorkflowStore, casework: CaseworkStore, engine: Any):
        self.workflow, self.casework, self.engine = workflow, casework, engine
        self._closed = False
        self._guard = RLock()
        self._futures: dict[str, Future] = {}
        with self.workflow._transaction() as session:
            for job in session.scalars(select(AnalysisJob).where(AnalysisJob.status.in_(_ACTIVE))).all():
                self._finish_error(job, "failed", "interrupted", "Подготовка была прервана перезапуском. Запустите новую задачу явно.")
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="ruanal-ai-review")

    def close(self) -> None:
        with self._guard:
            if self._closed:
                return
            self._closed = True
            owned_jobs = list(self._futures)
        with self.workflow._transaction() as session:
            for job_id in owned_jobs:
                job = session.get(AnalysisJob, job_id)
                if job is not None and job.status in _ACTIVE:
                    self._finish_error(job, "failed", "interrupted", "Подготовка остановлена вместе с сервером. Запустите новую задачу явно.")
        # Provider timeouts bound a running call; no DB transaction is held here.
        self._executor.shutdown(wait=True, cancel_futures=True)

    def status(self) -> dict[str, Any]:
        source = self.engine.status()
        result = {
            "mode": str(source.get("mode", "disabled"))[:64],
            "available": bool(source.get("available", False)) and not self._closed,
            "live_model_connected": bool(source.get("live_model_connected", False)),
            "label": str(source.get("label", "AI-подготовка"))[:500],
            "reason": str(source.get("reason", ""))[:1000],
        }
        if source.get("model") is not None:
            result["model"] = str(source["model"])[:200]
        return result

    @staticmethod
    def _finish_error(job: AnalysisJob, status: str, code: str, message: str) -> None:
        job.status = status
        job.error = {"code": code, "message": message}
        job.finished_at = _stamp()
        job.progress = {"stage": status, "message": message}

    @staticmethod
    def _job(session: Session, job_id: str) -> AnalysisJob:
        job = session.get(AnalysisJob, job_id)
        if job is None:
            raise WorkflowError(404, "analysis_not_found", "Задача подготовки не найдена.")
        return job

    @staticmethod
    def _catalog_digest(session: Session, synthetic: bool) -> str:
        rows = session.execute(select(Message.id, Message.fingerprint).where(Message.synthetic == synthetic).order_by(Message.id)).all()
        return _digest([[row.id, row.fingerprint] for row in rows])

    def _source_document(self, session: Session, message: Message) -> dict[str, Any]:
        raw = self.workflow._raw_document(session, message)
        # Raw content itself is intentionally sent only when the configured
        # provider permits source processing. Closed media paths/URLs and
        # arbitrary connector metadata are never added to the model envelope.
        fields = ("id", "stream", "source_name", "published_at", "received_at", "event_at",
                  "location", "event_type", "raw_text", "synthetic", "claims")
        result = {key: deepcopy(raw[key]) for key in fields}
        result["fingerprint"] = message.fingerprint
        metadata = message.source_metadata or {}
        collector_metadata = metadata.get("collector_metadata")
        allowed_metadata = {key: deepcopy(collector_metadata[key]) for key in _SOURCE_METADATA_FIELDS
                            if isinstance(collector_metadata, dict) and key in collector_metadata}
        allowed_metadata.update({key: deepcopy(metadata[key]) for key in _SOURCE_METADATA_FIELDS if key in metadata})
        result["source_metadata"] = allowed_metadata
        result["provenance"] = [
            {key: deepcopy(entry[key]) for key in ("kind", "message_id", "claim_id") if key in entry}
            for entry in message.provenance or [] if isinstance(entry, dict)
        ]
        return result

    @staticmethod
    def _label(document: dict[str, Any]) -> dict[str, Any]:
        role = (document.get("source_metadata") or {}).get("reporting_role")
        if not isinstance(role, str) or role not in {"assertion", "reprint", "translation", "citation", "correction"}:
            role = "unknown"
        return {key: document[key] for key in ("id", "stream", "source_name", "published_at")} | {"reporting_role": role}

    def _manifest(self, session: Session, value: Case, corpus: list[dict[str, Any]]) -> dict[str, Any]:
        return {
            "catalog_digest": self._catalog_digest(session, value.synthetic),
            "seed_message_id": value.seed_message_id,
            "messages": {item["id"]: {"fingerprint": item["fingerprint"], "content_digest": _digest(item),
                                      "label": self._label(item)} for item in corpus},
        }

    def _freshness(self, session: Session, job: AnalysisJob, value: Case) -> tuple[bool, str]:
        if value.working_version != job.base_version:
            return False, "Разбор изменился после запуска. Подготовьте предложения для текущей версии."
        if value.synthetic != job.synthetic or value.seed_message_id != job.source_manifest.get("seed_message_id"):
            return False, "Класс или исходная публикация разбора изменились. Старый результат неприменим."
        if self._catalog_digest(session, job.synthetic) != job.source_manifest.get("catalog_digest"):
            return False, "В потоке появились новые наблюдения или изменились версии источников. Повторите анализ."
        for message_id, expected in job.source_manifest.get("messages", {}).items():
            message = session.get(Message, message_id)
            if message is None or message.synthetic != job.synthetic or message.fingerprint != expected["fingerprint"]:
                return False, "Исходное наблюдение больше не совпадает с версией, использованной для анализа."
            if _digest(self._source_document(session, message)) != expected["content_digest"]:
                return False, "Содержание или извлечённые утверждения источника изменились. Повторите анализ."
        return True, ""

    @staticmethod
    def _document(job: AnalysisJob) -> dict[str, Any]:
        return {
            "id": job.id, "case_id": job.case_id, "status": job.status, "base_version": job.base_version,
            "requested_by": job.requested_by, "synthetic": job.synthetic,
            "created_at": job.created_at, "started_at": job.started_at, "finished_at": job.finished_at,
            "applied_at": job.applied_at, "applied_version": job.applied_version,
            "progress": deepcopy(job.progress), "metadata": deepcopy(job.metadata_json),
            "error": deepcopy(job.error), "result": deepcopy(job.result),
            "messages": [deepcopy(entry["label"]) for entry in job.source_manifest.get("messages", {}).values()],
        }

    def _refresh_status(self, session: Session, job: AnalysisJob) -> None:
        if job.status not in {"queued", "running", "succeeded"}:
            return
        value = self.casework._case(session, job.case_id)
        fresh, reason = self._freshness(session, job, value)
        if not fresh:
            self._finish_error(job, "stale", "analysis_stale", reason)

    def latest(self, case_id: str, actor: Any) -> dict[str, Any]:
        _editor_name(actor)
        with self.workflow._transaction() as session:
            self.casework._case(session, case_id)
            job = session.scalar(select(AnalysisJob).where(AnalysisJob.case_id == case_id)
                                 .order_by(AnalysisJob.created_at.desc(), AnalysisJob.id.desc()).limit(1))
            if job is not None:
                self._refresh_status(session, job)
            return {"job": self._document(job) if job else None}

    def get_job(self, job_id: str, actor: Any) -> dict[str, Any]:
        _editor_name(actor)
        with self.workflow._transaction() as session:
            job = self._job(session, job_id)
            self._refresh_status(session, job)
            return {"job": self._document(job)}

    def enqueue(self, case_id: str, *, expected_version: int, idempotency_key: str, actor: Any) -> dict[str, Any]:
        actor_name = _editor_name(actor)
        if not idempotency_key.strip() or len(idempotency_key) > 128:
            raise WorkflowError(422, "idempotency_key_required", "Для фоновой подготовки нужен ключ повторяемого запроса.")
        request_hash = _digest({"case_id": case_id, "expected_version": expected_version})
        capability = self.status()
        with self.workflow._transaction() as session:
            value = self.casework._case(session, case_id)
            existing = session.scalar(select(AnalysisJob).where(
                AnalysisJob.case_id == case_id, AnalysisJob.requested_by == actor_name,
                AnalysisJob.idempotency_key == idempotency_key,
            ))
            if existing is not None:
                if existing.request_hash != request_hash:
                    raise WorkflowError(409, "idempotency_conflict", "Ключ использован для другой версии запроса.")
                self._refresh_status(session, existing)
                return {"job": self._document(existing)}
            if expected_version != value.working_version:
                raise WorkflowError(409, "version_conflict", "Разбор изменился. Обновите его перед запуском анализа.", current_version=value.working_version)
            if not capability["available"] or capability["mode"] == "disabled":
                raise WorkflowError(503, "ai_unavailable", capability["reason"] or "AI-подготовка не настроена или недоступна.")
            if capability["mode"] == "demo" and (not self.workflow.demo_mode or not value.synthetic):
                raise WorkflowError(403, "demo_source_restricted", "Демонстрационная подготовка допускает только явно учебные материалы.")
            active_jobs = list(session.scalars(select(AnalysisJob).where(AnalysisJob.status.in_(_ACTIVE))).all())
            for active in active_jobs:
                self._refresh_status(session, active)
            active_jobs = [active for active in active_jobs if active.status in _ACTIVE]
            existing_active = next((active for active in active_jobs if active.case_id == case_id and active.base_version == expected_version), None)
            if existing_active is not None:
                raise WorkflowError(409, "analysis_in_progress", "Для этой версии разбора уже выполняется подготовка. Откройте текущую задачу.", job_id=existing_active.id)
            if len(active_jobs) >= 4:
                raise WorkflowError(429, "analysis_queue_full", "Очередь подготовки заполнена. Дождитесь завершения текущих задач.")
            corpus = [self._source_document(session, message) for message in
                      session.scalars(select(Message).where(Message.synthetic == value.synthetic).order_by(Message.id)).all()]
            if not corpus or value.seed_message_id not in {item["id"] for item in corpus}:
                raise WorkflowError(422, "analysis_source_missing", "Исходная публикация не входит в разрешённый корпус.")
            metadata = {"mode": capability["mode"], "model": capability.get("model"), "corpus_count": len(corpus),
                        "searched_count": 0, "selected_count": 0, "truncated_message_ids": [], "retrieval_method": "pending"}
            job = AnalysisJob(id=_id("ai_job_"), case_id=case_id, requested_by=actor_name,
                              idempotency_key=idempotency_key, request_hash=request_hash, base_version=expected_version,
                              synthetic=value.synthetic, status="queued", progress={"stage": "queued", "message": "Ожидает фоновой подготовки."},
                              source_manifest=self._manifest(session, value, corpus), corpus_ids=[item["id"] for item in corpus],
                              metadata_json=metadata, created_at=_stamp())
            session.add(job)
            session.flush()
            response = {"job": self._document(job)}
            job_id = job.id
        # Submit only after commit. The provider cannot observe a half-created
        # job and its network work never retains a SQLAlchemy session.
        with self._guard:
            if self._closed:
                self._fail_job(job_id, "interrupted", "Сервер завершает работу. Запустите подготовку после перезапуска.")
                return self.get_job(job_id, actor)
            future = self._executor.submit(self._run, job_id)
            self._futures[job_id] = future
            future.add_done_callback(lambda _future, key=job_id: self._forget(key))
        return response

    def _forget(self, job_id: str) -> None:
        with self._guard:
            self._futures.pop(job_id, None)

    def _fail_job(self, job_id: str, code: str, message: str) -> None:
        with self.workflow._transaction() as session:
            job = session.get(AnalysisJob, job_id)
            if job is not None and job.status in _ACTIVE:
                self._finish_error(job, "failed", code, message)

    def _progress(self, job_id: str, stage: Any, message: str | None = None, **_extra: Any) -> None:
        if self._closed:
            return
        if isinstance(stage, dict):
            message = str(stage.get("message", "Подготовка продолжается."))
            stage = stage.get("stage", "analyzing")
        with self.workflow._transaction() as session:
            job = session.get(AnalysisJob, job_id)
            if job is not None and job.status == "running":
                job.progress = {"stage": str(stage)[:80], "message": str(message or "Подготовка продолжается.")[:1000]}

    @staticmethod
    def _quote_valid(quote: dict[str, Any], by_id: dict[str, dict[str, Any]]) -> bool:
        source = by_id.get(quote["message_id"])
        if source is None:
            return False
        text = source["raw_text"]
        return 0 <= quote["start"] < quote["end"] <= len(text) and text[quote["start"]:quote["end"]] == quote["text"]

    def _validate_plan(self, raw_plan: Any, corpus: list[dict[str, Any]], seed_id: str,
                       links: list[dict[str, Any]], metadata: dict[str, Any]) -> dict[str, Any]:
        try:
            plan = AnalysisPlan.model_validate(raw_plan.model_dump() if hasattr(raw_plan, "model_dump") else raw_plan).model_dump()
        except ValidationError as exc:
            raise WorkflowError(422, "invalid_analysis_plan", "Модель вернула результат вне согласованной структуры.") from exc
        by_id = {item["id"]: item for item in corpus}
        by_link = {item["message_id"]: item for item in links}
        candidate_ids = set()
        for candidate in plan["candidates"]:
            message_id = candidate["message_id"]
            if message_id not in by_id or message_id in candidate_ids:
                raise WorkflowError(422, "invalid_analysis_source", "Результат содержит неизвестную или повторную публикацию.")
            candidate_ids.add(message_id)
            for quote in candidate["quotes"]:
                if quote["message_id"] != message_id or not self._quote_valid(quote, by_id):
                    raise WorkflowError(422, "invalid_analysis_quote", "Фрагмент модели не совпадает с точным текстом исходной публикации.")
        if seed_id not in candidate_ids:
            seed = by_id[seed_id]
            text = seed["raw_text"][: min(240, len(seed["raw_text"]))]
            plan["candidates"].insert(0, {"message_id": seed_id, "kind": by_link.get(seed_id, {}).get("kind", "about_event"),
                                         "relevance": "high", "reason": "Исходная публикация выбранного разбора; связь и содержание требуют решения редактора.",
                                         "signals": ["Точка входа не определяет вердикт."],
                                         "quotes": [{"message_id": seed_id, "start": 0, "end": len(text), "text": text}]})
            candidate_ids.add(seed_id)
        for proposal in plan["claims"]:
            for quote in [*proposal["sources"], *proposal["evidence"]]:
                if not self._quote_valid(quote, by_id):
                    raise WorkflowError(422, "invalid_analysis_quote", "Цитата тезиса не совпадает с точным фрагментом известного источника.")
                if quote["message_id"] not in candidate_ids:
                    previous = by_link.get(quote["message_id"])
                    if previous is None or previous["status"] != "confirmed":
                        raise WorkflowError(422, "unclassified_analysis_source", "Для использованного источника отсутствует предложение типа связи.")
                    plan["candidates"].append({"message_id": quote["message_id"], "kind": previous["kind"], "relevance": "medium",
                                               "reason": "Материал уже связан с разбором отдельным решением редактора.", "signals": [], "quotes": []})
                    candidate_ids.add(quote["message_id"])
            proposal["id"] = _id("ap_")
        if plan["metadata"]["mode"] not in {"unknown", metadata["mode"]}:
            raise WorkflowError(422, "analysis_mode_changed", "Провайдер подменил режим подготовки. Результат не принят.")
        plan["metadata"]["mode"] = metadata["mode"]
        plan["metadata"]["corpus_count"] = len(corpus)
        if not set(plan["metadata"]["truncated_message_ids"]).issubset(by_id):
            raise WorkflowError(422, "invalid_analysis_source", "Метаданные охвата содержат неизвестные источники.")
        for field in ("searched_count", "selected_count"):
            if plan["metadata"][field] > len(corpus):
                raise WorkflowError(422, "invalid_analysis_coverage", "Метаданные охвата не соответствуют известному корпусу.")
        for candidate in plan["candidates"]:
            previous = by_link.get(candidate["message_id"])
            candidate["existing_status"] = previous["status"] if previous else None
            candidate["existing_kind"] = previous["kind"] if previous else None
            candidate["batch_eligible"] = candidate["kind"] == "about_event" and (
                previous is None or previous["kind"] == "about_event" and previous["status"] in {"pending", "confirmed"}
            )
        return plan

    def _run(self, job_id: str) -> None:
        try:
            with self.workflow._transaction() as session:
                job = session.get(AnalysisJob, job_id)
                if job is None or job.status != "queued" or self._closed:
                    return
                value = self.casework._case(session, job.case_id)
                fresh, reason = self._freshness(session, job, value)
                if not fresh:
                    self._finish_error(job, "stale", "analysis_stale", reason)
                    return
                corpus = [self._source_document(session, session.get(Message, message_id)) for message_id in job.corpus_ids]
                seed = next(item for item in corpus if item["id"] == value.seed_message_id)
                links = [self.casework._link_document(item) for item in self.casework._links(session, value)]
                metadata = deepcopy(job.metadata_json)
                job.status, job.started_at = "running", _stamp()
                job.progress = {"stage": "analyzing", "message": "Готовим учебные предложения по сценарию; рабочая модель не используется."
                                if metadata["mode"] == "demo" else "Модель готовит предложения. Это ещё не редакционные выводы."}
            raw_plan = self.engine.analyze(seed, corpus, lambda stage, message=None, **extra: self._progress(job_id, stage, message, **extra))
            plan = self._validate_plan(raw_plan, corpus, seed["id"], links, metadata)
            with self.workflow._transaction() as session:
                job = session.get(AnalysisJob, job_id)
                if job is None or job.status != "running" or self._closed:
                    return
                value = self.casework._case(session, job.case_id)
                fresh, reason = self._freshness(session, job, value)
                if not fresh:
                    self._finish_error(job, "stale", "analysis_stale", reason)
                    return
                job.status, job.result, job.finished_at = "succeeded", plan, _stamp()
                job.metadata_json = {key: deepcopy(plan["metadata"].get(key)) for key in _METADATA_FIELDS}
                job.progress = {"stage": "ready", "message": "Предложения готовы. Редактор выбирает материалы и проверенные тезисы."}
        except WorkflowError as error:
            self._fail_job(job_id, error.detail["code"], error.detail["message"])
        except Exception:
            # Never persist raw HTTP/provider exception bodies: they can contain
            # source text, request headers, private endpoint URLs or API keys.
            self._fail_job(job_id, "provider_failed", "Модель не завершила подготовку. Текущий разбор сохранён; можно явно запустить новую задачу.")

    @staticmethod
    def _normalized_text(text: str) -> str:
        return " ".join(text.casefold().split())

    def _known_chain(self, session: Session, message: Message, proposition: str) -> tuple[str | None, str]:
        # Reuse an existing origin chain only for an unambiguous exact editorial
        # proposition. The model cannot invent a chain or source independence.
        normalized = self._normalized_text(proposition)
        matches = [item for item in session.scalars(select(Claim).where(Claim.message_id == message.id)).all()
                   if not item.attributes.get("derived_origin") and self._normalized_text(item.text) == normalized and item.chain_id]
        for reference in message.provenance or []:
            if not isinstance(reference, dict) or reference.get("kind") not in {"reprint", "translation", "citation"}:
                continue
            claim_id = reference.get("claim_id")
            parent = session.get(Claim, claim_id) if isinstance(claim_id, str) else None
            if parent and parent.chain_id and self._normalized_text(parent.text) == normalized:
                matches.append(parent)
        chains = {item.chain_id for item in matches}
        if len(chains) == 1:
            return next(iter(chains)), "Сохранена явно известная цепочка происхождения соответствующего исходного тезиса; независимость не установлена."
        return None, "Происхождение данного тезиса между публикациями не установлено. Совпадение текста не означает независимость или общую цепочку."

    def _derived_source(self, session: Session, job: AnalysisJob, quote: dict[str, Any], proposition: str, actor: str) -> Claim:
        message = session.get(Message, quote["message_id"])
        assert message is not None
        identity = {"message_id": message.id, "fingerprint": message.fingerprint, "start": quote["start"], "end": quote["end"],
                    "proposition": self._normalized_text(proposition), "reporting_role": quote["reporting_role"]}
        source_id = "ai_src_" + _digest(identity)[:48]
        existing = session.get(Claim, source_id)
        if existing is not None:
            return existing
        chain_id, chain_basis = self._known_chain(session, message, proposition)
        source = Claim(
            id=source_id, message_id=message.id, question="Отдельный тезис, извлечённый из точного фрагмента источника",
            text=proposition, chain_id=chain_id, chain_basis=chain_basis,
            attributes={
                "derived_origin": "ai_review", "source_fingerprint": message.fingerprint,
                "quote_start": quote["start"], "quote_end": quote["end"], "quote_digest": _digest(quote["text"]),
                "reporting_role": quote["reporting_role"], "analysis_job_id": job.id,
                "reviewed_by": actor, "reviewed_at": _stamp(),
                "predicate": None, "value": None, "total": None,
            },
        )
        session.add(source)
        session.flush()
        return source

    @staticmethod
    def _protected_work(session: Session, value: Case) -> tuple[set[str], set[str], bool]:
        protected_claims, protected_evidence = set(), set()
        preserve_fields = False
        for revision in session.scalars(select(CaseHistory).where(CaseHistory.case_id == value.id)).all():
            if revision.action in {"draft_saved", "approved", "published", "analysis_applied"}:
                preserve_fields = True
                if revision.action == "analysis_applied":
                    protected_claims.update(revision.details.get("applied_claim_ids", []))
                else:
                    # A human save is protected conservatively, including
                    # retained unverified text and deliberately empty fields.
                    protected_claims.update(item["id"] for item in revision.draft.get("claims", []))
                    protected_evidence.update(item["id"] for item in revision.draft.get("evidence", []))
        for claim in value.draft["claims"]:
            if claim["verdict"] != "unverified" or claim["explanation"].strip():
                protected_claims.add(claim["id"])
            if claim["id"] in protected_claims:
                protected_evidence.update(item["evidence_id"] for item in claim["evidence_links"])
        return protected_claims, protected_evidence, preserve_fields

    def _claim_signature(self, session: Session, claim: dict[str, Any]) -> str:
        messages = {source.message_id for source_id in claim["source_claim_ids"] if (source := session.get(Claim, source_id)) is not None}
        return _digest({"text": self._normalized_text(claim["text"]), "messages": sorted(messages)})

    def _apply_in_session(self, session: Session, job: AnalysisJob, *, expected_version: int,
                          selected_message_ids: list[str], reviewed_claim_ids: list[str],
                          claim_edits: list[dict[str, Any]], actor: str) -> dict[str, Any]:
        value = self.casework._case(session, job.case_id)
        if len(selected_message_ids) != len(set(selected_message_ids)) or len(reviewed_claim_ids) != len(set(reviewed_claim_ids)):
            raise WorkflowError(422, "duplicate_analysis_selection", "Материал или тезис выбран дважды.")
        if not reviewed_claim_ids:
            raise WorkflowError(422, "reviewed_claim_required", "Выберите хотя бы один тезис, который редактор проверил и принимает в черновик.")
        edited_ids = [edit["id"] for edit in claim_edits]
        if len(edited_ids) != len(set(edited_ids)) or not set(edited_ids).issubset(reviewed_claim_ids):
            raise WorkflowError(422, "invalid_analysis_edits", "Править можно только уникальные тезисы, которые редактор отметил как проверенные.")
        apply_payload = {"expected_version": expected_version, "selected_message_ids": sorted(selected_message_ids),
                         "reviewed_claim_ids": sorted(reviewed_claim_ids)}
        if claim_edits:
            # Keep historical no-edit retries compatible; every actual human
            # change participates in the canonical, order-independent hash.
            apply_payload["claim_edits"] = sorted(claim_edits, key=lambda edit: edit["id"])
        apply_hash = _digest(apply_payload)
        if job.status == "applied":
            if job.apply_hash != apply_hash:
                raise WorkflowError(409, "analysis_already_applied", "Этот результат уже принят с другим набором решений. Подготовьте новый анализ.")
            return self.casework._document(session, value)
        if job.status == "stale":
            raise WorkflowError(409, "analysis_stale", "Источники или рабочая версия изменились. Старый результат неприменим.")
        if job.status != "succeeded" or not job.result:
            raise WorkflowError(409, "analysis_not_ready", "Дождитесь успешного завершения подготовки.")
        fresh, reason = self._freshness(session, job, value)
        if not fresh:
            raise WorkflowError(409, "analysis_stale", reason)
        if expected_version != value.working_version or expected_version != job.base_version:
            raise WorkflowError(409, "version_conflict", "Принимать предложения можно только для исходной рабочей версии задачи.", current_version=value.working_version)
        if job.metadata_json.get("mode") == "demo" and (not self.workflow.demo_mode or not value.synthetic):
            raise WorkflowError(403, "demo_source_restricted", "Учебный результат нельзя применять к рабочим материалам.")

        plan = job.result
        candidates_by_id = {item["message_id"]: item for item in plan["candidates"]}
        claims_by_id = {item["id"]: item for item in plan["claims"]}
        if not set(reviewed_claim_ids).issubset(claims_by_id):
            raise WorkflowError(422, "unknown_analysis_claim", "Выбранный тезис не принадлежит этой задаче подготовки.")
        if not set(selected_message_ids).issubset(candidates_by_id):
            raise WorkflowError(422, "unknown_analysis_candidate", "Материал не входит в предложения этой задачи.")
        links = {item.message_id: item for item in self.casework._links(session, value)}
        for message_id in selected_message_ids:
            candidate, previous = candidates_by_id[message_id], links.get(message_id)
            if candidate["kind"] != "about_event":
                raise WorkflowError(422, "alternative_link_requires_review", "Повторное использование медиа и общий нарратив проверяются отдельным решением, без подтверждения тождества эпизода.")
            if previous is not None and (previous.kind != "about_event" or previous.status in {"rejected", "uncertain"}):
                raise WorkflowError(409, "editorial_link_preserved", "Пакетное принятие не меняет ранее отклонённую, неопределённую или альтернативную связь.")
        allowed = set(selected_message_ids) | {message_id for message_id, link in links.items() if link.status == "confirmed"}
        chosen = [deepcopy(claims_by_id[identity]) for identity in reviewed_claim_ids]
        edits_by_id = {edit["id"]: edit for edit in claim_edits}
        for proposal in chosen:
            if proposal["id"] in edits_by_id:
                proposal.update({key: value for key, value in edits_by_id[proposal["id"]].items() if key != "id"})
        by_id = {message_id: self._source_document(session, session.get(Message, message_id)) for message_id in job.corpus_ids}
        for proposal in chosen:
            for quote in [*proposal["sources"], *proposal["evidence"]]:
                if quote["message_id"] not in allowed:
                    raise WorkflowError(422, "analysis_reference_unconfirmed", "Все источники и основания выбранного тезиса должны иметь подтверждённую связь или быть явно выбраны редактором.")
                if not self._quote_valid(quote, by_id):
                    raise WorkflowError(409, "analysis_stale", "Точная цитата больше не совпадает с исходным наблюдением.")

        protected_claims, protected_evidence, preserve_fields = self._protected_work(session, value)
        draft = deepcopy(value.draft)
        removed_automatic_ids = [item["id"] for item in draft["claims"] if item["id"] not in protected_claims]
        draft["claims"] = [item for item in draft["claims"] if item["id"] in protected_claims]
        draft["evidence"] = [item for item in draft["evidence"] if item["id"] in protected_evidence]
        signatures = {self._claim_signature(session, claim): claim["id"] for claim in draft["claims"]}
        for proposal in chosen:
            signature = _digest({"text": self._normalized_text(proposal["text"]),
                                 "messages": sorted({quote["message_id"] for quote in proposal["sources"]})})
            if proposal["id"] in edits_by_id and signature in signatures:
                raise WorkflowError(409, "editor_claim_exists", "Этот тезис уже содержит редакционное решение. Измените его в текущем разборе; повторная подготовка не заменяет сохранённые выводы.")
        if not preserve_fields:
            if len(chosen) == len(plan["claims"]) and not claim_edits:
                draft.update({"title": plan["title"], "summary": plan["summary"],
                              "unknowns": plan["unknowns"], "context_limitations": plan["limitations"]})
            else:
                # The full model overview may discuss unchecked claims. A
                # partial acceptance must not smuggle them into other fields.
                labels = {"unverified": "Не проверено", "supported": "Подтверждено в указанной области",
                          "refuted": "Опровергнуто в указанной области",
                          "unsupported": "Подтверждений в проверенных материалах не найдено",
                          "insufficient": "Данных недостаточно"}
                draft.update({
                    "title": "Проверка выбранных утверждений",
                    "summary": "\n\n".join(f"Утверждение на проверке: {proposal['text']}\n"
                                             f"Редакционная оценка: {labels[proposal['suggested_verdict']]}.\n{proposal['explanation']}"
                                             for proposal in chosen),
                    "unknowns": "\n".join(dict.fromkeys(proposal["next_step"] for proposal in chosen if proposal["next_step"].strip())),
                    "context_limitations": "\n".join(dict.fromkeys(proposal["limitations"] for proposal in chosen if proposal["limitations"].strip())),
                })
        # The CAS is the first editorial mutation. Everything above is a read
        # or validation against this job's immutable base version and corpus.
        self.casework._bump(session, value, expected_version)
        for message_id in selected_message_ids:
            candidate, previous = candidates_by_id[message_id], links.get(message_id)
            if previous is None:
                previous = CaseLink(id=_id("cl_"), case_id=value.id, message_id=message_id, kind="about_event",
                                    status="pending", reason="", signals=list(candidate["signals"]))
                session.add(previous)
                links[message_id] = previous
            if previous.status != "confirmed":
                previous.status, previous.decided_by, previous.decided_at = "confirmed", actor, _stamp()
                previous.reason = ("Редактор принял предложенную связь в AI-подготовке. " + candidate["reason"])[:4000]
        session.flush()

        applied_claim_ids, derived_source_ids, evidence_origins, skipped_proposals = [], set(), [], []
        for proposal in chosen:
            signature = _digest({"text": self._normalized_text(proposal["text"]),
                                 "messages": sorted({quote["message_id"] for quote in proposal["sources"]})})
            if signature in signatures:
                # Accepting the same proposition again never rewrites an
                # earlier human verdict, wording, limitations or evidence.
                skipped_proposals.append(proposal["id"])
                continue
            sources = [self._derived_source(session, job, quote, proposal["text"], actor) for quote in proposal["sources"]]
            source_ids = list(dict.fromkeys(source.id for source in sources))
            derived_source_ids.update(source_ids)
            evidence_links = []
            # A quoted attribution can provide context even if the model has
            # no separate evidentiary assertion. It is not marked supportive.
            references = proposal["evidence"] or [
                {**quote, "relation": "context", "explanation": "Фрагмент фиксирует заявление источника; сам по себе не доказывает тезис.",
                 "summary": "Источник рассматривает утверждение: " + proposal["text"]}
                for quote in proposal["sources"]
            ]
            seen_evidence = set()
            for quote in references:
                key = (quote["message_id"], quote["start"], quote["end"], quote["relation"])
                if key in seen_evidence:
                    continue
                seen_evidence.add(key)
                message = session.get(Message, quote["message_id"])
                template = self.casework._proposed_evidence(message)
                template["locator"] = f"Текст публикации: знаки {quote['start'] + 1}–{quote['end']}."
                template["summary"] = quote["summary"].strip() or ("Материал для проверки утверждения: " + proposal["text"])
                template["limitations"] = proposal["limitations"].strip() or "Точное совпадение цитаты не устанавливает истинность её содержания."
                # Exact text anchoring is not an authenticity/geolocation/time
                # check. All four checks remain unreviewed after batch apply.
                draft["evidence"].append(template)
                evidence_links.append({"evidence_id": template["id"], "relation": quote["relation"], "explanation": quote["explanation"]})
                evidence_origins.append({"evidence_id": template["id"], "message_id": message.id,
                                         "start": quote["start"], "end": quote["end"], "quote_digest": _digest(quote["text"])})
            canonical = {"id": _id("cc_"), "text": proposal["text"], "source_claim_ids": source_ids,
                         "verdict": proposal["suggested_verdict"], "explanation": proposal["explanation"],
                         "limitations": proposal["limitations"], "next_step": proposal["next_step"], "evidence_links": evidence_links}
            draft["claims"].append(canonical)
            applied_claim_ids.append(canonical["id"])
            signatures[signature] = canonical["id"]
        try:
            draft = CaseDraft.model_validate(draft).model_dump()
        except ValidationError as exc:
            raise WorkflowError(422, "analysis_draft_limit", "Выбранный набор превышает ограничения черновика. Выберите меньше тезисов.") from exc
        value.draft, value.title = draft, draft["title"]
        job.status, job.applied_at, job.applied_version, job.apply_hash = "applied", _stamp(), value.working_version, apply_hash
        job.progress = {"stage": "applied", "message": "Выбранные редактором предложения перенесены в черновик. Утверждение и публикация выполняются отдельно."}
        self.casework._record(session, value, "analysis_applied", actor,
                              analysis_job_id=job.id, base_version=job.base_version,
                              selected_message_ids=selected_message_ids, reviewed_proposal_ids=reviewed_claim_ids,
                              claim_edits=deepcopy(claim_edits), edited_proposal_ids=edited_ids,
                              applied_claim_ids=applied_claim_ids, preserved_claim_ids=sorted(protected_claims),
                              removed_automatic_claim_ids=removed_automatic_ids, skipped_duplicate_proposal_ids=skipped_proposals,
                              derived_source_claim_ids=sorted(derived_source_ids), evidence_origins=evidence_origins,
                              source_manifest_digest=_digest(job.source_manifest), metadata=deepcopy(job.metadata_json))
        return self.casework._document(session, value)

    def apply(self, job_id: str, *, expected_version: int, selected_message_ids: list[str], reviewed_claim_ids: list[str],
              actor: Any, claim_edits: list[dict[str, Any]] | None = None) -> dict[str, Any]:
        actor_name = _editor_name(actor)
        try:
            if claim_edits is not None and (not isinstance(claim_edits, list) or len(claim_edits) > 100):
                raise ValueError("Invalid edit count")
            normalized_edits = [ClaimEdit.model_validate(edit).model_dump() for edit in claim_edits or []]
        except (ValidationError, ValueError, TypeError) as exc:
            raise WorkflowError(422, "invalid_analysis_edits", "Ручные правки должны содержать только разрешённые поля выбранных тезисов.") from exc
        stale_error = None
        result = None
        with self.workflow._transaction() as session:
            job = self._job(session, job_id)
            try:
                result = self._apply_in_session(session, job, expected_version=expected_version,
                                                selected_message_ids=selected_message_ids,
                                                reviewed_claim_ids=reviewed_claim_ids, claim_edits=normalized_edits, actor=actor_name)
            except WorkflowError as error:
                if error.detail["code"] != "analysis_stale":
                    raise
                self._finish_error(job, "stale", "analysis_stale", error.detail["message"])
                stale_error = error
        # Commit stale status while returning a conflict, without any case edit.
        if stale_error is not None:
            raise stale_error
        assert result is not None
        return result
