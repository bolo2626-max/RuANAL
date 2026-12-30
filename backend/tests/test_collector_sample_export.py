"""Read-only export acceptance with a local DB double, never a live connection."""
from __future__ import annotations

from copy import deepcopy
from collections import Counter
from datetime import datetime, timedelta, timezone
import importlib.util
import json
import os
from pathlib import Path
import stat
import sys

import pymysql
import pytest


SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "export_collector_sample.py"
COLUMNS = ("id", "source_type", "source_id", "source_name", "published_at", "title", "text", "url", "media_json")


@pytest.fixture
def exporter(monkeypatch):
    def forbidden_connection(**_kwargs):
        pytest.fail("The sample exporter test must never open an unmocked DB connection")

    monkeypatch.setattr(pymysql, "connect", forbidden_connection)
    spec = importlib.util.spec_from_file_location("collector_sample_export_under_test", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, module)
    spec.loader.exec_module(module)
    return module


def source_rows(stream, count=25):
    rows = []
    for index in range(count):
        rows.append({
            "id": index + 1,
            "source_type": "telegram" if index % 2 else "rss",
            "source_id": f"{stream}-source-{index % 3}",
            "source_name": f"Канал {stream.upper()} {index % 3}",
            "published_at": f"2026-12-30 10:{59-index:02d}:00",
            "title": f"Заголовок {stream}/{index}",
            "text": f"  RAW_SAMPLE_{stream}_{index}\nТочний текст: «цитата» — 2 + 2.  ",
            "url": f"https://fixture.invalid/{stream}/{index}",
            "media_json": '[{"path":"/closed/fixture.mp4"}]' if index == 4 else "[]",
        })
    if count > 0:
        rows[0]["text"] = "  Человек работал на ЗСУ.\nОснование не приложено.  " if stream == "ru" else "  Джерело цитує чужу заяву.\nПідтверджень не надано.  "
    if count > 1:
        rows[1]["published_at"] = datetime(2026, 12, 30, 10, 58, 1, 123456)
    if count > 2:
        rows[2]["published_at"] = datetime(2026, 12, 30, 10, 57, tzinfo=timezone(timedelta(hours=2)))
    if count > 3:
        rows[3]["published_at"] = None
    if count > 4:
        rows[4]["text"] = ""
        rows[4]["title"] = ""
    return rows


class CursorDouble:
    def __init__(self, connection):
        self.connection = connection
        self.description = [(column, None, None, None, None, None, None) for column in COLUMNS]
        self.rows = []

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def execute(self, sql, parameters):
        normalized = " ".join(sql.split()).replace(", ", ",")
        allowed = {f"SELECT * FROM content_items_{stream} ORDER BY published_at DESC,id DESC LIMIT %s": stream for stream in ("ru", "ua")}
        assert normalized in allowed, f"Unexpected source statement: {normalized}"
        assert parameters == (20,), "The sample must bind 20 once per shared stream table"
        stream = allowed[normalized]
        self.connection.statements.append((normalized, parameters))
        if self.connection.fail_stream == stream:
            raise RuntimeError(self.connection.private_error)
        self.rows = deepcopy(self.connection.rows[stream][:parameters[0]])
        return len(self.rows)

    def fetchall(self):
        return self.rows


class ConnectionDouble:
    def __init__(self, *, rows=None, fail_stream=None, private_error="PRIVATE_DB_ERROR"):
        self.rows = rows if rows is not None else {stream: source_rows(stream) for stream in ("ru", "ua")}
        self.fail_stream = fail_stream
        self.private_error = private_error
        self.statements = []
        self.closed = False
        self.factory_calls = []

    def factory(self, **kwargs):
        self.factory_calls.append(deepcopy(kwargs))
        return self

    def cursor(self):
        return CursorDouble(self)

    def close(self):
        self.closed = True


def serialized_row(row):
    return {key: value.isoformat(sep=" ") if isinstance(value, datetime) else value for key, value in row.items()}


