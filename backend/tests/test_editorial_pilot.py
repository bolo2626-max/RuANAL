"""Black-box acceptance checks for the synthetic editorial vertical slice.

The gold associations and review decisions are deliberately test-side.  Source
fixtures contain neither expected matching results nor preapproved facts.
"""

from __future__ import annotations

from collections import defaultdict
from copy import deepcopy
import json

import pytest
from fastapi.testclient import TestClient

from conftest import login


INITIAL_MEMBERSHIP = {
    "E1": {"P01", "P02", "P03", "P04"},
    "E2": {"P06", "P07", "P08"},
    "E3": {"P05"},
}
REVIEWED_RELATIONS = {"E1": "contradicts", "E2": "agrees", "E3": "missing"}
LATEST_E1_CLAIMS = {"P04-claim-1", "P09-claim-1", "P10-claim-1"}
PRIVATE_KEYS = {
    "raw_text", "raw_url", "raw_media_urls", "media_json", "media_url",
    "claim_id", "source_id", "chain_basis", "provenance", "messages",
    "candidates", "draft", "history",
}


def ok(response, expected: int = 200):
    assert response.status_code == expected, response.text
    return response.json()


def import_stage(editor, stage="initial"):
    return ok(editor.request("POST", "/api/editor/demo/import", json={"stage": stage}))


def event(editor, event_id="E1"):
    return ok(editor.request("GET", f"/api/editor/events/{event_id}"))


def decide(editor, current, candidate_id, status="confirmed"):
    return ok(editor.request("POST", f"/api/editor/candidates/{candidate_id}/decision", json={
        "status": status,
        "reason": "Решение по явно вымышленному контрольному примеру.",
        "expected_version": current["working_version"],
    }))


def confirm_event(editor, event_id="E1"):
    current = event(editor, event_id)
    for candidate in current["candidates"]:
        if candidate["status"] != "confirmed":
            current = decide(editor, current, candidate["id"])
    return current


def save_draft(editor, current, **changes):
    draft = deepcopy(current["draft"])
    draft.update(changes)
    return ok(editor.request("PUT", f"/api/editor/events/{current['id']}/draft", json={
        "expected_version": current["working_version"],
        **draft,
    }))


def review(editor, current, *, relation=None, selected_claims=None, delivery_class="PERSONAL_SUMMARY"):
    items = deepcopy(current["draft"]["items"])
    assert items, "Confirmed source claims must be available for editorial comparison"
    for item in items:
        item["relation"] = relation or REVIEWED_RELATIONS[current["id"]]
        item["verification"] = "unverified"
        item["evidence_note"] = ""
        if selected_claims is not None:
            for side in ("ru", "ua"):
                item[side] = [row for row in item[side] if row["claim_id"] in selected_claims]
    if selected_claims is not None:
        actual = {row["claim_id"] for item in items for side in ("ru", "ua") for row in item[side]}
        assert actual == selected_claims
    return save_draft(
        editor, current,
        summary="Утверждаемая сводка синтетического примера; сведения источников требуют проверки.",
        delivery_class=delivery_class,
        items=items,
    )


def approve(editor, current):
    return ok(editor.request("POST", f"/api/editor/events/{current['id']}/approve", json={
        "expected_version": current["working_version"],
    }))


def publish(editor, current, key):
    payload = {"expected_version": current["working_version"], "idempotency_key": key}
    result = ok(editor.request("POST", f"/api/editor/events/{current['id']}/publish", json=payload))
    return result, payload


def prepare_published(editor, event_id="E1", key=None):
    current = review(editor, confirm_event(editor, event_id))
    current = approve(editor, current)
    return publish(editor, current, key or f"publish-{event_id}-initial")


def journalist_card(journalist, event_id="E1"):
    response = journalist.request("GET", f"/api/journalist/cards/{event_id}")
    assert "no-store" in response.headers.get("cache-control", "")
    data = ok(response)
    assert data["lease"]["revision"] == data["card"]["revision"]
    assert data["lease"]["expires_in"] > 0
    assert data["lease"]["renew_after"] < data["lease"]["expires_in"]
    assert_public(data)
    return data["card"]


