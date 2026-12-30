#!/usr/bin/env python3
"""Demonstrate the fictional investigation-to-article workflow over real HTTP.

Run against an explicitly enabled demo instance with no existing casework:
    python scripts/demo_investigation.py --base-url http://127.0.0.1:18081

The script uses two cookie jars, never resets a database, and refuses an occupied
casework workspace. It leaves the main case withdrawn and the dependent article
closed to its journalist. Only IDs, observed versions and checks go to stdout;
no raw material, passwords, cookies or article bodies are printed.

The source set contains a TEXT DESCRIPTION of a fictional video, not a video
file. Editorial decisions below do not claim that anyone watched a real video.
Only Python's standard library is required.
"""

from __future__ import annotations

import argparse
from copy import deepcopy
import json
import sys
from typing import Any
from urllib.parse import urlsplit

from demo_pilot import ApiClient, DemoError, require


INITIAL_MEMBERS = {"I01", "I02", "I03", "I04", "I05"}
PRIVATE_KEYS = {
    "raw_text", "raw_url", "raw_media", "media_json", "media_url", "media_path",
    "source_metadata", "source_id", "source_claim_ids", "message_id", "raw_claim_id",
    "raw_claim_ids", "provenance", "chain_basis", "csrf_token",
}


def assert_permitted(value: Any) -> None:
    encoded = json.dumps(value, ensure_ascii=False)
    require(not any(marker in encoded for marker in ("EDITOR_ONLY_", "PRIVATE_SOURCE_", "synthetic.invalid")),
            "В разрешённом ответе обнаружен закрытый маркер исходника.")

    def visit(node: Any) -> None:
        if isinstance(node, dict):
            require(not (set(node) & PRIVATE_KEYS), "Разрешённый ответ содержит закрытые поля исходника.")
            for child in node.values():
                visit(child)
        elif isinstance(node, list):
            for child in node:
                visit(child)

    visit(value)


def case_detail(editor: ApiClient, case_id: str) -> dict:
    return editor.call("GET", f"/api/editor/cases/{case_id}")


def public_case(journalist: ApiClient, case_id: str) -> dict:
    value = journalist.call("GET", f"/api/journalist/cases/{case_id}")
    assert_permitted(value)
    require(value["case"]["revision"] == value["lease"]["revision"], "Разрешение просмотра относится к другой версии разбора.")
    return value["case"]


def article_detail(actor: ApiClient, article_id: str, *, role: str = "journalist") -> dict:
    value = actor.call("GET", f"/api/{role}/articles/{article_id}")
    if role == "journalist":
        assert_permitted(value)
    require(value["article"]["working_version"] == value["lease"]["revision"], "Разрешение просмотра относится к другой версии материала.")
    return value["article"]


