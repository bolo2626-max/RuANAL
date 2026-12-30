"""Independent article approval, source dependencies and journalist ownership."""

from __future__ import annotations

from copy import deepcopy
import json

from fastapi.testclient import TestClient

from conftest import ApiSession, login
from investigation_helpers import (
    approve_article, approve_case, assert_no_raw, create_article, edit_article,
    get_article, ok, prepare_case, public_case, publish_case,
    review_article, revoke_case, save_case, submit_article,
)


def prepare_article(pilot):
    current = prepare_case(pilot)
    published = public_case(pilot.journalist, current["id"])
    return current, published, create_article(pilot.journalist, published)


def reject(response, statuses=(409, 422)):
    assert response.status_code in statuses, response.text
    assert "no-store" in response.headers.get("cache-control", "")
    data = response.json()
    assert "article" not in data
    assert_no_raw(data)
    return data


def test_editor_can_clear_current_feedback_without_erasing_earlier_history(pilot):
    _, _, article = prepare_article(pilot)
    article = submit_article(pilot.journalist, article)
    note = "Замечание редактора, которое затем будет явно снято."
    article = ok(pilot.editor.request("POST", f"/api/editor/articles/{article['id']}/review", json={
        "expected_version": article["working_version"], "reviews": [], "decision": "review", "note": note,
    }))["article"]
    assert get_article(pilot.journalist, article["id"])["review_note"] == note
    cleared = ok(pilot.editor.request("POST", f"/api/editor/articles/{article['id']}/review", json={
        "expected_version": article["working_version"], "reviews": [], "decision": "review", "note": "",
    }))["article"]
    visible = get_article(pilot.journalist, article["id"])
    assert visible["working_version"] == cleared["working_version"]
    assert visible["review_note"] == ""
    notes = [entry["note"] for entry in visible["history"] if entry["action"] == "reviewed"]
    assert note in notes
    assert notes[-1] == ""


def test_article_creation_requires_published_current_allowed_source(pilot):
    current = prepare_case(pilot, publish=False)
    reject(pilot.journalist.request("POST", "/api/journalist/articles", json={
        "case_id": current["id"], "case_revision": current["approved_version"],
        "idempotency_key": "unpublished-source",
    }), (404, 409))
    current = publish_case(pilot.editor, current)
    source = public_case(pilot.journalist, current["id"])
    reject(pilot.journalist.request("POST", "/api/journalist/articles", json={
        "case_id": current["id"], "case_revision": source["revision"] - 1,
        "idempotency_key": "wrong-source-revision",
    }), (409,))
    article = create_article(pilot.journalist, source)
    retried = create_article(pilot.journalist, source)
    assert retried["id"] == article["id"]
    assert retried["working_version"] == article["working_version"]
    assert article["review_status"] == "draft"
    assert article["basis_status"] == "current"
    assert article["owner"] == "journalist"


def test_generator_receives_only_published_projection_and_preserves_qualifications(pilot, monkeypatch):
    current = prepare_case(pilot)
    published = public_case(pilot.journalist, current["id"])
    current = save_case(pilot.editor, current, summary="UNPUBLISHED_FUTURE_DETAIL_DO_NOT_GENERATE")
    calls = []
    original = pilot.app.state.articles.generator.generate

    def capture_context(case):
        calls.append(deepcopy(case))
        return original(case)

    monkeypatch.setattr(pilot.app.state.articles.generator, "generate", capture_context)
    article = create_article(pilot.journalist, published)
    assert len(calls) == 1
    assert_no_raw(calls[0])
    assert calls[0]["id"] == published["id"]
    assert calls[0]["revision"] == published["revision"]
    assert "UNPUBLISHED_FUTURE_DETAIL_DO_NOT_GENERATE" not in json.dumps(calls + [article])
    assert article["source_revision"] == published["revision"]
    text = json.dumps(article["document"], ensure_ascii=False)
    assert article["document"]["title"] and article["document"]["lead"] and article["document"]["blocks"]
    for claim in published["claims"]:
        assert claim["text"] in text
        assert claim["explanation"] in text
        assert claim["limitations"] in text
    assert {claim["verdict"] for claim in article["source_snapshot"]["claims"]} >= {"unsupported", "insufficient"}
    assert article["source_snapshot"]["unknowns"] == published["unknowns"]
    quote_attributions = [source for claim in published["claims"] for source in claim["attributions"] if "Перевірка цитат" in source["source_name"]]
    assert {source["reporting_role"] for source in quote_attributions} == {"translation", "citation"}
    assert "переводит чужое сообщение; перевод не означает подтверждения" in text
    assert "цитирует чужое утверждение для проверки" in text
    assert len(article["source_snapshot"]["timeline"]) == 5
    claim_ids = {claim["id"] for claim in published["claims"]}
    references = article["document"]["title_basis"] + article["document"]["lead_basis"]
    references += [ref for block in article["document"]["blocks"] for ref in block["basis_claim_ids"]]
    assert references and set(references) <= claim_ids