def settings_file(tmp_path):
    env_file = tmp_path / "sample.env"
    env_file.write_text(
        "MYSQL_HOST=ruanal-source.invalid\nMYSQL_PORT=3307\nMYSQL_USER=ruanal-reader\n"
        "MYSQL_PASSWORD=private-ru-${SAMPLE_ENV_SECRET}\nMYSQL_DATABASE=ruanal-source\n"
        "DB_HOST=collector-source.invalid\nDB_PORT=3308\nDB_USER=collector-reader\n"
        "DB_PASSWORD=private-ua-${SAMPLE_ENV_SECRET}\nDB_NAME=collector-source\n",
        encoding="utf-8",
    )
    return env_file


@pytest.mark.parametrize("profile,host,port,user,password,database", [
    ("ruanal", "ruanal-source.invalid", 3307, "ruanal-reader", "private-ru-${SAMPLE_ENV_SECRET}", "ruanal-source"),
    ("teleparser", "collector-source.invalid", 3308, "collector-reader", "private-ua-${SAMPLE_ENV_SECRET}", "collector-source"),
])
def test_export_reads_two_bounded_shared_tables_and_preserves_source_data(
    exporter, tmp_path, monkeypatch, profile, host, port, user, password, database,
):
    env_file = settings_file(tmp_path)
    monkeypatch.setenv("SAMPLE_ENV_SECRET", "SHOULD_NOT_EXPAND")
    monkeypatch.setenv("MYSQL_HOST", "ambient-unrelated.invalid")
    connection = ConnectionDouble()
    originals = deepcopy(connection.rows)
    output = tmp_path / "private-sample.json"

    report = exporter.export_sample(env_file=env_file, profile=profile, output_path=output, connection_factory=connection.factory)
    payload = json.loads(output.read_text(encoding="utf-8"))

    assert connection.closed
    assert len(connection.factory_calls) == 1
    actual_settings = connection.factory_calls[0]
    assert {key: actual_settings[key] for key in ("host", "port", "user", "password", "database")} == {
        "host": host, "port": port, "user": user, "password": password, "database": database,
    }
    assert actual_settings["local_infile"] is False
    assert os.environ["MYSQL_HOST"] == "ambient-unrelated.invalid"
    assert os.environ["SAMPLE_ENV_SECRET"] == "SHOULD_NOT_EXPAND"
    assert connection.statements == [
        ("SELECT * FROM content_items_ru ORDER BY published_at DESC,id DESC LIMIT %s", (20,)),
        ("SELECT * FROM content_items_ua ORDER BY published_at DESC,id DESC LIMIT %s", (20,)),
    ]
    assert stat.S_IMODE(output.stat().st_mode) == 0o600
    assert payload["requested_total_count"] == payload["total_count"] == 40
    assert payload["complete"] is True
    assert payload["time_policy"]["source_dates"] == "stored_values_without_timezone_conversion"
    assert payload["time_policy"]["event_time_inferred"] is False
    assert report["output_path"] == str(output)
    assert report["total_count"] == 40 and report["complete"] is True

    for stream in ("ru", "ua"):
        value = payload["streams"][stream]
        expected = [serialized_row(row) for row in originals[stream][:20]]
        assert value["items"] == expected
        assert set(value["columns"]) == set(COLUMNS)
        assert value["table"] == f"content_items_{stream}"
        assert value["requested_count"] == value["actual_count"] == value["count"] == 20
        assert value["shortfall"] == 0 and value["complete"] is True
        counts = Counter(row["source_name"] for row in expected)
        assert len(value["source_names"]) == 3
        assert {item["source_name"]: item["count"] for item in value["source_counts"]} == dict(counts)
        assert value["media_without_text"] == 1
        assert value["items"][0]["published_at"] == "2026-12-30 10:59:00"
        assert value["items"][1]["published_at"] == "2026-12-30 10:58:01.123456"
        assert value["items"][2]["published_at"] == "2026-12-30 10:57:00+02:00"
        assert value["items"][3]["published_at"] is None
        assert value["stored_date_span"] == {
            "min": expected[-1]["published_at"], "max": expected[0]["published_at"], "basis": "stored_database_order",
        }
        assert "items" not in report["streams"][stream]
    assert connection.rows == originals, "Export must not mutate supplied source observations"
    report_text = json.dumps(report, ensure_ascii=False)
    assert "RAW_SAMPLE_" not in report_text
    assert "Человек работал" not in report_text
    assert password not in report_text and host not in report_text
    assert not list(tmp_path.glob(".collector-sample-*.tmp"))