def assert_public(value):
    serialized = json.dumps(value, ensure_ascii=False)
    assert "EDITOR_ONLY_" not in serialized
    assert "synthetic.invalid" not in serialized
    assert "СИНТЕТИЧЕСКИЙ ИСХОДНИК" not in serialized

    def visit(node):
        if isinstance(node, dict):
            assert not (set(node) & PRIVATE_KEYS), f"Private fields leaked: {set(node) & PRIVATE_KEYS}"
            for child in node.values():
                visit(child)
        elif isinstance(node, list):
            for child in node:
                visit(child)

    visit(value)


def assert_denied(response, status):
    assert response.status_code == status, response.text
    assert "no-store" in response.headers.get("cache-control", "")
    data = response.json()
    assert "card" not in data
    assert_public(data)


def test_import_matches_distinct_events_without_preapproval_and_is_idempotent(pilot):
    workspace = import_stage(pilot.editor)
    assert workspace["synthetic"] is True
    assert workspace["import"]["inserted_messages"] == 8
    assert workspace["import"]["inserted_events"] == 3
    assert {row["id"] for row in workspace["events"]} == set(INITIAL_MEMBERSHIP)

    proposed = defaultdict(set)
    for candidate in workspace["candidates"]:
        proposed[candidate["event_id"]].add(candidate["message_id"])
        assert candidate["status"] != "confirmed"
    assert dict(proposed) == INITIAL_MEMBERSHIP

    before = {event_id: event(pilot.editor, event_id)["working_version"] for event_id in INITIAL_MEMBERSHIP}
    again = import_stage(pilot.editor)
    assert again["import"]["inserted_messages"] == 0
    assert again["import"]["inserted_events"] == 0
    assert again["import"]["inserted_candidates"] == 0
    after = {event_id: event(pilot.editor, event_id)["working_version"] for event_id in INITIAL_MEMBERSHIP}
    assert after == before
    assert ok(pilot.journalist.request("GET", "/api/journalist/cards"))["items"] == []


def test_approval_requires_confirmed_links_reviewed_relations_and_evidence_for_fact_status(pilot):
    import_stage(pilot.editor)
    current = event(pilot.editor)
    response = pilot.editor.request("POST", "/api/editor/events/E1/approve", json={"expected_version": current["working_version"]})
    assert response.status_code == 422, response.text

    current = confirm_event(pilot.editor)
    assert any(item["relation"] == "unreviewed" for item in current["draft"]["items"])
    response = pilot.editor.request("POST", "/api/editor/events/E1/approve", json={"expected_version": current["working_version"]})
    assert response.status_code == 422, response.text

    current = review(pilot.editor, current)
    items = deepcopy(current["draft"]["items"])
    items[0]["verification"] = "verified"
    items[0]["evidence_note"] = ""
    current = save_draft(pilot.editor, current, items=items)
    response = pilot.editor.request("POST", "/api/editor/events/E1/approve", json={"expected_version": current["working_version"]})
    assert response.status_code == 422, response.text
    assert ok(pilot.journalist.request("GET", "/api/journalist/cards"))["items"] == []


def test_contradiction_can_exist_within_one_stream_without_inventing_the_other(pilot):
    import_stage(pilot.editor)
    current = confirm_event(pilot.editor)
    items = deepcopy(current["draft"]["items"])
    items[0]["ru"] = []
    items[0]["relation"] = "contradicts"
    # P03 is a translated report of two, P04 a report of three: both are UA.
    assert {row["claim_id"] for row in items[0]["ua"]} == {"P03-claim-1", "P04-claim-1"}
    current = save_draft(pilot.editor, current, items=items,
                         summary="В украинском потоке два разных сообщения о числе входов; проверка продолжается.")
    current = approve(pilot.editor, current)
    publish(pilot.editor, current, "one-stream-contradiction")
    card = journalist_card(pilot.journalist)
    assert card["items"][0]["ru"] == []
    assert card["items"][0]["relation"] == "contradicts"
    assert card["items"][0]["verification"] == "unverified"
    assert card["publication_count"] == 2


