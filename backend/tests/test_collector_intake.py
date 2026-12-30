"""Read-only collector intake against an isolated SQLite source fixture.

The source rows are invented by this test. They exercise the real SQL intake
contract without implying connectivity to production RU/UA databases.
"""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, func, select, text

from conftest import ApiSession, Pilot
from investigation_helpers import approve_case, get_case, ok, public_case, publish_case, start_case


SOURCE_RANGE = {"start_at": "2026-12-20T08:00:00Z", "end_at": "2026-12-20T10:00:00Z"}


def configured_login(client, username):
    response = client.post("/api/login", json={"username": username, "password": f"{username}-fixture-secret"})
    assert response.status_code == 200, response.text
    return ApiSession(client, response.json()["csrf_token"])


@pytest.fixture
def collector_fixture(tmp_path):
    from app.ai_review.collector import CollectorIntake
    from app.config import Settings
    from app.main import create_app

    source_path = tmp_path / "collector-source.sqlite3"
    writer = create_engine(f"sqlite:///{source_path}")
    with writer.begin() as connection:
        for stream in ("ru", "ua"):
            connection.execute(text(f"""CREATE TABLE content_items_{stream} (
                id INTEGER PRIMARY KEY, source_type TEXT, source_id TEXT, source_name TEXT,
                published_at DATETIME, title TEXT, text TEXT, url TEXT, metadata TEXT,
                media_json TEXT, external_id TEXT, grouped_id TEXT, content_hash TEXT, media_count INTEGER
            )"""))
            for identity, local_time in ((1, "2026-12-20 10:10:00"), (2, "2026-12-20 10:20:00")):
                connection.execute(text(f"""INSERT INTO content_items_{stream}
                    (id,source_type,source_id,source_name,published_at,title,text,url,metadata,media_json,
                     external_id,grouped_id,content_hash,media_count)
                    VALUES (:id,'telegram',:source_id,:source_name,:published_at,:title,:text,:url,
                            :metadata,:media_json,:external_id,'fixture-group',:content_hash,1)"""), {
                    "id": identity, "source_id": f"fixture-source-{stream}", "source_name": f"Вымышленный SQL-источник {stream}",
                    "published_at": local_time, "title": f"Учебный импорт {identity}",
                    "text": f"Вымышленное сообщение {stream}-{identity}. Проверяемых редактором выводов ещё нет.",
                    "url": f"https://closed-intake.invalid/{stream}/{identity}",
                    "metadata": json.dumps({"language": stream, "location": "Учебное место",
                                            "event_at": None, "declared_media_ids": ["test-media"]}),
                    "media_json": json.dumps([{"path": f"/private/intake-{stream}-{identity}.mp4"}]),
                    "external_id": f"source-native-{identity}", "content_hash": f"fixture-hash-{stream}-{identity}",
                })
    readonly = create_engine(f"sqlite:///file:{source_path}?mode=ro&uri=true")
    statements = []
    event.listen(readonly, "before_cursor_execute", lambda _connection, _cursor, statement, _parameters, _context, _many: statements.append(statement))
    factory_calls = []

    def factory(url):
        factory_calls.append(url)
        return readonly

    settings = Settings(_env_file=None, demo_mode=False, cookie_secure=False,
                        editor_password="editor-fixture-secret", journalist_password="journalist-fixture-secret",
                        workflow_database_url=f"sqlite:///{tmp_path / 'workflow.sqlite3'}",
                        auth_database_path=str(tmp_path / "sessions.sqlite3"),
                        collector_enabled=True, collector_source_timezone="Europe/Kyiv",
                        collector_limit_per_stream=2, collector_lookback_days=7)
    app = create_app(settings)
    with TestClient(app) as editor_client:
        journalist_client = TestClient(app)
        intake = CollectorIntake(settings, app.state.workflow, app.state.casework, engine_factory=factory)
        app.state.collector = intake
        pilot = Pilot(app, settings, configured_login(editor_client, "editor"), configured_login(journalist_client, "journalist"))
        try:
            yield {"pilot": pilot, "settings": settings, "intake": intake, "statements": statements,
                   "factory_calls": factory_calls, "writer": writer, "readonly": readonly}
        finally:
            journalist_client.close()
            intake.close()
            readonly.dispose()
            writer.dispose()