def confirm_and_review(editor: ApiClient, current: dict, *, late: bool = False) -> dict:
    wanted = INITIAL_MEMBERS | ({"I09", "I10"} if late else set())
    for link in list(current["links"]):
        status = "confirmed" if link["message_id"] in wanted else "rejected"
        if link["status"] == status and (status != "confirmed" or link["kind"] == "about_event"):
            continue
        current = editor.call("POST", f"/api/editor/cases/{current['id']}/links/{link['id']}", {
            "expected_version": current["working_version"], "status": status, "kind": "about_event",
            "reason": "Ручное решение по вымышленному контрольному набору: проверена область сообщения и связь с эпизодом.",
        })
    draft = deepcopy(current["draft"])
    draft["title"] = "Учебный разбор утверждений о записи у остановки"
    draft["summary"] = (
        "В учебной выборке сопоставлены сообщения о записи и утверждения о характере цели и принадлежности человека. "
        "Настоящего видео в наборе нет; основания ряда утверждений не представлены."
        + (" Учтено позднее редакционное уточнение." if late else "")
    )
    draft["context_limitations"] = "Весь пример вымышленный. Доступны текстовые описания, не просмотренное видео."
    draft["unknowns"] = "Личность, гражданский статус человека и атрибуция атаки не установлены."
    require(bool(draft["evidence"]) and bool(draft["claims"]), "Для проверки отсутствуют материалы или отдельные утверждения.")
    for material in draft["evidence"]:
        material["limitations"] = material.get("limitations") or "Учебный источник; содержание требует проверки в пределах описания."
    for claim in draft["claims"]:
        text = claim["text"].casefold()
        allegation = "работал" in text or "служил" in text or "военн" in text
        claim["verdict"] = "unsupported" if allegation else "insufficient"
        claim["explanation"] = (
            "В проверенной учебной выборке подтверждений этого утверждения не найдено. Это не доказывает его ложность."
            if allegation else
            "Представлено только учебное текстовое описание; его недостаточно для проверки факта по видеозаписи."
        )
        claim["limitations"] = "Вывод ограничен перечисленными материалами; реальное видео не исследовалось."
        claim["next_step"] = "Получить исходный материал и независимо проверить место, время и относящиеся к тезису сведения."
        claim["evidence_links"] = [{
            "evidence_id": draft["evidence"][0]["id"], "relation": "context",
            "explanation": "Материал задаёт контекст проверки, но не устанавливает истинность данного тезиса.",
        }]
    return editor.call("PUT", f"/api/editor/cases/{current['id']}/draft", {
        "expected_version": current["working_version"], **draft,
    })


def approve_case(editor: ApiClient, current: dict) -> dict:
    return editor.call("POST", f"/api/editor/cases/{current['id']}/approve", {
        "expected_version": current["working_version"],
    })


def publish_case(editor: ApiClient, current: dict, key: str) -> dict:
    return editor.call("POST", f"/api/editor/cases/{current['id']}/publish", {
        "expected_version": current["working_version"], "idempotency_key": key,
    })


def approve_material(editor: ApiClient, journalist: ApiClient, article: dict) -> dict:
    article = journalist.call("POST", f"/api/journalist/articles/{article['id']}/submit", {
        "expected_version": article["working_version"],
    })["article"]
    sections = ["title", "lead"] + [block["id"] for block in article["document"]["blocks"]]
    article = editor.call("POST", f"/api/editor/articles/{article['id']}/review", {
        "expected_version": article["working_version"],
        "reviews": [{"section_id": section, "status": "reviewed", "note": "Формулировка сверена с разрешённым основанием и его ограничениями."} for section in sections],
        "decision": "review", "note": "Контрольная проверка вымышленного материала.",
    })["article"]
    article = editor.call("POST", f"/api/editor/articles/{article['id']}/approve", {
        "expected_version": article["working_version"],
    })["article"]
    require(article["review_status"] == "approved", "Материал не прошёл отдельное редакционное утверждение.")
    return article