def test_full_cycle_late_revision_and_withdrawal_preserve_published_snapshot(pilot):
    import_stage(pilot.editor)
    current, _ = prepare_published(pilot.editor)
    first = deepcopy(journalist_card(pilot.journalist))
    assert first["publication_count"] == 4
    assert first["chain_count"] == 2
    assert first["delivery_class"] == "PERSONAL_SUMMARY"
    assert first["synthetic"] is True
    assert all(item["verification"] == "unverified" for item in first["items"])
    assert first["items"][0]["relation"] == "contradicts"
    assert {row["chain_id"] for row in first["items"][0]["ru"]} == {"G_E1_PAVILION"}
    assert {row["chain_id"] for row in first["items"][0]["ua"]} == {"G_E1_PAVILION", "G_E1_OBSERVER"}
    assert len(first["items"][0]["ua"]) == 2  # A translated 2 and a separate report of 3 both remain visible.

    current = save_draft(
        pilot.editor, current,
        title="Черновой заголовок, который ещё нельзя выдавать журналисту",
        summary="UNPUBLISHED_DRAFT_SENTINEL: редактор ещё работает над новой версией.",
    )
    assert journalist_card(pilot.journalist) == first
    listed = ok(pilot.journalist.request("GET", "/api/journalist/cards"))
    assert "UNPUBLISHED_DRAFT_SENTINEL" not in json.dumps(listed, ensure_ascii=False)
    assert_public(listed)

    imported = import_stage(pilot.editor, "late")
    assert imported["import"]["inserted_messages"] == 2
    assert imported["import"]["inserted_events"] == 0
    assert journalist_card(pilot.journalist) == first
    current = event(pilot.editor)
    assert {message["id"] for message in current["messages"]} == {"P01", "P02", "P03", "P04", "P09", "P10"}
    late_candidates = [row for row in current["candidates"] if row["message_id"] in {"P09", "P10"}]
    assert len(late_candidates) == 2
    assert all(row["status"] != "confirmed" for row in late_candidates)

    current = review(pilot.editor, confirm_event(pilot.editor), relation="agrees", selected_claims=LATEST_E1_CLAIMS)
    current = save_draft(
        pilot.editor, current,
        title="Учебное событие: исправленные сведения об утренней протечке",
        summary="Источник исправил первоначальное число 2: на 08:00 UTC 7 декабря он сообщает о 3 закрытых входах. Второй источник также сообщил о 3. Совпадение сообщений не подтверждает факт автоматически.",
    )
    current = approve(pilot.editor, current)
    assert journalist_card(pilot.journalist) == first
    current, second_publish = publish(pilot.editor, current, "publish-E1-correction")
    second = journalist_card(pilot.journalist)
    assert second["revision"] != first["revision"]
    assert second["publication_count"] == 3  # Only messages referenced by this approved snapshot.
    assert second["chain_count"] == 2
    assert second["items"][0]["relation"] == "agrees"
    assert all(item["verification"] == "unverified" for item in second["items"])
    assert len(event(pilot.editor)["messages"]) == 6  # Originals remain in the editorial contour.
    raw = ok(pilot.editor.request("GET", "/api/editor/raw/P01"))
    assert "EDITOR_ONLY_P01_SENTINEL" in json.dumps(raw, ensure_ascii=False)
    assert "ровно два" in json.dumps(raw, ensure_ascii=False)

    assert_denied(pilot.journalist.request("POST", "/api/journalist/cards/E1/lease", json={"revision": first["revision"]}), 409)
    renewed = ok(pilot.journalist.request("POST", "/api/journalist/cards/E1/lease", json={"revision": second["revision"]}))
    assert renewed["lease"]["revision"] == second["revision"]
    assert_public(renewed)

    ok(pilot.editor.request("POST", "/api/editor/events/E1/revoke", json={
        "expected_version": current["working_version"],
        "reason": "Учебный отзыв опубликованной карточки.",
    }))
    assert not any(row["id"] == "E1" for row in ok(pilot.journalist.request("GET", "/api/journalist/cards"))["items"])
    assert_denied(pilot.journalist.request("GET", "/api/journalist/cards/E1"), 410)
    assert_denied(pilot.journalist.request("GET", f"/api/journalist/cards/E1?revision={first['revision']}"), 410)
    assert_denied(pilot.journalist.request("POST", "/api/journalist/cards/E1/lease", json={"revision": second["revision"]}), 410)

    # A retried network request from before withdrawal must never resurrect it.
    replay = pilot.editor.request("POST", "/api/editor/events/E1/publish", json=second_publish)
    assert replay.status_code in {200, 409}, replay.text
    assert_denied(pilot.journalist.request("GET", "/api/journalist/cards/E1"), 410)