def import_sources(fixture, body=None):
    return fixture["pilot"].editor.request("POST", "/api/editor/casework/collector/import", json=body or SOURCE_RANGE)


def test_collector_status_is_lazy_and_does_not_claim_a_verified_connection(collector_fixture):
    fixture = collector_fixture
    status = ok(fixture["pilot"].editor.request("GET", "/api/editor/casework/collector/status"))
    assert status["enabled"] is True
    assert status["available"] is True
    assert status["live_verified"] is False
    assert status["last_import_at"] is None
    assert fixture["factory_calls"] == []
    assert fixture["statements"] == []


def test_intake_reads_both_streams_with_explicit_timezone_and_no_source_writes(collector_fixture):
    fixture = collector_fixture
    result = ok(import_sources(fixture))
    messages = result["items"]
    assert len(messages) == 4
    assert {message["stream"] for message in messages} == {"ru", "ua"}
    assert all(message["claims"] == [] for message in messages), "Intake must not fabricate pre-curated claims"
    assert all(message["synthetic"] is False for message in messages), "Collector provenance must not be relabelled as demo data"
    assert all(message["event_at"] is None for message in messages)
    assert {message["published_at"] for message in messages} == {"2026-12-20T08:10:00Z", "2026-12-20T08:20:00Z"}
    assert all(message["raw_media"] for message in messages)
    assert all(message["source_metadata"]["source_revision"] for message in messages)
    assert all(statement.lstrip().upper().startswith("SELECT") for statement in fixture["statements"])
    assert len(fixture["statements"]) >= 2
    assert any("content_items_ru" in statement for statement in fixture["statements"])
    assert any("content_items_ua" in statement for statement in fixture["statements"])
    status = ok(fixture["pilot"].editor.request("GET", "/api/editor/casework/collector/status"))
    assert status["live_verified"] is True
    assert status["last_import_at"]
    current = start_case(fixture["pilot"].editor, messages[0]["id"])["case"]
    assert current["draft"]["claims"] == []
    assert current["draft"]["event_at"] is None
    assert current["publication_status"] == "unpublished"


def test_repeated_import_is_idempotent_and_source_edit_creates_an_immutable_version(collector_fixture):
    fixture = collector_fixture
    first = ok(import_sources(fixture))
    second = ok(import_sources(fixture))
    assert {message["id"] for message in first["items"]} == {message["id"] for message in second["items"]}
    original = next(message for message in first["items"] if message["stream"] == "ru" and message["source_metadata"]["collector_id"] == "1")
    with fixture["writer"].begin() as connection:
        connection.execute(text("UPDATE content_items_ru SET text=:text WHERE id=1"), {"text": "Позднее уточнение исходной вымышленной публикации."})
    after = ok(import_sources(fixture))
    versions = [message for message in after["items"] if message["stream"] == "ru" and message["source_metadata"]["collector_id"] == "1"]
    assert len(versions) == 2
    assert len({message["id"] for message in versions}) == 2
    assert original["raw_text"] in {message["raw_text"] for message in versions}
    assert "Позднее уточнение исходной вымышленной публикации." in {message["raw_text"] for message in versions}
    assert all(statement.lstrip().upper().startswith("SELECT") for statement in fixture["statements"])


@pytest.mark.parametrize("body", [
    {"start_at": "2026-12-20T08:00:00", "end_at": "2026-12-20T10:00:00Z"},
    {"start_at": "2026-12-20T11:00:00Z", "end_at": "2026-12-20T10:00:00Z"},
    {"start_at": "2026-11-01T08:00:00Z", "end_at": "2026-12-20T10:00:00Z"},
    {**SOURCE_RANGE, "limit_per_stream": 3},
])
def test_invalid_range_or_excess_limit_is_rejected_before_source_connection(collector_fixture, body):
    fixture = collector_fixture
    response = import_sources(fixture, body)
    assert response.status_code == 422, response.text
    assert fixture["factory_calls"] == []
    assert fixture["statements"] == []