def test_manual_edit_needs_review_and_article_approval_is_independent(pilot):
    _, _, article = prepare_article(pilot)
    document = deepcopy(article["document"])
    document["title"] += " — редакционная рабочая версия"
    old_version = article["working_version"]
    article = edit_article(pilot.journalist, article, document)
    assert article["working_version"] > old_version
    assert article["reviews"]["title"]["status"] == "needs_review"
    reject(pilot.journalist.request("PUT", f"/api/journalist/articles/{article['id']}", json={
        "expected_version": old_version, **document,
    }), (409,))
    article = submit_article(pilot.journalist, article)
    assert article["review_status"] == "in_review"
    reject(pilot.editor.request("POST", f"/api/editor/articles/{article['id']}/approve", json={
        "expected_version": article["working_version"],
    }))
    article = review_article(pilot.editor, article)
    article = approve_article(pilot.editor, article)
    assert article["review_status"] == "approved"
    assert article["basis_status"] == "current"
    assert article.get("published_at") is None
    assert article.get("external_publication") is None

    document = deepcopy(article["document"])
    document["blocks"][0]["text"] += " Требуется ещё раз проверить эту формулировку."
    changed = edit_article(pilot.journalist, article, document)
    assert changed["review_status"] == "draft"
    assert changed["reviews"][document["blocks"][0]["id"]]["status"] == "needs_review"


def test_journalist_cannot_self_approve_or_forge_basis_and_review_fields(pilot):
    _, _, article = prepare_article(pilot)
    reject(pilot.journalist.request("POST", f"/api/editor/articles/{article['id']}/approve", json={
        "expected_version": article["working_version"],
    }), (403,))
    document = deepcopy(article["document"])
    document["blocks"][0]["basis_claim_ids"] = ["cc_unpublished_or_invented"]
    reject(pilot.journalist.request("PUT", f"/api/journalist/articles/{article['id']}", json={
        "expected_version": article["working_version"], **document,
    }), (422,))
    document = deepcopy(article["document"])
    reject(pilot.journalist.request("PUT", f"/api/journalist/articles/{article['id']}", json={
        "expected_version": article["working_version"], **document,
        "reviews": {"title": {"status": "reviewed", "note": "self-approved"}},
    }), (422,))


def test_changes_requested_feedback_reaches_author_and_survives_edit_until_new_review(pilot):
    _, _, article = prepare_article(pilot)
    article = review_article(pilot.editor, submit_article(pilot.journalist, article))
    feedback = "Уточните заголовок и лид: вывод ограничен учебной выборкой, первичного видео нет."
    article = ok(pilot.editor.request("POST", f"/api/editor/articles/{article['id']}/review", json={
        "expected_version": article["working_version"],
        "reviews": [{"section_id": "title", "status": "needs_review", "note": "Нужно явно указать область вывода."}],
        "decision": "changes_requested", "note": feedback,
    }))["article"]
    received = get_article(pilot.journalist, article["id"])
    assert received["review_status"] == "changes_requested"
    assert received["review_note"] == feedback
    assert any(entry["action"] == "changes_requested" and entry["note"] == feedback for entry in received["history"])

    document = deepcopy(received["document"])
    document["title"] = "Учебная выборка: какие утверждения пока не подтверждены"
    document["lead"] += " Первичное видео в учебной выборке отсутствует; выводы ограничены рассмотренными описаниями."
    saved = edit_article(pilot.journalist, received, document)
    assert saved["review_status"] == "draft"
    assert saved["review_note"] == feedback
    assert saved["reviews"]["title"]["status"] == "needs_review"
    assert saved["reviews"]["lead"]["status"] == "needs_review"
    assert any(entry["action"] == "changes_requested" and entry["note"] == feedback for entry in saved["history"])
    reject(pilot.editor.request("POST", f"/api/editor/articles/{saved['id']}/approve", json={
        "expected_version": saved["working_version"],
    }), (409,))
    submitted = submit_article(pilot.journalist, saved)
    assert submitted["review_status"] == "in_review"
    reject(pilot.editor.request("POST", f"/api/editor/articles/{submitted['id']}/approve", json={
        "expected_version": submitted["working_version"],
    }), (422,))
    approved = approve_article(pilot.editor, review_article(pilot.editor, submitted))
    assert approved["review_status"] == "approved"