def test_same_place_and_unpaired_events_keep_their_own_sources(pilot):
    import_stage(pilot.editor)
    prepare_published(pilot.editor, "E2")
    prepare_published(pilot.editor, "E3")
    afternoon = journalist_card(pilot.journalist, "E2")
    unpaired = journalist_card(pilot.journalist, "E3")
    assert afternoon["event_at"] == "2026-12-07T14:00:00Z"
    assert afternoon["publication_count"] == 3
    assert afternoon["chain_count"] == 2
    assert all(item["verification"] == "unverified" for item in afternoon["items"])
    assert unpaired["publication_count"] == 1
    assert unpaired["chain_count"] == 1
    assert all(item["relation"] == "missing" and item["ua"] == [] for item in unpaired["items"])
    assert_denied(pilot.journalist.request("GET", "/api/journalist/cards/E1"), 404)


def test_rejected_link_cannot_become_evidence_and_two_streams_do_not_inflate_chains(pilot):
    import_stage(pilot.editor)
    current = event(pilot.editor)
    rejected_message = next(row for row in current["messages"] if row["id"] == "P04")
    rejected_source_claim = rejected_message["claims"][0]
    rejected_claim = {
        "claim_id": rejected_source_claim["id"],
        "text": rejected_source_claim["text"],
        "source_name": rejected_message["source_name"],
        "published_at": rejected_message["published_at"],
        "chain_id": rejected_source_claim["chain_id"],
    }
    for candidate in current["candidates"]:
        status = "rejected" if candidate["message_id"] == "P04" else "confirmed"
        current = decide(pilot.editor, current, candidate["id"], status)
    current = review(pilot.editor, current, relation="agrees")

    # Reintroducing a rejected source through an editable draft must fail even
    # though its raw source record still exists for the editor.
    forged = deepcopy(current["draft"])
    forged["items"][0]["ua"].append(rejected_claim)
    response = pilot.editor.request("PUT", "/api/editor/events/E1/draft", json={
        "expected_version": current["working_version"], **forged,
    })
    if response.status_code == 200:
        invalid = response.json()
        response = pilot.editor.request("POST", "/api/editor/events/E1/approve", json={"expected_version": invalid["working_version"]})
        assert response.status_code == 422, response.text
        current = save_draft(pilot.editor, event(pilot.editor), **current["draft"])
    else:
        assert response.status_code == 422, response.text

    current = approve(pilot.editor, current)
    publish(pilot.editor, current, "publish-E1-with-rejected-link")
    card = journalist_card(pilot.journalist)
    assert card["publication_count"] == 3
    assert card["chain_count"] == 1
    assert card["items"][0]["ru"] and card["items"][0]["ua"]
    assert card["items"][0]["verification"] == "unverified"