def test_small_limit_reports_incomplete_scope_without_importing_extra_rows(collector_fixture):
    result = ok(import_sources(collector_fixture, {**SOURCE_RANGE, "limit_per_stream": 1}))
    assert len(result["items"]) == 2
    assert {message["source_metadata"]["collector_id"] for message in result["items"]} == {"2"}
    encoded = json.dumps(result, ensure_ascii=False)
    assert "truncated" in encoded
    assert "true" in encoded, "The collector must disclose that more rows existed than were imported"


def test_failed_collector_has_no_fixture_fallback_and_does_not_expose_connection_details(collector_fixture):
    from app.ai_review.collector import CollectorIntake

    pilot = collector_fixture["pilot"]

    def broken_factory(_url):
        raise RuntimeError("PRIVATE_SQL_TRACE password=private-credential")

    intake = CollectorIntake(pilot.settings, pilot.app.state.workflow, pilot.app.state.casework, engine_factory=broken_factory)
    pilot.app.state.collector = intake
    try:
        response = pilot.editor.request("POST", "/api/editor/casework/collector/import", json=SOURCE_RANGE)
        assert response.status_code == 503, response.text
        assert "PRIVATE_SQL_TRACE" not in response.text
        assert "private-credential" not in response.text
        assert ok(pilot.editor.request("GET", "/api/editor/casework/feed"))["items"] == []
        assert ok(pilot.editor.request("GET", "/api/editor/casework/collector/status"))["live_verified"] is False
    finally:
        intake.close()


def test_journalist_cannot_probe_or_trigger_collector_connection(collector_fixture):
    fixture = collector_fixture
    for method, suffix, kwargs in (("GET", "status", {}), ("POST", "import", {"json": SOURCE_RANGE})):
        response = fixture["pilot"].journalist.request(method, f"/api/editor/casework/collector/{suffix}", **kwargs)
        assert response.status_code == 403, response.text
        assert "no-store" in response.headers.get("cache-control", "")
    assert fixture["factory_calls"] == []


def test_import_timestamp_persists_but_restart_does_not_claim_a_live_probe(collector_fixture):
    from app.main import create_app

    fixture = collector_fixture
    ok(import_sources(fixture))
    prior = ok(fixture["pilot"].editor.request("GET", "/api/editor/casework/collector/status"))
    app = create_app(fixture["settings"])
    with TestClient(app) as client:
        editor = configured_login(client, "editor")
        restored = ok(editor.request("GET", "/api/editor/casework/collector/status"))
        assert restored["last_import_at"] == prior["last_import_at"]
        assert restored["live_verified"] is False
        assert len(ok(editor.request("GET", "/api/editor/casework/feed"))["items"]) == 4


def test_demo_mode_cannot_open_a_real_collector_even_when_enabled(pilot):
    from app.ai_review.collector import CollectorIntake

    attempts = []

    def factory(url):
        attempts.append(url)
        raise AssertionError("A demo identity must not connect to a real source")

    settings = pilot.settings.model_copy(update={"collector_enabled": True, "collector_source_timezone": "Europe/Kyiv"})
    intake = CollectorIntake(settings, pilot.app.state.workflow, pilot.app.state.casework, engine_factory=factory)
    pilot.app.state.collector = intake
    try:
        status = ok(pilot.editor.request("GET", "/api/editor/casework/collector/status"))
        assert status["available"] is False
        response = pilot.editor.request("POST", "/api/editor/casework/collector/import", json=SOURCE_RANGE)
        assert response.status_code == 403, response.text
        assert attempts == []
    finally:
        intake.close()