def test_new_variant_preserves_saved_manual_work_and_is_idempotent(pilot):
    _, _, article = prepare_article(pilot)
    document = deepcopy(article["document"])
    document["title"] = "Заголовок, сохранённый журналистом"
    original = edit_article(pilot.journalist, article, document)
    command = {"expected_version": original["working_version"], "idempotency_key": "regenerate-once"}
    variant = ok(pilot.journalist.request("POST", f"/api/journalist/articles/{article['id']}/regenerate", json=command))["article"]
    assert variant["id"] != original["id"]
    assert variant["variant_of"] == original["id"]
    assert get_article(pilot.journalist, original["id"])["document"] == document
    assert get_article(pilot.journalist, original["id"])["working_version"] == original["working_version"]
    retried = ok(pilot.journalist.request("POST", f"/api/journalist/articles/{article['id']}/regenerate", json=command))["article"]
    assert retried["id"] == variant["id"]


def test_generator_failure_does_not_destroy_existing_article(pilot, monkeypatch):
    _, _, article = prepare_article(pilot)
    document = deepcopy(article["document"])
    document["lead"] += " Сохранённая авторская формулировка."
    article = edit_article(pilot.journalist, article, document)

    def failed_generation(_case):
        raise RuntimeError("PRIVATE_SOURCE_GENERATOR_FAILURE")

    monkeypatch.setattr(pilot.app.state.articles.generator, "generate", failed_generation)
    reject(pilot.journalist.request("POST", f"/api/journalist/articles/{article['id']}/regenerate", json={
        "expected_version": article["working_version"], "idempotency_key": "failed-generation",
    }), (500, 503))
    retained = get_article(pilot.journalist, article["id"])
    assert retained["document"] == document
    assert retained["working_version"] == article["working_version"]


def test_another_journalist_cannot_read_or_change_a_private_article(pilot, monkeypatch):
    _, _, article = prepare_article(pilot)
    original_credentials = pilot.app.state.auth._credentials

    def test_credentials():
        return {**original_credentials(), "journalist_other": ("other-demo-password", "journalist")}

    monkeypatch.setattr(pilot.app.state.auth, "_credentials", test_credentials)
    other_client = TestClient(pilot.app)
    try:
        authenticated = other_client.post("/api/login", json={"username": "journalist_other", "password": "other-demo-password"})
        assert authenticated.status_code == 200
        other = ApiSession(other_client, authenticated.json()["csrf_token"])
        assert ok(other.request("GET", "/api/journalist/articles"))["items"] == []
        reject(other.request("GET", f"/api/journalist/articles/{article['id']}"), (403, 404))
        reject(other.request("PUT", f"/api/journalist/articles/{article['id']}", json={
            "expected_version": article["working_version"], **article["document"],
        }), (403, 404))
        reject(other.request("POST", f"/api/journalist/articles/{article['id']}/lease", json={
            "revision": article["working_version"], "case_revision": article["current_case_revision"],
        }), (403, 404))
    finally:
        other_client.close()


