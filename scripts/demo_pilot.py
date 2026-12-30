#!/usr/bin/env python3
"""Exercise the complete synthetic editorial pilot over its running HTTP API.

Usage: python scripts/demo_pilot.py --base-url http://127.0.0.1:8000

Requires explicit demo mode and an empty demo workspace. It does not reset or
delete existing data. Successful execution leaves E1 withdrawn and E2/E3
published. Only observed revisions, counters and HTTP statuses go to stdout;
source bodies, passwords and session tokens are never printed.

The expected source associations below describe the scripted editor's decisions
for fictional inputs. They are not used by the application's matching engine.
Only Python's standard library is needed by this script.
"""

from __future__ import annotations

import argparse
from copy import deepcopy
from http.cookiejar import CookieJar
import json
import sys
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlsplit
from urllib.request import HTTPCookieProcessor, Request, build_opener


INITIAL_MEMBERSHIP = {
    "E1": {"P01", "P02", "P03", "P04"},
    "E2": {"P06", "P07", "P08"},
    "E3": {"P05"},
}
INITIAL_RELATIONS = {"E1": "contradicts", "E2": "agrees", "E3": "missing"}
INITIAL_SUMMARIES = {
    "E1": "Синтетический пример. Об утреннем событии на 08:00 UTC сообщаются два разных числа: 2 и 3 закрытых входа. Перепечатка и перевод исходного сообщения относятся к одной цепочке происхождения. Достоверность числа не установлена.",
    "E2": "Синтетический пример. Сообщения о плановой проверке турникетов на 14:00 UTC содержат число 2 закрытых входа. Перевод относится к той же цепочке, что и исходное сообщение. Совпадение сообщений не подтверждает факт автоматически.",
    "E3": "Синтетический пример. Есть сообщение об открытии читального зала в 12:00 UTC. В обработанной учебной выборке UA сопоставимое сообщение отсутствует.",
}
LATEST_E1_CLAIMS = {"P04-claim-1", "P09-claim-1", "P10-claim-1"}
PRIVATE_KEYS = {
    "raw_text", "raw_url", "raw_media", "raw_media_urls", "media_json", "media_url",
    "claim_id", "source_id", "chain_basis", "source_metadata", "provenance",
    "messages", "candidates", "draft", "history", "csrf_token",
}


class DemoError(Exception):
    """A concise failure that may safely be reported without response bodies."""


def require(condition: bool, message: str) -> None:
    if not condition:
        raise DemoError(message)


def assert_public(value: Any) -> None:
    serialized = json.dumps(value, ensure_ascii=False)
    require(
        "EDITOR_ONLY_" not in serialized
        and "synthetic.invalid" not in serialized
        and "СИНТЕТИЧЕСКИЙ ИСХОДНИК" not in serialized,
        "В журналистском ответе обнаружены признаки редакционного исходника.",
    )

    def visit(node: Any) -> None:
        if isinstance(node, dict):
            require(not (set(node) & PRIVATE_KEYS), "Журналистский ответ содержит внутренние поля.")
            for child in node.values():
                visit(child)
        elif isinstance(node, list):
            for child in node:
                visit(child)

    visit(value)


class ApiClient:
    def __init__(self, base_url: str):
        self.base_url = base_url.rstrip("/")
        self.opener = build_opener(HTTPCookieProcessor(CookieJar()))
        self.csrf_token: str | None = None

    def call(self, method: str, path: str, payload: dict[str, Any] | None = None, *, expected: int = 200) -> Any:
        headers = {"Accept": "application/json", "Cache-Control": "no-store"}
        body = None
        if payload is not None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"
        if self.csrf_token and method not in {"GET", "HEAD", "OPTIONS"}:
            headers["X-CSRF-Token"] = self.csrf_token
        request = Request(self.base_url + path, data=body, headers=headers, method=method)
        try:
            try:
                response = self.opener.open(request, timeout=15)
            except HTTPError as error:
                response = error
            with response:
                status = response.code
                response_headers = response.headers
                content = response.read()
        except (URLError, TimeoutError, OSError) as error:
            raise DemoError("Не удалось обратиться к API; проверьте адрес и запущенный сервер.") from error

        require(status == expected, f"{method} {path}: ожидался HTTP {expected}, получен {status}.")
        require("no-store" in response_headers.get("Cache-Control", "").lower(), f"{method} {path}: отсутствует Cache-Control: no-store.")
        try:
            result = json.loads(content)
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise DemoError(f"{method} {path}: API вернул ответ вне JSON-контракта.") from error
        if expected != 200:
            require(isinstance(result, dict) and "card" not in result, "Ответ об отказе не должен содержать карточку.")
            assert_public(result)
        return result

    def login(self, username: str) -> None:
        data = self.call("POST", "/api/login", {"username": username, "password": f"{username}-demo"})
        require(data.get("demo_mode") is True, "Вход разрешён только в явно включённом демонстрационном режиме.")
        require(data.get("user", {}).get("role") == username, "API вернул неожиданную роль демонстрационной учётной записи.")
        self.csrf_token = data.get("csrf_token")
        require(isinstance(self.csrf_token, str) and bool(self.csrf_token), "API не выдал CSRF-токен сессии.")