def test_stale_writes_conflict_and_edits_invalidate_approval(pilot):
    import_stage(pilot.editor)
    current = review(pilot.editor, confirm_event(pilot.editor))
    stale_payload = {"expected_version": current["working_version"], **deepcopy(current["draft"])}
    updated = save_draft(pilot.editor, current, title="Сохранённая правка редактора A")
    stale_payload["title"] = "Устаревшая правка редактора B"
    response = pilot.editor.request("PUT", "/api/editor/events/E1/draft", json=stale_payload)
    assert response.status_code == 409, response.text
    assert event(pilot.editor)["draft"]["title"] == "Сохранённая правка редактора A"
    assert event(pilot.editor)["working_version"] == updated["working_version"]

    approved = approve(pilot.editor, updated)
    changed = save_draft(pilot.editor, approved, summary="Новая редакционная формулировка после утверждения.")
    response = pilot.editor.request("POST", "/api/editor/events/E1/publish", json={
        "expected_version": changed["working_version"], "idempotency_key": "unapproved-change",
    })
    assert response.status_code in {409, 422}, response.text
    assert ok(pilot.journalist.request("GET", "/api/journalist/cards"))["items"] == []


def test_publish_retry_is_idempotent_and_does_not_add_revisions(pilot):
    import_stage(pilot.editor)
    current, payload = prepare_published(pilot.editor)
    first = journalist_card(pilot.journalist)
    before = event(pilot.editor)
    retried = ok(pilot.editor.request("POST", "/api/editor/events/E1/publish", json=payload))
    after = event(pilot.editor)
    assert retried["published_version"] == current["published_version"]
    assert after["working_version"] == before["working_version"]
    assert after["history"] == before["history"]
    assert journalist_card(pilot.journalist) == first


@pytest.mark.parametrize("delivery_class", ["MANAGED_REMOTE", "EDITOR_ONLY"])
def test_stricter_published_class_closes_old_personal_access(pilot, delivery_class):
    import_stage(pilot.editor)
    current, _ = prepare_published(pilot.editor)
    previous = journalist_card(pilot.journalist)
    current = save_draft(pilot.editor, current, delivery_class=delivery_class)
    assert journalist_card(pilot.journalist) == previous
    current = approve(pilot.editor, current)
    publish(pilot.editor, current, f"restrict-E1-{delivery_class}")

    assert ok(pilot.journalist.request("GET", "/api/journalist/cards"))["items"] == []
    assert_denied(pilot.journalist.request("GET", "/api/journalist/cards/E1"), 403)
    assert_denied(pilot.journalist.request("GET", f"/api/journalist/cards/E1?revision={previous['revision']}"), 403)
    assert_denied(pilot.journalist.request("POST", "/api/journalist/cards/E1/lease", json={"revision": previous["revision"]}), 403)


@pytest.mark.parametrize("path", [
    "/api/editor/workspace", "/api/editor/events/E1", "/api/editor/raw/P01",
    "/api/items", "/api/items/1", "/api/items/1/similar", "/api/sources",
    "/api/keywords/daily", "/api/keywords/five-days", "/api/tags/daily", "/api/tags/five-days",
    "/media_ru/restricted-fixture.txt", "/media_ua/restricted-fixture.txt",
])
def test_journalist_cannot_read_raw_drafts_legacy_or_existing_media(pilot, path):
    import_stage(pilot.editor)
    assert_denied(pilot.journalist.request("GET", path), 403)


@pytest.mark.parametrize("prefix", ["media_ru", "media_ua"])
def test_editor_can_read_real_test_media_so_denial_is_not_a_missing_file(pilot, prefix, tmp_path):
    from app.main import create_app

    # Source media now requires the configured realm; known-password demo
    # identities may not read arbitrary media directories, even as editors.
    settings = pilot.settings.model_copy(update={
        "demo_mode": False, "editor_password": "editor-source-fixture",
        "journalist_password": "journalist-source-fixture",
        "auth_database_path": str(tmp_path / "configured-media-sessions.sqlite3"),
    })
    app = create_app(settings)
    with TestClient(app) as editor:
        response = editor.post("/api/login", json={"username": "editor", "password": "editor-source-fixture"})
        assert response.status_code == 200, response.text
        response = editor.get(f"/{prefix}/restricted-fixture.txt")
        assert response.status_code == 200, response.text
        assert response.text == "EDITOR_ONLY_MEDIA_SENTINEL"
        assert "no-store" in response.headers.get("cache-control", "")
        journalist = TestClient(app)
        try:
            response = journalist.post("/api/login", json={"username": "journalist", "password": "journalist-source-fixture"})
            assert response.status_code == 200, response.text
            assert journalist.get(f"/{prefix}/restricted-fixture.txt").status_code == 403
        finally:
            journalist.close()