def test_demo_restart_rejects_working_rows_before_auth_store_is_created(collector_fixture, tmp_path, monkeypatch):
    from app.main import create_app

    fixture = collector_fixture
    ok(import_sources(fixture))
    auth_path = tmp_path / "must-not-create-demo-sessions.sqlite3"
    unsafe = fixture["settings"].model_copy(update={
        "demo_mode": True, "editor_password": "editor-demo", "journalist_password": "journalist-demo",
        "auth_database_path": str(auth_path),
    })
    auth_attempts = []

    def forbidden_auth(_settings):
        auth_attempts.append(True)
        raise AssertionError("Authentication must not be initialized for an unsafe demo store")

    monkeypatch.setattr("app.auth.AuthStore", forbidden_auth)
    with pytest.raises(RuntimeError, match="Навчальний режим"):
        with TestClient(create_app(unsafe)):
            pytest.fail("Unsafe demo startup unexpectedly succeeded")
    assert auth_attempts == []
    assert not auth_path.exists()


def test_source_and_workflow_target_overlap_is_rejected_before_any_schema_or_auth_creation(tmp_path, monkeypatch):
    from app.config import Settings
    from app.main import create_app

    auth_path = tmp_path / "must-not-create-auth.sqlite3"
    settings = Settings(_env_file=None, demo_mode=False, collector_enabled=False,
                        mysql_host="localhost", mysql_database="source_database", mysql_user="source-reader",
                        workflow_database_url="mysql+pymysql://different-login:fixture-password@127.0.0.1:3306/source_database",
                        auth_database_path=str(auth_path))
    engine_attempts = []

    def forbidden_engine(*args, **kwargs):
        engine_attempts.append(True)
        raise AssertionError("No engine or create_all may run on an overlapping source destination")

    monkeypatch.setattr("app.workflow.store.create_engine", forbidden_engine)
    with pytest.raises(ValueError, match="окремими"):
        with TestClient(create_app(settings)):
            pytest.fail("Overlapping source/workflow startup unexpectedly succeeded")
    assert engine_attempts == []
    assert not auth_path.exists()


def test_demo_editor_cannot_read_legacy_database_or_source_media(pilot):
    from app.db import get_db

    database_attempts = []

    def forbidden_database():
        database_attempts.append(True)
        raise AssertionError("Demo requests must be denied before a source connection")
        yield

    pilot.app.dependency_overrides[get_db] = forbidden_database
    for path in ("/api/items", "/api/sources", "/api/tags/daily", "/api/keywords/five-days",
                 "/media_ru/restricted-fixture.txt", "/media_ua/restricted-fixture.txt"):
        response = pilot.editor.request("GET", path)
        assert response.status_code == 403, (path, response.text)
        assert "no-store" in response.headers.get("cache-control", "")
    assert database_attempts == []
    assert pilot.editor.request("GET", "/api/health").status_code == 200


def published_collector_case(fixture):
    from ai_review_helpers import exact_span
    from test_ai_review import ScriptedPlanEngine, apply_plan, await_job, start_analysis

    pilot = fixture["pilot"]
    imported = ok(import_sources(fixture))
    source = next(message for message in imported["items"] if message["stream"] == "ru" and message["source_metadata"]["collector_id"] == "1")
    quote = exact_span(source, source["raw_text"])
    plan = {
        "title": "Проверка вымышленного сообщения из SQL-источника", "summary": "Описание источника требует независимой проверки.",
        "unknowns": "Обстоятельства не установлены.", "limitations": "Только тестовая публикация.",
        "candidates": [{"message_id": source["id"], "kind": "about_event", "relevance": "high",
                        "reason": "Исходное сообщение.", "signals": [], "quotes": [quote]}],
        "claims": [{"text": "Источник описывает вымышленный эпизод.", "sources": [{**quote, "reporting_role": "assertion"}],
                    "suggested_verdict": "insufficient", "explanation": "Независимые сведения отсутствуют.",
                    "limitations": "Содержание публикации не устанавливает факты эпизода.", "next_step": "Проверить исходные материалы.",
                    "evidence": [{**quote, "relation": "context", "explanation": "Ограниченный контекст источника.",
                                  "summary": "Вымышленная публикация даёт исходное описание."}]}],
        "metadata": {"mode": "test_contract", "model": "scripted-editorial-fixture"},
    }
    pilot.app.state.ai_review.engine = ScriptedPlanEngine(plan=plan)
    current = start_case(pilot.editor, source["id"])["case"]
    job = await_job(pilot, start_analysis(pilot, current, key="collector-published-case")["id"])
    assert job["status"] == "succeeded", job
    current = ok(apply_plan(pilot, current, job, selected=[source["id"]]))
    current = publish_case(pilot.editor, approve_case(pilot.editor, current), key="publish-collector-case")
    return current, source, public_case(pilot.journalist, current["id"])