def get_event(editor: ApiClient, event_id: str) -> dict[str, Any]:
    return editor.call("GET", f"/api/editor/events/{quote(event_id, safe='')}")


def confirm_links(editor: ApiClient, event_id: str, expected_messages: set[str]) -> dict[str, Any]:
    current = get_event(editor, event_id)
    require(current.get("synthetic") is True, "Редакционное событие должно быть явно синтетическим.")
    actual = {candidate["message_id"] for candidate in current["candidates"]}
    require(actual == expected_messages, f"{event_id}: предложенные связи не совпадают с контрольным сценарием.")
    for candidate in current["candidates"]:
        if candidate["status"] == "confirmed":
            continue
        current = editor.call("POST", f"/api/editor/candidates/{quote(candidate['id'], safe='')}/decision", {
            "expected_version": current["working_version"],
            "status": "confirmed",
            "reason": "Явное редакционное решение в вымышленном контрольном сценарии: проверены время, место и предмет сообщения.",
        })
    return current


def review(editor: ApiClient, current: dict[str, Any], *, relation: str, summary: str, selected_claims: set[str] | None = None) -> dict[str, Any]:
    draft = deepcopy(current["draft"])
    require(bool(draft["items"]), "Для редакционной проверки отсутствуют пункты сравнения.")
    for item in draft["items"]:
        item["relation"] = relation
        item["verification"] = "unverified"
        item["evidence_note"] = ""
        if selected_claims is not None:
            for side in ("ru", "ua"):
                item[side] = [row for row in item[side] if row["claim_id"] in selected_claims]
    if selected_claims is not None:
        actual = {row["claim_id"] for item in draft["items"] for side in ("ru", "ua") for row in item[side]}
        require(actual == selected_claims, "Для исправленной версии отсутствуют ожидаемые утверждения источников.")
    draft["summary"] = summary
    draft["delivery_class"] = "PERSONAL_SUMMARY"
    return editor.call("PUT", f"/api/editor/events/{current['id']}/draft", {
        "expected_version": current["working_version"], **draft,
    })


def approve(editor: ApiClient, current: dict[str, Any]) -> dict[str, Any]:
    return editor.call("POST", f"/api/editor/events/{current['id']}/approve", {
        "expected_version": current["working_version"],
    })


def publish(editor: ApiClient, current: dict[str, Any], key: str) -> dict[str, Any]:
    return editor.call("POST", f"/api/editor/events/{current['id']}/publish", {
        "expected_version": current["working_version"], "idempotency_key": key,
    })


def get_card(journalist: ApiClient, event_id: str) -> dict[str, Any]:
    result = journalist.call("GET", f"/api/journalist/cards/{event_id}")
    assert_public(result)
    card = result["card"]
    require(card["synthetic"] is True, "Журналистская карточка должна быть явно синтетической.")
    require(result["lease"]["revision"] == card["revision"], "Разрешение просмотра относится к другой версии.")
    require(all(item["verification"] == "unverified" for item in card["items"]), "Согласие источников не должно автоматически подтверждать факт.")
    return card


def counters(card: dict[str, Any]) -> dict[str, int]:
    return {name: card[name] for name in ("revision", "publication_count", "chain_count")}