def test_journalist_cannot_mutate_editorial_state_even_with_valid_own_csrf(pilot):
    import_stage(pilot.editor)
    current = event(pilot.editor)
    candidate_id = current["candidates"][0]["id"]
    operations = [
        ("POST", "/api/editor/demo/import", {"stage": "late"}),
        ("POST", f"/api/editor/candidates/{candidate_id}/decision", {"status": "confirmed", "reason": "Denied", "expected_version": current["working_version"]}),
        ("PUT", "/api/editor/events/E1/draft", {"expected_version": current["working_version"], **current["draft"]}),
        ("POST", "/api/editor/events/E1/approve", {"expected_version": current["working_version"]}),
        ("POST", "/api/editor/events/E1/publish", {"expected_version": current["working_version"], "idempotency_key": "denied"}),
        ("POST", "/api/editor/events/E1/revoke", {"expected_version": current["working_version"], "reason": "Denied"}),
    ]
    for method, path, payload in operations:
        assert_denied(pilot.journalist.request(method, path, json=payload), 403)
    assert event(pilot.editor)["working_version"] == current["working_version"]


def test_missing_csrf_and_revoked_session_cannot_reuse_access(pilot):
    response = pilot.editor.client.post("/api/editor/demo/import", json={"stage": "initial"})
    assert_denied(response, 403)
    assert ok(pilot.editor.request("GET", "/api/editor/workspace"))["events"] == []
    import_stage(pilot.editor)
    prepare_published(pilot.editor)
    journalist_card(pilot.journalist)

    previous_cookie = "; ".join(f"{key}={value}" for key, value in pilot.journalist.client.cookies.items())
    response = pilot.journalist.request("POST", "/api/logout")
    assert response.status_code in {200, 204}, response.text
    response = pilot.journalist.client.get("/api/journalist/cards/E1", headers={"Cookie": previous_cookie})
    assert_denied(response, 401)


def test_published_snapshot_and_import_idempotency_survive_app_restart(pilot):
    from app.main import create_app

    import_stage(pilot.editor)
    prepare_published(pilot.editor)
    before = journalist_card(pilot.journalist)
    saved_version = event(pilot.editor)["working_version"]

    with TestClient(create_app(pilot.settings)) as restarted:
        editor = login(restarted, "editor")
        result = import_stage(editor)
        assert result["import"]["inserted_messages"] == 0
        assert result["import"]["inserted_candidates"] == 0
        assert event(editor)["working_version"] == saved_version
        journalist = login(restarted, "journalist")
        assert journalist_card(journalist) == before


def test_access_revocation_closes_all_sessions_and_restore_requires_new_login(pilot):
    import_stage(pilot.editor)
    prepare_published(pilot.editor)
    before = journalist_card(pilot.journalist)
    another_client = TestClient(pilot.app)
    try:
        another_session = login(another_client, "journalist")
        assert journalist_card(another_session) == before
        revoked = ok(pilot.editor.request("POST", "/api/editor/access/revoke", json={"username": "journalist"}))
        assert revoked["status"] == "disabled"
        assert revoked["revoked_sessions"] >= 2
        for session in (pilot.journalist, another_session):
            assert_denied(session.request("GET", "/api/journalist/cards/E1"), 401)
            assert_denied(session.request("POST", "/api/journalist/cards/E1/lease", json={"revision": before["revision"]}), 401)

        denied_login = another_client.post("/api/login", json={"username": "journalist", "password": "journalist-demo"})
        assert_denied(denied_login, 401)
        ok(pilot.editor.request("POST", "/api/editor/access/restore", json={"username": "journalist"}))
        for session in (pilot.journalist, another_session):
            assert_denied(session.request("GET", "/api/session"), 401)
        restored = login(another_client, "journalist")
        assert journalist_card(restored) == before
        assert_denied(pilot.journalist.request("GET", "/api/journalist/cards/E1"), 401)
    finally:
        another_client.close()


