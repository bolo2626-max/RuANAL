#!/usr/bin/env python3
"""Export bounded source observations without importing or starting the app.

Only the two fixed SELECT statements below are sent by this script. It does not
call the collector writer, create tables, import observations, or invoke a model.
Configuration and exceptions are never printed. Tests can inject a connection
factory; importing this module does not load .env or open a connection.
"""

from __future__ import annotations

import argparse
from collections import Counter
from datetime import date, datetime, time, timezone
from decimal import Decimal
import io
import json
import os
from pathlib import Path
import sys
from typing import Any, Callable
from uuid import uuid4


LIMIT_PER_TABLE = 20
TABLES = {"ru": "content_items_ru", "ua": "content_items_ua"}
SELECTS = {
    "ru": "SELECT * FROM content_items_ru ORDER BY published_at DESC, id DESC LIMIT %s",
    "ua": "SELECT * FROM content_items_ua ORDER BY published_at DESC, id DESC LIMIT %s",
}
# These are the source fields read by RuANAL and/or written by TeleParser. Extra
# database columns are not exported. Optional fields are included only when the
# actual query description contains them; no schema or values are invented.
SOURCE_FIELDS = (
    "id", "source_type", "source_id", "source_name", "external_id", "grouped_id",
    "title", "text", "url", "published_at", "fetched_at", "content_type",
    "media_json", "media_count", "content_hash", "metadata",
)
REQUIRED_FIELDS = {"id", "source_type", "source_name", "text", "url", "published_at"}
PROFILES = {
    "ruanal": {"host": "MYSQL_HOST", "port": "MYSQL_PORT", "user": "MYSQL_USER",
               "password": "MYSQL_PASSWORD", "database": "MYSQL_DATABASE"},
    "teleparser": {"host": "DB_HOST", "port": "DB_PORT", "user": "DB_USER",
                   "password": "DB_PASSWORD", "database": "DB_NAME"},
}
TIME_POLICY = {
    "source_dates": "stored_values_without_timezone_conversion",
    "event_time_inferred": False,
    "note": "Дати джерел збережено як повернула база, без перетворення часового поясу. "
            "Час публікації не вважається часом події.",
}