def run(base_url: str) -> dict[str, Any]:
    editor = ApiClient(base_url)
    config = editor.call("GET", "/api/config")
    require(config.get("demo_mode") is True, "Сценарий разрешён только при явном RUANAL_DEMO_MODE=1.")
    editor.login("editor")
    workspace = editor.call("GET", "/api/editor/workspace")
    require(workspace.get("synthetic") is True, "Рабочее пространство не помечено как синтетическое.")
    for row in workspace["events"]:
        require(
            row.get("published_version") is None and row.get("publication_status") not in {"published", "withdrawn", "revoked"},
            "Уже есть опубликованные или отозванные события. Используйте свежую демонстрационную базу; существующие данные не удалены.",
        )
    require(
        not workspace["events"] and not workspace["candidates"] and workspace.get("source_status", {}).get("message_count", 0) == 0,
        "Для воспроизводимого сценария нужна пустая демонстрационная база; существующие черновики и исходники не изменены.",
    )

    journalist = ApiClient(base_url)
    journalist.login("journalist")
    imported = editor.call("POST", "/api/editor/demo/import", {"stage": "initial"})
    require(imported["import"]["inserted_messages"] == 8 and imported["import"]["inserted_events"] == 3, "Первоначальный импорт должен добавить 8 сообщений и 3 события.")
    require({row["id"] for row in imported["events"]} == set(INITIAL_MEMBERSHIP), "Первоначальный импорт создал неожиданный набор событий.")
    initial_cards = {}
    for event_id in ("E1", "E2", "E3"):
        current = confirm_links(editor, event_id, INITIAL_MEMBERSHIP[event_id])
        current = review(editor, current, relation=INITIAL_RELATIONS[event_id], summary=INITIAL_SUMMARIES[event_id])
        current = approve(editor, current)
        publish(editor, current, f"http-demo-{event_id}-initial")
        initial_cards[event_id] = get_card(journalist, event_id)

    first = deepcopy(initial_cards["E1"])
    require((first["publication_count"], first["chain_count"]) == (4, 2), "Первоначальная карточка E1 должна содержать 4 публикации и 2 цепочки.")
    require(len(first["items"][0]["ua"]) == 2, "В UA должны быть видны и перевод исходного числа, и другое сообщение.")
    require(all(item["ua"] == [] and item["relation"] == "missing" for item in initial_cards["E3"]["items"]), "Непарному событию нельзя добавлять вымышленную пару.")
    journalist.call("GET", "/api/editor/raw/P01", expected=403)
    journalist.call("GET", "/api/editor/events/E1", expected=403)

    late = editor.call("POST", "/api/editor/demo/import", {"stage": "late"})
    require(late["import"]["inserted_messages"] == 2 and late["import"]["inserted_events"] == 0, "Поздние материалы должны дополнить существующее событие двумя сообщениями.")
    require(get_card(journalist, "E1") == first, "Поздний импорт изменил уже опубликованный снимок.")
    current = confirm_links(editor, "E1", INITIAL_MEMBERSHIP["E1"] | {"P09", "P10"})
    current = review(
        editor, current, relation="agrees", selected_claims=LATEST_E1_CLAIMS,
        summary="Синтетический пример. Источник исправил первоначальное число 2: на 08:00 UTC 7 декабря он сообщает о 3 закрытых входах. Второй источник также сообщил о 3. Перевод исправления не создаёт новую цепочку; достоверность числа не подтверждена автоматически.",
    )
    require(get_card(journalist, "E1") == first, "Редакционная правка нового черновика изменила опубликованный снимок.")
    current = approve(editor, current)
    require(get_card(journalist, "E1") == first, "Одно утверждение новой версии не должно подменять опубликованную карточку.")
    current = publish(editor, current, "http-demo-E1-correction")
    second = get_card(journalist, "E1")
    require(second["revision"] != first["revision"], "Исправление должно иметь отдельную опубликованную версию.")
    require((second["publication_count"], second["chain_count"]) == (3, 2), "Исправленная карточка E1 должна ссылаться на 3 публикации из 2 цепочек.")
    require(len(get_event(editor, "E1")["messages"]) == 6, "Первоначальные исходники должны сохраняться у редактора.")
    journalist.call("POST", "/api/journalist/cards/E1/lease", {"revision": first["revision"]}, expected=409)

    editor.call("POST", "/api/editor/events/E1/revoke", {
        "expected_version": current["working_version"],
        "reason": "Плановый отзыв в явно вымышленном HTTP-сценарии пилота.",
    })
    journalist.call("GET", "/api/journalist/cards/E1", expected=410)
    journalist.call("GET", f"/api/journalist/cards/E1?revision={first['revision']}", expected=410)
    journalist.call("POST", "/api/journalist/cards/E1/lease", {"revision": second["revision"]}, expected=410)
    remaining = journalist.call("GET", "/api/journalist/cards")
    assert_public(remaining)
    remaining_ids = sorted(row["id"] for row in remaining["items"])
    require(remaining_ids == ["E2", "E3"], "После отзыва E1 должны оставаться только опубликованные E2 и E3.")
    require(get_card(journalist, "E2") == initial_cards["E2"] and get_card(journalist, "E3") == initial_cards["E3"], "Исправление или отзыв E1 изменили другие карточки.")

    return {
        "ok": True,
        "synthetic": True,
        "initial_import": {"messages": 8, "events": 3},
        "initial_cards": {event_id: counters(card) for event_id, card in initial_cards.items()},
        "late_import": {"messages": 2, "new_events": 0, "published_snapshot_unchanged": True},
        "correction": {**counters(second), "draft_and_approval_kept_previous_snapshot": True},
        "http_checks": {
            "old_lease": 409,
            "journalist_raw": 403,
            "journalist_editor_draft": 403,
            "withdrawn_card": 410,
            "withdrawn_previous_revision": 410,
            "withdrawn_lease": 410,
        },
        "cache_control_no_store": True,
        "remaining_cards": remaining_ids,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Воспроизвести синтетический редакционный пилот на свежей demo DB.")
    parser.add_argument("--base-url", default="http://127.0.0.1:8000", help="Адрес уже запущенного API (по умолчанию %(default)s)")
    args = parser.parse_args(argv)
    parsed = urlsplit(args.base_url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc or parsed.username or parsed.password or parsed.query or parsed.fragment:
        parser.error("--base-url должен быть HTTP(S)-адресом без пароля, query и fragment")
    try:
        result = run(args.base_url)
    except DemoError as error:
        print(json.dumps({"ok": False, "error": str(error)}, ensure_ascii=False, indent=2), file=sys.stderr)
        return 1
    except (KeyError, TypeError, ValueError):
        print(json.dumps({"ok": False, "error": "Структура ответа API не соответствует контракту пилота."}, ensure_ascii=False, indent=2), file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