@pytest.mark.parametrize("origin", ["https://untrusted.invalid", "null"])
def test_untrusted_origin_cannot_mutate_state_even_with_valid_session_and_csrf(pilot, origin):
    response = pilot.editor.request(
        "POST", "/api/editor/demo/import", json={"stage": "initial"}, headers={"Origin": origin},
    )
    assert_denied(response, 403)
    assert ok(pilot.editor.request("GET", "/api/editor/workspace"))["events"] == []
    response = pilot.editor.client.post(
        "/api/login", json={"username": "editor", "password": "editor-demo"}, headers={"Origin": origin},
    )
    assert_denied(response, 403)
    assert "set-cookie" not in response.headers
    allowed = pilot.editor.request(
        "POST", "/api/editor/demo/import", json={"stage": "initial"}, headers={"Origin": "http://testserver"},
    )
    assert ok(allowed)["import"]["inserted_messages"] == 8


def test_csrf_token_from_another_valid_session_is_not_accepted(pilot):
    response = pilot.editor.request("POST", "/api/editor/demo/import", json={"stage": "initial"}, headers={
        "X-CSRF-Token": pilot.journalist.csrf_token,
    })
    assert_denied(response, 403)
    assert ok(pilot.editor.request("GET", "/api/editor/workspace"))["events"] == []
    assert import_stage(pilot.editor)["import"]["inserted_messages"] == 8


def test_production_without_credentials_does_not_enable_demo_login(tmp_path):
    from app.config import Settings
    from app.main import create_app

    settings = Settings(
        _env_file=None,
        demo_mode=False,
        editor_password="",
        journalist_password="",
        workflow_database_url=f"sqlite:///{tmp_path / 'production-workflow.sqlite3'}",
        auth_database_path=str(tmp_path / "production-auth.sqlite3"),
    )
    with TestClient(create_app(settings)) as client:
        assert ok(client.get("/api/config"))["demo_mode"] is False
        for username in ("editor", "journalist"):
            response = client.post("/api/login", json={"username": username, "password": f"{username}-demo"})
            assert_denied(response, 503)
            assert "set-cookie" not in response.headers
        assert_denied(client.get("/api/editor/workspace"), 401)


@pytest.mark.parametrize("configured,denial_status", [(True, 401), (False, 503)])
def test_demo_cookie_cannot_cross_into_production_with_the_same_session_database(pilot, configured, denial_status):
    from app.main import create_app

    demo_cookie = "; ".join(f"{key}={value}" for key, value in pilot.editor.client.cookies.items())
    production = pilot.settings.model_copy(update={
        "demo_mode": False,
        "cookie_secure": True,
        "editor_password": "configured-editor-password-for-test" if configured else "",
        "journalist_password": "configured-journalist-password-for-test" if configured else "",
    })
    # Reuse the same persisted session database: fresh storage would not expose
    # the boundary between an earlier demo session and the production runtime.
    with TestClient(create_app(production), base_url="https://testserver") as client:
        assert_denied(client.get("/api/session", headers={"Cookie": demo_cookie}), denial_status)
        assert_denied(client.get("/api/editor/workspace", headers={"Cookie": demo_cookie}), denial_status)
        assert_denied(client.post("/api/login", json={"username": "editor", "password": "editor-demo"}), denial_status)
        if configured:
            authenticated = ok(client.post("/api/login", json={
                "username": "editor", "password": production.editor_password,
            }))
            assert authenticated["user"]["role"] == "editor"
            assert ok(client.get("/api/session"))["demo_mode"] is False
            assert_denied(client.get("/api/session", headers={"Cookie": demo_cookie}), 401)