def run(base_url: str) -> dict:
    editor, journalist = ApiClient(base_url), ApiClient(base_url)
    editor.login("editor")
    journalist.login("journalist")
    require(editor.call("GET", "/api/editor/cases")["items"] == [],
            "Сквозная демонстрация требует отдельного экземпляра без существующих разборов; данные не изменены.")
    require(journalist.call("GET", "/api/journalist/articles")["items"] == [],
            "В экземпляре уже есть материалы; используйте новые тестовые базы.")
    require(editor.call("GET", "/api/editor/casework/feed")["items"] == [],
            "В экземпляре уже есть исходные сообщения; используйте отдельные новые тестовые базы. Данные не изменены.")
    feed = editor.call("POST", "/api/editor/casework/demo/import", {"stage": "initial"})
    require(feed["synthetic"] is True and len(feed["items"]) == 8, "Учебная лента не соответствует контрольному набору.")
    started = editor.call("POST", "/api/editor/cases/from-message", {
        "message_id": "I01", "idempotency_key": "demo-start-UA", "create_separate": False,
    })
    current = started["case"]
    require(current is not None and current["origin_stream"] == "ua", "Не создан разбор из UA-сообщения.")
    require(all(link["status"] == "pending" for link in current["links"]), "Начало разбора не должно подтверждать связи автоматически.")
    repeated = editor.call("POST", "/api/editor/cases/from-message", {
        "message_id": "I01", "idempotency_key": "demo-start-UA", "create_separate": False,
    })
    require(repeated["case"]["id"] == current["id"], "Повторная команда создала дубликат разбора.")
    ru_choice = editor.call("POST", "/api/editor/cases/from-message", {
        "message_id": "I02", "idempotency_key": "demo-start-RU", "create_separate": False,
    })
    require(ru_choice["requires_choice"] is True and current["id"] in {entry["id"] for entry in ru_choice["suggestions"]},
            "RU-вход не предложил существующий разбор по известным признакам.")
    # Explicitly separate control run demonstrates a fresh RU-origin dossier;
    # this is a test decision, never an automatic merge of the two dossiers.
    ru_started = editor.call("POST", "/api/editor/cases/from-message", {
        "message_id": "I02", "idempotency_key": "demo-independent-RU", "create_separate": True,
    })
    ru_case = ru_started["case"]
    require(ru_case and ru_case["origin_stream"] == "ru" and ru_case["id"] != current["id"],
            "Явное решение создать отдельный контрольный разбор из RU не выполнено.")
    ru_case = publish_case(editor, approve_case(editor, confirm_and_review(editor, ru_case)), "demo-publish-RU")
    ru_public = public_case(journalist, ru_case["id"])

    current = confirm_and_review(editor, current)
    current = approve_case(editor, current)
    require(current["publication_status"] == "unpublished", "Утверждение разбора не должно автоматически публиковать его.")
    current = publish_case(editor, current, "demo-publish-UA-initial")
    first = public_case(journalist, current["id"])
    require({claim["verdict"] for claim in first["claims"]} >= {"unsupported", "insufficient"},
            "Отдельные утверждения должны сохранять разные результаты проверки.")
    for path in (f"/api/editor/cases/{current['id']}", "/api/editor/raw/I01", "/api/editor/casework/feed", "/api/items"):
        journalist.call("GET", path, expected=403)

    article_result = journalist.call("POST", "/api/journalist/articles", {
        "case_id": current["id"], "case_revision": first["revision"], "idempotency_key": "demo-create-material",
    })
    assert_permitted(article_result)
    article = article_result["article"]
    require(article["review_status"] == "draft", "Утверждение разбора не должно утверждать текст материала.")
    require(article["source_revision"] == first["revision"], "Материал построен по неверной версии основания.")
    document = deepcopy(article["document"])
    require(bool(document["title"]) and bool(document["lead"]) and bool(document["blocks"]), "Генератор не создал связный черновик.")
    document["title"] = "Учебный эпизод: что подтверждают материалы и что ещё неизвестно"
    article = journalist.call("PUT", f"/api/journalist/articles/{article['id']}", {
        "expected_version": article["working_version"], **document,
    })["article"]
    require(article["reviews"]["title"]["status"] == "needs_review", "Правка заголовка не потребовала проверки основания.")
    article = approve_material(editor, journalist, article)
    approved_article_version = article["working_version"]
    variant = journalist.call("POST", f"/api/journalist/articles/{article['id']}/regenerate", {
        "expected_version": article["working_version"], "idempotency_key": "demo-regenerate-variant",
    })["article"]
    require(variant["id"] != article["id"] and variant["variant_of"] == article["id"], "Повторная генерация не сохранила отдельный вариант.")
    require(article_detail(journalist, article["id"])["document"] == document, "Генерация перезаписала ручную работу.")

    editor.call("POST", "/api/editor/casework/demo/import", {"stage": "late"})
    current = case_detail(editor, current["id"])
    require(public_case(journalist, current["id"]) == first, "Поздний черновик изменил журналистскую публикацию.")
    require(article_detail(journalist, article["id"])["basis_status"] == "current", "Неопубликованное уточнение изменило основание статьи.")
    current = approve_case(editor, confirm_and_review(editor, current, late=True))
    require(public_case(journalist, current["id"]) == first, "Утверждение без публикации изменило выдачу.")
    current = publish_case(editor, current, "demo-publish-UA-late")
    latest = public_case(journalist, current["id"])
    require(latest["revision"] > first["revision"], "Не опубликована новая версия разбора.")
    journalist.call("POST", f"/api/journalist/cases/{current['id']}/lease", {"revision": first["revision"]}, expected=409)
    stale = article_detail(journalist, article["id"])
    require(stale["basis_status"] == "recheck_required" and stale["document"] == document,
            "Изменение основания должно требовать проверки и сохранять авторский текст.")
    journalist.call("POST", f"/api/journalist/articles/{article['id']}/lease", {
        "revision": stale["working_version"], "case_revision": first["revision"],
    }, expected=409)
    article = journalist.call("POST", f"/api/journalist/articles/{article['id']}/rebase", {
        "expected_version": stale["working_version"], "case_revision": latest["revision"],
    })["article"]
    require(article["document"] == document and article["basis_status"] == "current", "Повторная привязка изменила текст или не обновила основание.")
    article = approve_material(editor, journalist, article)

    editor.call("POST", f"/api/editor/cases/{current['id']}/revoke", {
        "expected_version": current["working_version"], "reason": "Контрольный отзыв основания после отдельного утверждения материала.",
    })
    journalist.call("GET", f"/api/journalist/cases/{current['id']}", expected=410)
    journalist.call("GET", f"/api/journalist/articles/{article['id']}", expected=410)
    journalist.call("GET", f"/api/journalist/articles/{variant['id']}", expected=410)
    journalist.call("POST", f"/api/journalist/articles/{article['id']}/lease", {
        "revision": article["working_version"], "case_revision": latest["revision"],
    }, expected=410)
    listed = journalist.call("GET", "/api/journalist/articles")
    assert_permitted(listed)
    require(article["id"] not in {entry["id"] for entry in listed["items"]}, "Отозванный материал остался в списке.")
    require(article["title"] not in json.dumps(listed, ensure_ascii=False), "Список раскрывает заголовок отозванного материала.")
    require(public_case(journalist, ru_case["id"])["revision"] == ru_public["revision"], "Отзыв одного разбора повлиял на другую опубликованную версию.")

    return {
        "scenario": "Вымышленный разбор утверждений → черновик материала → отдельное утверждение → уточнение → отзыв",
        "source_adapter": "synthetic; live connections not verified",
        "generator_status": article["generator_status"],
        "video": "Только учебное текстовое описание. Настоящее видео не анализировалось.",
        "entry_paths": {
            "ua": {"case_id": current["id"], "origin_stream": "ua"},
            "ru": {"case_id": ru_case["id"], "origin_stream": "ru", "existing_case_suggested_first": True},
        },
        "seed_retry_same_case": True,
        "case_versions": {"first": first["revision"], "corrected": latest["revision"]},
        "source_counts": {"publications": first["publication_count"], "known_chains": first["chain_count"]},
        "article": {"id": article["id"], "first_approved_version": approved_article_version,
                    "rechecked_approved_version": article["working_version"], "separate_variant_id": variant["id"]},
        "checks": {
            "raw_and_editor_drafts": 403,
            "unpublished_correction_did_not_change_projection": True,
            "unpublished_correction_did_not_change_article_basis": True,
            "manual_work_preserved_on_regeneration_and_rebase": True,
            "old_case_and_article_lease_after_new_publication": 409,
            "withdrawn_case_and_dependent_article": 410,
            "withdrawn_article_omitted_from_list": True,
            "other_case_remains_readable": True,
        },
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:18081")
    args = parser.parse_args(argv)
    parsed = urlsplit(args.base_url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc or parsed.username or parsed.password or parsed.query or parsed.fragment:
        parser.error("--base-url должен быть адресом HTTP(S) без учётных данных, query или fragment.")
    try:
        result = run(args.base_url)
    except DemoError as error:
        print(f"Демонстрация остановлена: {error}", file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