def test_a_short_stream_is_reported_without_inventing_forty_rows_or_all_channel_coverage(exporter, tmp_path):
    rows = {"ru": source_rows("ru", 3), "ua": []}
    connection = ConnectionDouble(rows=rows)
    output = tmp_path / "short-sample.json"
    report = exporter.export_sample(env_file=settings_file(tmp_path), profile="ruanal", output_path=output, connection_factory=connection.factory)
    payload = json.loads(output.read_text(encoding="utf-8"))
    assert payload["requested_total_count"] == 40
    assert payload["total_count"] == report["total_count"] == 3
    assert payload["complete"] is report["complete"] is False
    for stream, actual, missing in (("ru", 3, 17), ("ua", 0, 20)):
        value = payload["streams"][stream]
        assert value["actual_count"] == value["count"] == len(value["items"]) == actual
        assert value["shortfall"] == missing and value["complete"] is False
        assert value["warnings"]
        assert sum(item["count"] for item in value["source_counts"]) == actual
    assert payload["streams"]["ua"]["source_names"] == []
    assert payload["streams"]["ua"]["stored_date_span"] == {"min": None, "max": None, "basis": "stored_database_order"}


@pytest.mark.parametrize("kind", ["file", "symlink"])
def test_existing_output_or_symlink_is_refused_before_any_source_connection(exporter, tmp_path, kind):
    target = tmp_path / "original.json"
    target.write_text("PRESERVE_EXISTING_CONTENT", encoding="utf-8")
    output = target
    if kind == "symlink":
        output = tmp_path / "sample.json"
        output.symlink_to(target)
    connection = ConnectionDouble()
    with pytest.raises(exporter.SampleExportError) as failure:
        exporter.export_sample(env_file=settings_file(tmp_path), profile="ruanal", output_path=output, connection_factory=connection.factory)
    assert failure.value.code == "output_exists"
    assert not connection.factory_calls
    assert target.read_text(encoding="utf-8") == "PRESERVE_EXISTING_CONTENT"
    if kind == "symlink":
        assert output.is_symlink()


def test_file_created_after_initial_check_is_not_overwritten(exporter, tmp_path):
    output = tmp_path / "competing-sample.json"
    connection = ConnectionDouble()

    def competing_writer(**kwargs):
        output.write_text("COMPETING_PRIVATE_RESULT", encoding="utf-8")
        return connection.factory(**kwargs)

    with pytest.raises(exporter.SampleExportError) as failure:
        exporter.export_sample(env_file=settings_file(tmp_path), profile="ruanal", output_path=output, connection_factory=competing_writer)
    assert failure.value.code == "output_exists"
    assert output.read_text(encoding="utf-8") == "COMPETING_PRIVATE_RESULT"
    assert connection.closed
    assert not list(tmp_path.glob(".collector-sample-*.tmp"))


@pytest.mark.parametrize("failure_stage", ["connection", "second_query"])
def test_cli_source_failure_is_credential_free_and_leaves_no_partial_sample(exporter, tmp_path, monkeypatch, capsys, failure_stage):
    private = "mysql://PRIVATE_USER:PRIVATE_PASSWORD@PRIVATE_HOST/PRIVATE_DATABASE; RAW_SOURCE_TEXT"
    connection = ConnectionDouble(fail_stream="ua", private_error=private)

    def failed_factory(**kwargs):
        if failure_stage == "connection":
            raise RuntimeError(private)
        return connection.factory(**kwargs)

    monkeypatch.setattr(exporter, "_default_connection", failed_factory)
    output = tmp_path / "failed-sample.json"
    status = exporter.main(["--env-file", str(settings_file(tmp_path)), "--profile", "ruanal", "--output", str(output)])
    captured = capsys.readouterr()
    assert status == 1
    assert captured.out == ""
    error = json.loads(captured.err)
    assert error["error"] == "source_read_failed"
    assert "Не вдалося прочитати обидві таблиці" in error["message"]
    assert all(marker not in captured.err for marker in ("PRIVATE_", "RAW_SOURCE_TEXT", "Traceback", "private-ru-"))
    assert not output.exists()
    assert not list(tmp_path.glob(".collector-sample-*.tmp"))
    if failure_stage == "second_query":
        assert connection.closed and len(connection.statements) == 2