def test_new_collector_version_reopens_linked_case_without_changing_published_snapshot(collector_fixture):
    fixture = collector_fixture
    pilot = fixture["pilot"]
    current, old_source, published = published_collector_case(fixture)
    old_claims = current["draft"]["claims"]
    with fixture["writer"].begin() as connection:
        connection.execute(text("UPDATE content_items_ru SET text=:text WHERE id=1"), {"text": "Позднее уточнение связанной публикации: прежний вывод требует проверки."})
    imported = ok(import_sources(fixture))
    revised_source = next(message for message in imported["items"] if message["stream"] == "ru" and message["source_metadata"]["collector_id"] == "1" and message["id"] != old_source["id"])
    revised = get_case(pilot.editor, current["id"])
    assert revised["working_version"] > current["working_version"]
    assert revised["draft_status"] == "draft"
    assert revised["approved_version"] is None
    assert revised["published_version"] == current["published_version"]
    new_link = next(link for link in revised["links"] if link["message_id"] == revised_source["id"])
    assert new_link["status"] == "pending"
    assert next(link for link in revised["links"] if link["message_id"] == old_source["id"])["status"] == "confirmed"
    preserved = {claim["id"]: claim for claim in revised["draft"]["claims"]}
    for claim in old_claims:
        assert preserved[claim["id"]] == claim
    assert public_case(pilot.journalist, current["id"]) == published
    ok(import_sources(fixture))
    duplicate = get_case(pilot.editor, current["id"])
    assert duplicate["working_version"] == revised["working_version"]
    assert duplicate["draft"] == revised["draft"]
    assert len(duplicate["links"]) == len(revised["links"])
    assert public_case(pilot.journalist, current["id"]) == published


def test_collector_callback_failure_rolls_back_observation_case_history_and_import_log(collector_fixture, monkeypatch):
    from app.ai_review.models import CollectorImportRun
    from app.workflow.store import WorkflowError

    fixture = collector_fixture
    pilot = fixture["pilot"]
    current, _, published = published_collector_case(fixture)
    previous_feed = ok(pilot.editor.request("GET", "/api/editor/casework/feed"))["items"]
    with pilot.app.state.workflow._transaction() as session:
        previous_runs = session.scalar(select(func.count()).select_from(CollectorImportRun))
    with fixture["writer"].begin() as connection:
        connection.execute(text("UPDATE content_items_ru SET text=:text WHERE id=1"), {"text": "Эта версия должна откатиться при сбое транзакции."})
    original = pilot.app.state.casework._on_collector_import

    def fail_after_case_update(session, messages, actor):
        original(session, messages, actor)
        raise WorkflowError(503, "fixture_callback_failure", "Контрольный сбой после подготовки связанных изменений.")

    monkeypatch.setattr(pilot.app.state.casework, "_on_collector_import", fail_after_case_update)
    response = import_sources(fixture)
    assert response.status_code == 503, response.text
    actual = get_case(pilot.editor, current["id"])
    assert actual["working_version"] == current["working_version"]
    assert actual["draft"] == current["draft"]
    assert actual["links"] == current["links"]
    assert actual["history"] == current["history"]
    assert ok(pilot.editor.request("GET", "/api/editor/casework/feed"))["items"] == previous_feed
    assert public_case(pilot.journalist, current["id"]) == published
    with pilot.app.state.workflow._transaction() as session:
        assert session.scalar(select(func.count()).select_from(CollectorImportRun)) == previous_runs
