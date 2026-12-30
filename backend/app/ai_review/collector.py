"""Explicit, bounded SELECT-only intake from the existing collector database.

This module never imports the legacy global DB session and never registers or
creates tables on a source engine. The only writes use the separate workflow
store and its existing immutable observation adapter.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from threading import RLock
from typing import Any, Callable
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import create_engine, select, text
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.exc import SQLAlchemyError

from ..casework.store import CaseworkStore
from ..workflow.adapters import LegacyRowAdapter
from ..workflow.store import WorkflowError, WorkflowStore, _editor_name, _now, _source_stamp, _stamp
from .models import CollectorImportRun


_SOURCE_TABLES = {"ru": "content_items_ru", "ua": "content_items_ua"}


class CollectorIntake:
    @staticmethod
    def validate_storage_settings(settings: Any) -> None:
        """Reject an overlapping target before workflow schema creation.

        Compare destinations, never credentials. This check is intentionally
        independent of collector_enabled: disabling intake must not allow the
        separate workflow initializer to create tables in the source database.
        """
        try:
            source = make_url(str(settings.database_url))
            destination = make_url(str(settings.workflow_database_url))

            def target(url):
                backend = url.get_backend_name()
                backend = "mysql" if backend == "mariadb" else backend
                if backend == "sqlite":
                    if not url.database or url.database == ":memory:":
                        return None
                    return backend, str(Path(url.database).expanduser().resolve())
                host = (url.host or "localhost").strip().casefold()
                if host in {"localhost", "127.0.0.1", "::1"}:
                    host = "loopback"
                port = url.port or {"mysql": 3306, "postgresql": 5432}.get(backend)
                return backend, host, port, url.database

            source_target, destination_target = target(source), target(destination)
        except Exception:
            raise ValueError("Не удалось безопасно проверить разделение исходной базы и редакторского хранилища.") from None
        if source_target is not None and source_target == destination_target:
            raise ValueError("База коллектора и редакторское хранилище должны быть раздельными; запуск остановлен до создания таблиц.")

    def __init__(self, settings: Any, workflow: WorkflowStore, casework: CaseworkStore,
                 engine_factory: Callable[[str], Engine] | None = None):
        self.settings, self.workflow, self.casework = settings, workflow, casework
        self._engine_factory = engine_factory or self._default_engine
        self._engine: Engine | None = None
        self._guard = RLock()
        self._live_verified = False
        self._last_failed = False
        self._closed = False

    @staticmethod
    def _default_engine(url: str) -> Engine:
        parsed = make_url(url)
        options: dict[str, Any] = {"pool_pre_ping": True, "hide_parameters": True, "pool_recycle": 300}
        if parsed.drivername.startswith("mysql"):
            # Short transport bounds keep an unavailable source from retaining
            # an editor request indefinitely. Queries themselves are bounded.
            options["connect_args"] = {"connect_timeout": 2, "read_timeout": 2, "write_timeout": 2}
        return create_engine(url, **options)

    def close(self) -> None:
        with self._guard:
            self._closed = True
            if self._engine is not None:
                self._engine.dispose()
                self._engine = None

    def _configuration_problem(self) -> str | None:
        if not bool(self.settings.collector_enabled):
            return "Получение рабочих потоков выключено. Учебная лента подключается отдельно."
        if self.settings.demo_mode:
            return "Для рабочих источников нужен закрытый режим с отдельными учётными записями."
        if self._closed:
            return "Получение рабочих потоков остановлено вместе с сервером."
        if not str(self.settings.collector_source_timezone).strip():
            return "Для времён коллектора нужно явно указать часовой пояс IANA в настройках сервера."
        try:
            ZoneInfo(str(self.settings.collector_source_timezone).strip())
        except (ValueError, ZoneInfoNotFoundError):
            return "В настройках коллектора указан неизвестный часовой пояс IANA."
        return None

    def status(self) -> dict[str, Any]:
        problem = self._configuration_problem()
        with self.workflow._transaction() as session:
            last = session.scalar(select(CollectorImportRun).order_by(CollectorImportRun.id.desc()).limit(1))
            last_import_at = last.imported_at if last else None
        message = problem
        if message is None:
            if self._last_failed:
                message = "Последний импорт рабочих потоков не завершён. Сохранённые наблюдения доступны; получение можно повторить."
            elif self._live_verified:
                message = "Последний ограниченный импорт RU и UA выполнен чтением коллектора. Исходная база не изменялась."
            else:
                message = "Рабочий импорт включён. Соединение будет проверено при явном получении материалов."
        return {"enabled": bool(self.settings.collector_enabled), "available": problem is None,
                "live_verified": self._live_verified, "last_import_at": last_import_at, "message": message}

    def _source_engine(self) -> Engine:
        if self._engine is None:
            self._engine = self._engine_factory(str(self.settings.database_url))
        source, destination = self._engine, self.workflow.engine
        if source is destination:
            raise WorkflowError(422, "collector_store_overlap", "Коллектор и редакторское хранилище должны использовать отдельные подключения и базы.")
        source_url, destination_url = source.url, destination.url
        if source_url.get_backend_name() == destination_url.get_backend_name():
            if source_url.get_backend_name() == "sqlite":
                if source_url.database and source_url.database != ":memory:" and destination_url.database and destination_url.database != ":memory:":
                    overlap = Path(source_url.database).resolve() == Path(destination_url.database).resolve()
                else:
                    overlap = False
            else:
                overlap = (source_url.host, source_url.port, source_url.database) == (destination_url.host, destination_url.port, destination_url.database)
            if overlap:
                raise WorkflowError(422, "collector_store_overlap", "Исходная база не может одновременно быть редакторским хранилищем.")
        return source

    def _window(self, start_at: str | None, end_at: str | None, limit_per_stream: int | None):
        end = datetime.fromisoformat(_source_stamp(end_at).replace("Z", "+00:00")) if end_at else _now()
        start = datetime.fromisoformat(_source_stamp(start_at).replace("Z", "+00:00")) if start_at else end - timedelta(days=int(self.settings.collector_lookback_days))
        if start >= end or end - start > timedelta(days=30):
            raise WorkflowError(422, "collector_range_invalid", "Интервал публикаций должен быть положительным и не превышать 30 дней.")
        configured_limit = int(self.settings.collector_limit_per_stream)
        limit = configured_limit if limit_per_stream is None else limit_per_stream
        if type(limit) is not int or limit < 1 or limit > min(500, configured_limit):
            raise WorkflowError(422, "collector_limit_invalid", "Лимит чтения превышает ограничение потока в настройках сервера.")
        return start, end, limit

    @staticmethod
    def _check_source_time(value: Any, source_timezone: ZoneInfo) -> None:
        if value is None:
            return
        parsed = value if isinstance(value, datetime) else datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if parsed.tzinfo is not None:
            return
        first, second = parsed.replace(tzinfo=source_timezone, fold=0), parsed.replace(tzinfo=source_timezone, fold=1)
        valid = [candidate for candidate in (first, second)
                 if candidate.astimezone(timezone.utc).astimezone(source_timezone).replace(tzinfo=None) == parsed]
        if not valid or (len(valid) == 2 and first.utcoffset() != second.utcoffset()):
            raise ValueError("An offset is required for ambiguous/nonexistent local source time")

    def _prepare_rows(self, rows: list[dict[str, Any]], source_timezone: ZoneInfo) -> tuple[list[dict[str, Any]], int]:
        accepted, skipped = [], 0
        for row in rows:
            if not str(row.get("text") or row.get("title") or "").strip():
                # Do not invent a caption to make a media-only item look like
                # a textual observation or a video the model has inspected.
                skipped += 1
                continue
            self._check_source_time(row.get("published_at"), source_timezone)
            metadata = row.get("metadata") or {}
            if isinstance(metadata, str):
                metadata = json.loads(metadata)
            if not isinstance(metadata, dict):
                raise ValueError("Collector metadata must be an object")
            self._check_source_time(metadata.get("event_at"), source_timezone)
            accepted.append(row)
        return accepted, skipped

    def import_recent(self, *, actor: Any, start_at: str | None = None, end_at: str | None = None,
                      limit_per_stream: int | None = None) -> dict[str, Any]:
        actor_name = _editor_name(actor)
        problem = self._configuration_problem()
        if problem:
            if self.settings.collector_enabled and self.settings.demo_mode:
                raise WorkflowError(403, "collector_demo_restricted", problem)
            raise WorkflowError(403 if not self.settings.collector_enabled else 422, "collector_unavailable", problem)
        start, end, limit = self._window(start_at, end_at, limit_per_stream)
        source_timezone = ZoneInfo(str(self.settings.collector_source_timezone).strip())
        params = {"start_at": start.astimezone(source_timezone).replace(tzinfo=None),
                  "end_at": end.astimezone(source_timezone).replace(tzinfo=None), "limit": limit + 1}
        try:
            self._check_source_time(params["start_at"], source_timezone)
            self._check_source_time(params["end_at"], source_timezone)
        except ValueError:
            raise WorkflowError(422, "collector_range_ambiguous", "Граница интервала попадает в неоднозначное местное время коллектора. Выберите более широкий однозначный интервал.") from None
        streams, messages = {}, []
        with self._guard:
            try:
                engine = self._source_engine()
                # The only statements issued to the collector are these two
                # fixed SELECTs. Context exit rolls back the read transaction;
                # there is no DDL, DML, source ORM metadata or source commit.
                with engine.connect() as connection:
                    rows_by_stream = {
                        stream: [dict(row) for row in connection.execute(text(
                            f"SELECT * FROM {table} WHERE published_at >= :start_at AND published_at < :end_at "
                            "ORDER BY published_at DESC, id DESC LIMIT :limit"
                        ), params).mappings().all()]
                        for stream, table in _SOURCE_TABLES.items()
                    }
                adapter = LegacyRowAdapter(source_timezone=source_timezone)
                for stream, rows in rows_by_stream.items():
                    bounded = rows[:limit]
                    accepted, skipped = self._prepare_rows(bounded, source_timezone)
                    mapped = adapter.rows_to_batch(accepted, stream=stream)
                    messages.extend(mapped["messages"])
                    streams[stream] = {"read": len(bounded), "imported": len(mapped["messages"]),
                                       "truncated": len(rows) > limit, "skipped_without_text": skipped}
            except WorkflowError:
                self._live_verified, self._last_failed = False, True
                raise
            except (ValueError, TypeError, KeyError) as error:
                self._live_verified, self._last_failed = False, True
                raise WorkflowError(422, "collector_source_invalid", "Не удалось однозначно преобразовать исходные даты или метаданные. Импорт не выполнен; проверьте формат и часовой пояс коллектора.") from error
            except (SQLAlchemyError, OSError) as error:
                self._live_verified, self._last_failed = False, True
                raise WorkflowError(503, "collector_read_failed", "Не удалось прочитать рабочие потоки. Проверьте подключение и права только на чтение; сохранённые материалы не изменены.") from error
            except Exception:
                # Driver/factory failures may include a URL or credentials in
                # their repr. Never return them as an unhandled server error.
                self._live_verified, self._last_failed = False, True
                raise WorkflowError(503, "collector_read_failed", "Не удалось открыть источник рабочих потоков. Проверьте подключение и права чтения; автоматической подмены учебными данными нет.") from None

        # All source reads finish before the separate workflow transaction.
        # New observation versions, affected case drafts and the import log
        # commit together. The callback is trusted server code, not API input.
        def after_import(session, new_messages, imported_by, base_counts):
            case_counts = self.casework._on_collector_import(session, new_messages, imported_by)
            logged_counts = {**base_counts, **case_counts, "stage": "collector", "start_at": _stamp(start), "end_at": _stamp(end),
                             "limit_per_stream": limit, "streams": streams, "read_only_source": True}
            session.add(CollectorImportRun(actor=actor_name, imported_at=_stamp(), start_at=_stamp(start), end_at=_stamp(end), counts=logged_counts))
            return case_counts

        try:
            imported = self.workflow.import_batch({"synthetic": False, "events": [], "messages": messages, "stage": "collector"},
                                                   actor=actor, adapter_name=LegacyRowAdapter.name, on_imported=after_import)
        except WorkflowError:
            self._last_failed = True
            raise
        counts = {**imported["import"], "stage": "collector", "start_at": _stamp(start), "end_at": _stamp(end),
                  "limit_per_stream": limit, "streams": streams, "read_only_source": True}
        self._live_verified, self._last_failed = True, False
        response = self.casework.feed()
        response["import"] = counts
        response["source_status"] = {**response["source_status"], **self.status(), "adapter": "legacy-mysql",
                                     "message": "Ограниченный импорт RU и UA завершён. Медиа без текста не анализировались; рабочая и учебная выборки остаются раздельными."}
        return response
