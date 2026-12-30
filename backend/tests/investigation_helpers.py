"""Black-box editorial decisions for the explicitly fictional casework sample.

These decisions belong to the acceptance scenario, not the source adapter or
matching engine. No test treats a text description as a viewed video.
"""

from __future__ import annotations

from copy import deepcopy
import json


PRIVATE_KEYS = {
    "raw_text", "raw_url", "raw_media", "media_json", "media_url", "media_path",
    "source_metadata", "source_id", "source_claim_ids", "message_id",
    "raw_claim_id", "raw_claim_ids", "provenance", "chain_basis", "csrf_token",
}
INITIAL_EPISODE_MESSAGES = {"I01", "I02", "I03", "I04", "I05"}


def ok(response, expected=200):
    assert response.status_code == expected, response.text
    assert "no-store" in response.headers.get("cache-control", "")
    return response.json()


def assert_no_raw(value):
    encoded = json.dumps(value, ensure_ascii=False)
    for marker in ("EDITOR_ONLY_", "PRIVATE_SOURCE_", "synthetic.invalid"):
        assert marker not in encoded, f"Closed source marker leaked: {marker}"

    def visit(node):
        if isinstance(node, dict):
            assert not (PRIVATE_KEYS & set(node)), f"Raw fields leaked: {PRIVATE_KEYS & set(node)}"
            for child in node.values():
                visit(child)
        elif isinstance(node, list):
            for child in node:
                visit(child)

    visit(value)


def import_case_materials(editor, stage="initial"):
    return ok(editor.request("POST", "/api/editor/casework/demo/import", json={"stage": stage}))


def start_case(editor, message_id="I01", *, key=None, create_separate=False):
    return ok(editor.request("POST", "/api/editor/cases/from-message", json={
        "message_id": message_id,
        "idempotency_key": key or f"start-{message_id}",
        "create_separate": create_separate,
    }))


def get_case(editor, case_id):
    return ok(editor.request("GET", f"/api/editor/cases/{case_id}"))


def decide_link(editor, current, link, *, status="confirmed", kind="about_event"):
    return ok(editor.request("POST", f"/api/editor/cases/{current['id']}/links/{link['id']}", json={
        "expected_version": current["working_version"],
        "status": status,
        "kind": kind,
        "reason": "Ручное решение по вымышленному контрольному набору: проверена область сообщения и связь с эпизодом.",
    }))


def confirm_episode(editor, current, *, include_late=False):
    wanted = INITIAL_EPISODE_MESSAGES | ({"I09", "I10"} if include_late else set())
    for link in list(current["links"]):
        status = "confirmed" if link["message_id"] in wanted else "rejected"
        if link["status"] != status or (status == "confirmed" and link["kind"] != "about_event"):
            current = decide_link(editor, current, link, status=status)
    return current


def save_case(editor, current, draft=None, **changes):
    document = deepcopy(current["draft"] if draft is None else draft)
    document.update(changes)
    return ok(editor.request("PUT", f"/api/editor/cases/{current['id']}/draft", json={
        "expected_version": current["working_version"], **document,
    }))


def review_case(editor, current, *, delivery_class="PERSONAL_SUMMARY", late=False):
    draft = deepcopy(current["draft"])
    draft["title"] = "Учебный разбор утверждений о записи у остановки"
    draft["summary"] = (
        "В учебной выборке сопоставлены сообщения о записи и утверждения о характере цели и принадлежности человека. "
        "Настоящего видео в наборе нет; основания ряда утверждений не представлены."
        + (" Учтено позднее редакционное уточнение." if late else "")
    )
    draft["context_limitations"] = "Весь пример вымышленный. Доступны текстовые описания, не просмотренное видео."
    draft["unknowns"] = "Личность, гражданский статус человека и атрибуция атаки не установлены."
    draft["delivery_class"] = delivery_class
    evidence = draft["evidence"]
    assert evidence, "Confirmed source observations must be available as evidence candidates"
    for material in evidence:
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
            "evidence_id": evidence[0]["id"],
            "relation": "context",
            "explanation": "Материал задаёт контекст проверки, но не устанавливает истинность данного тезиса.",
        }]
    assert draft["claims"], "Source statements must yield editable, separate claims"
    return save_case(editor, current, draft)


def approve_case(editor, current):
    return ok(editor.request("POST", f"/api/editor/cases/{current['id']}/approve", json={
        "expected_version": current["working_version"],
    }))


def publish_case(editor, current, *, key="publish-initial"):
    return ok(editor.request("POST", f"/api/editor/cases/{current['id']}/publish", json={
        "expected_version": current["working_version"], "idempotency_key": key,
    }))


def public_case(journalist, case_id):
    value = ok(journalist.request("GET", f"/api/journalist/cases/{case_id}"))
    assert_no_raw(value)
    assert value["lease"]["revision"] == value["case"]["revision"]
    return value["case"]


def prepare_case(pilot, *, seed="I01", publish=True):
    import_case_materials(pilot.editor)
    current = start_case(pilot.editor, seed)["case"]
    assert current
    current = review_case(pilot.editor, confirm_episode(pilot.editor, current))
    current = approve_case(pilot.editor, current)
    if publish:
        current = publish_case(pilot.editor, current, key=f"publish-{seed}-initial")
    return current


def revoke_case(editor, current):
    return ok(editor.request("POST", f"/api/editor/cases/{current['id']}/revoke", json={
        "expected_version": current["working_version"],
        "reason": "Контрольный отзыв основания: требуется новое редакционное решение.",
    }))


def create_article(journalist, case, *, key="create-article"):
    value = ok(journalist.request("POST", "/api/journalist/articles", json={
        "case_id": case["id"], "case_revision": case["revision"], "idempotency_key": key,
    }))
    assert_no_raw(value)
    return value["article"]


def get_article(actor, article_id, *, role="journalist"):
    value = ok(actor.request("GET", f"/api/{role}/articles/{article_id}"))
    if role == "journalist":
        assert_no_raw(value)
    assert value["lease"]["revision"] == value["article"]["working_version"]
    return value["article"]


def edit_article(actor, current, document=None, *, role="journalist"):
    return ok(actor.request("PUT", f"/api/{role}/articles/{current['id']}", json={
        "expected_version": current["working_version"],
        **deepcopy(document or current["document"]),
    }))["article"]


def submit_article(journalist, current):
    return ok(journalist.request("POST", f"/api/journalist/articles/{current['id']}/submit", json={
        "expected_version": current["working_version"],
    }))["article"]


def review_article(editor, current):
    sections = ["title", "lead"] + [block["id"] for block in current["document"]["blocks"]]
    return ok(editor.request("POST", f"/api/editor/articles/{current['id']}/review", json={
        "expected_version": current["working_version"],
        "reviews": [{"section_id": section, "status": "reviewed", "note": "Формулировка сверена с разрешённым основанием и его ограничениями."} for section in sections],
        "decision": "review",
        "note": "Контрольная редакционная проверка вымышленного материала.",
    }))["article"]


def approve_article(editor, current):
    return ok(editor.request("POST", f"/api/editor/articles/{current['id']}/approve", json={
        "expected_version": current["working_version"],
    }))["article"]