def test_case_draft_is_invisible_then_published_change_requires_article_rebase(pilot):
    current, published, article = prepare_article(pilot)
    document = deepcopy(article["document"])
    document["title"] = "Сохранённый авторский заголовок после проверки"
    article = edit_article(pilot.journalist, article, document)
    article = approve_article(pilot.editor, review_article(pilot.editor, submit_article(pilot.journalist, article)))
    old_article_version = article["working_version"]

    current = save_case(pilot.editor, current, summary="Новая разрешённая сводка; уточнены границы учебного вывода.")
    assert get_article(pilot.journalist, article["id"])["basis_status"] == "current"
    current = approve_case(pilot.editor, current)
    assert get_article(pilot.journalist, article["id"])["basis_status"] == "current"
    current = publish_case(pilot.editor, current, key="case-source-v2")
    refreshed = get_article(pilot.journalist, article["id"])
    assert refreshed["basis_status"] == "recheck_required"
    assert refreshed["document"] == document
    assert refreshed["source_revision"] == published["revision"]
    assert refreshed["current_case_revision"] > published["revision"]
    reject(pilot.journalist.request("POST", f"/api/journalist/articles/{article['id']}/lease", json={
        "revision": old_article_version, "case_revision": published["revision"],
    }), (409,))
    reject(pilot.editor.request("POST", f"/api/editor/articles/{article['id']}/approve", json={
        "expected_version": refreshed["working_version"],
    }), (409, 422))
    rebased = ok(pilot.journalist.request("POST", f"/api/journalist/articles/{article['id']}/rebase", json={
        "expected_version": refreshed["working_version"], "case_revision": refreshed["current_case_revision"],
    }))["article"]
    assert rebased["document"] == document
    assert rebased["basis_status"] == "current"
    assert rebased["source_revision"] == refreshed["current_case_revision"]
    assert rebased["review_status"] == "draft"
    assert all(value["status"] == "needs_review" for value in rebased["reviews"].values())


def test_case_withdrawal_denies_article_body_list_preview_and_lease(pilot):
    current, _, article = prepare_article(pilot)
    revoke_case(pilot.editor, current)
    listing = ok(pilot.journalist.request("GET", "/api/journalist/articles"))
    assert article["id"] not in {entry["id"] for entry in listing["items"]}
    assert article["title"] not in json.dumps(listing, ensure_ascii=False)
    for method, suffix, payload in (
        ("GET", "", None),
        ("POST", "/lease", {"revision": article["working_version"], "case_revision": article["current_case_revision"]}),
        ("PUT", "", {"expected_version": article["working_version"], **article["document"]}),
        ("POST", "/regenerate", {"expected_version": article["working_version"], "idempotency_key": "after-revoke"}),
    ):
        response = pilot.journalist.request(method, f"/api/journalist/articles/{article['id']}{suffix}", **({"json": payload} if payload else {}))
        reject(response, (410,))
        assert article["title"] not in response.text
    editor_view = get_article(pilot.editor, article["id"], role="editor")
    assert editor_view["basis_status"] == "access_blocked"
    assert editor_view["document"] == article["document"]
    reject(pilot.editor.request("POST", f"/api/editor/articles/{article['id']}/approve", json={
        "expected_version": editor_view["working_version"],
    }), (409, 410, 422))


def test_stricter_source_class_denies_article_even_when_previously_read(pilot):
    current, _, article = prepare_article(pilot)
    current = save_case(pilot.editor, current, delivery_class="EDITOR_ONLY")
    current = publish_case(pilot.editor, approve_case(pilot.editor, current), key="case-class-upgrade")
    reject(pilot.journalist.request("GET", f"/api/journalist/articles/{article['id']}"), (403,))
    assert ok(pilot.journalist.request("GET", "/api/journalist/articles"))["items"] == []


def test_article_approval_and_authorship_survive_application_restart(pilot):
    from app.main import create_app

    _, _, article = prepare_article(pilot)
    article = approve_article(pilot.editor, review_article(pilot.editor, submit_article(pilot.journalist, article)))
    with TestClient(create_app(pilot.settings)) as restarted:
        journalist = login(restarted, "journalist")
        saved = get_article(journalist, article["id"])
        assert saved["document"] == article["document"]
        assert saved["working_version"] == article["working_version"]
        assert saved["review_status"] == "approved"
        assert saved["owner"] == "journalist"