class SampleExportError(Exception):
    """An allowlisted code and a safe Ukrainian message, with no raw cause."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code, self.message = code, message


def _read_profile(env_file: str | Path, profile: str) -> dict[str, Any]:
    fields = PROFILES.get(profile)
    if fields is None:
        raise SampleExportError("profile_invalid", "Виберіть профіль ruanal або teleparser.")
    try:
        from dotenv import dotenv_values
        from dotenv.parser import parse_stream
    except ImportError:
        raise SampleExportError("dependency_missing", "Не знайдено python-dotenv. Запустіть скрипт у віртуальному середовищі RuANAL.") from None
    try:
        contents = Path(env_file).expanduser().read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError, ValueError):
        raise SampleExportError("env_unreadable", "Не вдалося прочитати вказаний файл налаштувань. Перевірте шлях і права доступу.") from None
    try:
        # Validate first so dotenv does not emit its own untranslated warnings.
        if any(binding.error for binding in parse_stream(io.StringIO(contents))):
            raise ValueError("dotenv syntax")
        values = dotenv_values(stream=io.StringIO(contents), interpolate=False)
    except Exception:
        raise SampleExportError("env_invalid", "Файл налаштувань має неправильний формат .env. Його вміст не виконували як команду.") from None

    settings: dict[str, Any] = {}
    missing = []
    for argument, name in fields.items():
        value = values.get(name)
        if argument == "port" and value is None:
            value = "3306"
        if value is None or (argument != "password" and not value.strip()):
            missing.append(name)
        else:
            settings[argument] = value if argument == "password" else value.strip()
    if missing:
        raise SampleExportError("env_fields_missing", "Заповніть поля вибраного профілю: " + ", ".join(missing) + ".")
    try:
        settings["port"] = int(settings["port"])
        if not 1 <= settings["port"] <= 65535:
            raise ValueError("port range")
    except (ValueError, TypeError):
        raise SampleExportError("env_port_invalid", "Порт у полі " + fields["port"] + " має бути цілим числом від 1 до 65535.") from None
    return settings


def _default_connection(**settings):
    try:
        import pymysql
    except ImportError:
        raise SampleExportError("dependency_missing", "Не знайдено PyMySQL. Запустіть скрипт у віртуальному середовищі RuANAL.") from None
    return pymysql.connect(cursorclass=pymysql.cursors.DictCursor, **settings)


def _json_value(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, datetime):
        return value.isoformat(sep=" ")
    if isinstance(value, (date, time)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, bytes):
        return value.decode("utf-8")
    if isinstance(value, list):
        return [_json_value(item) for item in value]
    if isinstance(value, dict):
        return {key: _json_value(item) for key, item in value.items()}
    raise SampleExportError("source_value_invalid", "Джерело містить значення, яке не вдалося зберегти без втрат. Файл не створено.")


def _has_media(row: dict[str, Any]) -> bool:
    try:
        if int(row.get("media_count") or 0) > 0:
            return True
    except (ValueError, TypeError):
        pass
    media = row.get("media_json")
    if isinstance(media, str):
        try:
            media = json.loads(media)
        except ValueError:
            return bool(media.strip())
    return bool(media)


def _stream_document(stream: str, cursor) -> dict[str, Any]:
    table = TABLES[stream]
    cursor.execute(SELECTS[stream], (LIMIT_PER_TABLE,))
    source_rows = cursor.fetchall()[:LIMIT_PER_TABLE]
    available = {column[0] for column in cursor.description or []}
    missing = REQUIRED_FIELDS - available
    if missing:
        raise SampleExportError("source_schema_mismatch", f"У таблиці {table} бракує очікуваних полів: " + ", ".join(sorted(missing)) + ". Файл не створено.")
    columns = [field for field in SOURCE_FIELDS if field in available]
    items = [{field: _json_value(row.get(field)) for field in columns} for row in source_rows]
    counts = Counter(item["source_name"] for item in items)
    ordered_sources = sorted(counts, key=lambda value: (value is None, str(value)))
    actual = len(items)
    media_without_text = sum(
        _has_media(item) and not str(item.get("text") or item.get("title") or "").strip()
        for item in items
    )
    # The database already ordered these values. Keep its first/last non-null
    # values; do not guess a timezone or reinterpret mixed historical dates.
    dates = [item["published_at"] for item in items if item["published_at"] is not None]
    minimum, maximum = (dates[-1], dates[0]) if dates else (None, None)
    warnings = []
    if actual < LIMIT_PER_TABLE:
        warnings.append(f"У таблиці {table} знайдено {actual} із запитаних {LIMIT_PER_TABLE} записів.")
    if media_without_text:
        warnings.append(f"Записів із медіа без тексту й заголовка: {media_without_text}. Медіафайли не переглядалися й не завантажувалися.")
    if len(dates) < actual:
        warnings.append("Частина записів не має дати публікації. Відсутні дати не заповнювалися.")
    return {
        "table": table, "columns": columns,
        "requested_count": LIMIT_PER_TABLE, "actual_count": actual, "count": actual,
        "complete": actual == LIMIT_PER_TABLE, "shortfall": LIMIT_PER_TABLE - actual,
        "source_names": [name for name in ordered_sources if name is not None],
        "source_counts": [{"source_name": name, "count": counts[name]} for name in ordered_sources],
        "stored_date_span": {"min": minimum, "max": maximum, "basis": "stored_database_order"},
        "published_at_min": minimum, "published_at_max": maximum,
        "media_without_text": media_without_text, "warnings": warnings, "items": items,
    }


def _private_write(path: Path, payload: dict[str, Any]) -> None:
    temporary = None
    try:
        document = json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        temporary = path.parent / (".collector-sample-" + uuid4().hex + ".tmp")
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
        descriptor = os.open(temporary, flags, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as target:
            os.fchmod(target.fileno(), 0o600)
            target.write(document)
            target.flush()
            os.fsync(target.fileno())
        # A same-directory hard link publishes the completed file atomically.
        # Unlike rename/replace it cannot overwrite an existing file or symlink.
        os.link(temporary, path)
    except FileExistsError:
        raise SampleExportError("output_exists", "Файл уже існує. Виберіть нову назву; наявний файл не змінено.") from None
    except (OSError, ValueError, TypeError, UnicodeError):
        raise SampleExportError("output_failed", "Не вдалося зберегти JSON. Перевірте каталог і права доступу. Наявні файли не перезаписувалися.") from None
    finally:
        if temporary is not None:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass


def export_sample(*, env_file: str | Path, profile: str, output_path: str | Path | None = None,
                  connection_factory: Callable[..., Any] | None = None) -> dict[str, Any]:
    """Read both source tables, write one private sample, return a text-free report."""
    if output_path is None:
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        output = Path(__file__).resolve().parents[1] / "data" / f"collector-sample-{stamp}-{uuid4().hex[:8]}.json"
    else:
        output = Path(output_path).expanduser().absolute()
    if os.path.lexists(output):
        raise SampleExportError("output_exists", "Файл уже існує. Виберіть нову назву; наявний файл не змінено.")
    settings = _read_profile(env_file, profile)
    connect = connection_factory or _default_connection
    connection = None
    try:
        connection = connect(**settings, charset="utf8mb4", autocommit=True,
                             connect_timeout=5, read_timeout=15, write_timeout=15, local_infile=False)
        with connection.cursor() as cursor:
            streams = {stream: _stream_document(stream, cursor) for stream in TABLES}
    except SampleExportError:
        raise
    except Exception:
        raise SampleExportError("source_read_failed", "Не вдалося прочитати обидві таблиці. Перевірте підключення, назви таблиць і права на читання. Файл не створено.") from None
    finally:
        if connection is not None:
            try:
                connection.close()
            except Exception:
                pass
    total = sum(value["actual_count"] for value in streams.values())
    payload = {
        "format_version": "ruanal-collector-sample-v1",
        "exported_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "source_profile": profile, "limit_per_table": LIMIT_PER_TABLE,
        "requested_total_count": LIMIT_PER_TABLE * len(TABLES), "total_count": total,
        "complete": all(value["complete"] for value in streams.values()),
        "time_policy": TIME_POLICY, "streams": streams,
    }
    _private_write(output, payload)
    return {
        "output_path": str(output), "requested_total_count": payload["requested_total_count"],
        "total_count": total, "complete": payload["complete"], "time_policy": dict(TIME_POLICY),
        "streams": {stream: {key: value for key, value in data.items() if key != "items"}
                    for stream, data in streams.items()},
    }


class UkrainianArgumentParser(argparse.ArgumentParser):
    def format_usage(self):
        return super().format_usage().replace("usage: ", "Використання: ", 1)

    def format_help(self):
        return super().format_help().replace("usage: ", "Використання: ", 1)

    def error(self, message):
        self.print_usage(sys.stderr)
        self.exit(2, "Помилка параметрів. Укажіть --env-file ШЛЯХ і --profile ruanal або teleparser. Довідка: --help.\n")


def main(argv: list[str] | None = None) -> int:
    parser = UkrainianArgumentParser(
        description="Зберегти до 20 останніх записів RU і до 20 UA з MySQL у закритий JSON-файл.",
        add_help=False,
        usage="%(prog)s --env-file ШЛЯХ --profile {ruanal,teleparser} [--output ФАЙЛ]",
    )
    parser._positionals.title = "Аргументи"
    parser._optionals.title = "Параметри"
    parser.add_argument("-h", "--help", action="help", help="Показати цю довідку й завершити роботу.")
    parser.add_argument("--env-file", required=True, metavar="ШЛЯХ", help="Явний шлях до .env потрібного проєкту. Файл не виконується як команда.")
    parser.add_argument("--profile", required=True, choices=tuple(PROFILES), help="ruanal: MYSQL_*; teleparser: DB_*. Профілі не змішуються.")
    parser.add_argument("--output", metavar="ФАЙЛ", help="Новий JSON-файл. Типово: data/collector-sample-<час>-<ідентифікатор>.json.")
    args = parser.parse_args(argv)
    try:
        report = export_sample(env_file=args.env_file, profile=args.profile, output_path=args.output)
    except SampleExportError as error:
        print(json.dumps({"error": error.code, "message": error.message}, ensure_ascii=False), file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("Операцію перервано. Перевірте, чи файл уже збережено.", file=sys.stderr)
        return 130
    except Exception:
        print("Не вдалося завершити експорт. Перевірте параметри й права доступу. Подробиці підключення не виводяться.", file=sys.stderr)
        return 1
    message = f"Збережено {report['total_count']} із {report['requested_total_count']} запитаних записів."
    print(json.dumps({"message": message, **report}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
