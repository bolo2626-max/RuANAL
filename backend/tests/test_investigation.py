"""Acceptance tests for investigations started from either source stream."""

from __future__ import annotations

from copy import deepcopy
import json

import pytest
from fastapi.testclient import TestClient

from conftest import login
from investigation_helpers import (
    approve_case, assert_no_raw, confirm_episode, decide_link, get_case,
    import_case_materials, ok, prepare_case, public_case, publish_case,
    review_case, revoke_case, save_case, start_case,
)


@pytest.mark.parametrize("seed,stream,other", [("I01", "ua", "I02"), ("I02", "ru", "I01")])
def test_either_stream_can_start_without_preapproval_and_retries_do_not_duplicate(pilot, seed, stream, other):
    feed = import_case_materials(pilot.editor)
    assert len(feed["items"]) == 8
    assert ok(pilot.editor.request("GET", "/api/editor/cases"))["items"] == []
    sources = {message["id"]: message for message in feed["items"]}
    assert sources["I01"]["event_at"] is None
    assert sources["I01"]["event_type"] != sources["I02"]["event_type"]

    result = start_case(pilot.editor, seed)
    current = result["case"]
    assert result["created"] is True
    assert current["origin_stream"] == stream
    assert current["publication_status"] == "unpublished"
    assert all(link["status"] == "pending" for link in current["links"])
    assert all(claim["verdict"] == "unverified" for claim in current["draft"]["claims"])
    assert other in {link["message_id"] for link in current["links"]}
    if seed == "I01":
        assert current["draft"]["event_at"] is None, "Publication time must not fill unknown event time"

    retried = start_case(pilot.editor, seed)
    assert retried["created"] is False
    assert retried["case"]["id"] == current["id"]
    assert retried["case"]["working_version"] == current["working_version"]
    assert len(ok(pilot.editor.request("GET", "/api/editor/cases"))["items"]) == 1
    assert len(import_case_materials(pilot.editor)["items"]) == 8


def test_related_start_offers_existing_case_and_separate_start_does_not_merge(pilot):
    import_case_materials(pilot.editor)
    first = start_case(pilot.editor, "I01")["case"]
    alternative = start_case(pilot.editor, "I02")
    assert alternative["requires_choice"] is True
    assert alternative["case"] is None
    assert first["id"] in {entry["id"] for entry in alternative["suggestions"]}
    second = start_case(pilot.editor, "I02", key="separate-I02", create_separate=True)["case"]
    assert second["id"] != first["id"]
    assert second["origin_stream"] == "ru"
    assert len(ok(pilot.editor.request("GET", "/api/editor/cases"))["items"]) == 2


def test_single_message_needs_neither_opposite_stream_nor_invented_event_time(pilot):
    import_case_materials(pilot.editor)
    current = start_case(pilot.editor, "I08")["case"]
    assert current
    linked_ids = {link["message_id"] for link in current["links"]}
    assert "I08" in linked_ids
    assert all(link["status"] == "pending" for link in current["links"])
    assert current["publication_status"] == "unpublished"


def test_reused_media_is_a_typed_relation_not_automatic_event_membership(pilot):
    import_case_materials(pilot.editor)
    current = start_case(pilot.editor)["case"]
    links = {link["message_id"]: link for link in current["links"]}
    assert "I06" in links, "Media reuse must be offered even when event descriptions differ"
    current = decide_link(pilot.editor, current, links["I06"], kind="reused_media")
    actual = next(link for link in current["links"] if link["message_id"] == "I06")
    assert actual["status"] == "confirmed"
    assert actual["kind"] == "reused_media"
    assert all(link["status"] != "confirmed" for link in current["links"] if link["message_id"] == "I07")
    assert all(claim["verdict"] == "unverified" for claim in current["draft"]["claims"])


def test_editor_can_propose_an_unmatched_material_manually_without_confirming_it(pilot):
    import_case_materials(pilot.editor)
    current = start_case(pilot.editor, "I08")["case"]
    assert "I05" not in {link["message_id"] for link in current["links"]}
    current = ok(pilot.editor.request("POST", f"/api/editor/cases/{current['id']}/links", json={
        "expected_version": current["working_version"], "message_id": "I05", "kind": "narrative",
        "reason": "Редактор вручную добавляет контекст для проверки, не утверждая тождество эпизодов.",
    }))
    manual = next(link for link in current["links"] if link["message_id"] == "I05")
    assert manual["status"] == "pending"
    assert manual["kind"] == "narrative"
    assert all(claim["verdict"] == "unverified" for claim in current["draft"]["claims"])


def test_rejection_removes_active_claims_but_preserves_original_observation(pilot):
    import_case_materials(pilot.editor)
    current = start_case(pilot.editor)["case"]
    link = next(entry for entry in current["links"] if entry["message_id"] == "I06")
    current = decide_link(pilot.editor, current, link, status="rejected", kind="reused_media")
    assert not any("I06-claim-1" in claim["source_claim_ids"] for claim in current["draft"]["claims"])
    assert not any(evidence["message_id"] == "I06" for evidence in current["draft"]["evidence"])
    original = ok(pilot.editor.request("GET", "/api/editor/raw/I06"))
    assert "EDITOR_ONLY_I06_SENTINEL" in original["raw_text"]
    assert any(entry["action"] == "link_decided" for entry in current["history"])


def test_manual_claim_and_evidence_get_canonical_ids_without_rebinding_existing_evidence(pilot):
    current = prepare_case(pilot, publish=False)
    current = ok(pilot.editor.request("POST", f"/api/editor/cases/{current['id']}/links", json={
        "expected_version": current["working_version"], "message_id": "I08", "kind": "narrative",
        "reason": "Ручной учебный пример связи материала для отдельного вопроса; тождество эпизодов не утверждается.",
    }))
    link = next(entry for entry in current["links"] if entry["message_id"] == "I08")
    current = decide_link(pilot.editor, current, link, kind="narrative")
    bad = deepcopy(current["draft"])
    existing = next(entry for entry in bad["evidence"] if entry["message_id"] != "I08")
    existing["message_id"] = "I08"
    ok(pilot.editor.request("PUT", f"/api/editor/cases/{current['id']}/draft", json={
        "expected_version": current["working_version"], **bad,
    }), 422)

    draft = deepcopy(current["draft"])
    draft["claims"] = [claim for claim in draft["claims"] if "I08-claim-1" not in claim["source_claim_ids"]]
    draft["evidence"] = [entry for entry in draft["evidence"] if entry["message_id"] != "I08"]
    draft["evidence"].append({
        "id": "new_evidence_manual", "message_id": "I08", "kind": "source_text", "locator": "Текст публикации",
        "summary": "Источник сообщает об ограждении прохода; независимые основания отсутствуют.",
        "limitations": "Место и время сообщения не установлены; это отдельный вопрос, а не подтверждение основного эпизода.",
    })
    draft["claims"].append({
        "id": "new_claim_manual", "text": "Источник сообщает об ограждении прохода.",
        "source_claim_ids": ["I08-claim-1"], "verdict": "insufficient",
        "explanation": "В наличии лишь единичное сообщение; факт требует независимой проверки.",
        "limitations": "Место и время неизвестны.", "next_step": "Проверить место и время по дополнительным материалам.",
        "evidence_links": [{"evidence_id": "new_evidence_manual", "relation": "context", "explanation": "Фиксирует наличие сообщения и его ограничения."}],
    })
    current = save_case(pilot.editor, current, draft)
    canonical_claim = next(claim for claim in current["draft"]["claims"] if "I08-claim-1" in claim["source_claim_ids"])
    canonical_evidence = next(entry for entry in current["draft"]["evidence"] if entry["message_id"] == "I08")
    assert canonical_claim["id"].startswith("cc_")
    assert canonical_evidence["id"].startswith("ev_")
    assert canonical_claim["evidence_links"][0]["evidence_id"] == canonical_evidence["id"]
    current = publish_case(pilot.editor, approve_case(pilot.editor, current), key="manual-publish")
    visible = public_case(pilot.journalist, current["id"])
    encoded = json.dumps(visible, ensure_ascii=False)
    assert "I08-claim-1" not in encoded and "new_claim_manual" not in encoded and "new_evidence_manual" not in encoded


def test_claims_require_their_own_evidence_and_scoped_editorial_decision(pilot):
    import_case_materials(pilot.editor)
    current = start_case(pilot.editor)["case"]
    ok(pilot.editor.request("POST", f"/api/editor/cases/{current['id']}/approve", json={
        "expected_version": current["working_version"],
    }), 422)
    current = review_case(pilot.editor, confirm_episode(pilot.editor, current))
    draft = deepcopy(current["draft"])
    assert len(draft["claims"]) >= 3
    worked = next(claim for claim in draft["claims"] if "I02-claim-2" in claim["source_claim_ids"])
    served = next(claim for claim in draft["claims"] if "I03-claim-2" in claim["source_claim_ids"])
    assert worked["id"] != served["id"], "Работа и служба не являются одним атомарным утверждением"
    assert "работал" in worked["text"] and "служил" in served["text"]
    draft["claims"][0]["verdict"] = "refuted"
    draft["claims"][0]["explanation"] = "Это объяснение само по себе не является противоречащим доказательством."
    current = save_case(pilot.editor, current, draft)
    ok(pilot.editor.request("POST", f"/api/editor/cases/{current['id']}/approve", json={
        "expected_version": current["working_version"],
    }), 422)

    draft = deepcopy(current["draft"])
    draft["claims"][0]["verdict"] = "insufficient"
    current = save_case(pilot.editor, current, draft)
    current = approve_case(pilot.editor, current)
    assert current["draft_status"] == "approved"
    assert current["publication_status"] == "unpublished"
    assert {claim["verdict"] for claim in current["draft"]["claims"]} >= {"unsupported", "insufficient"}


@pytest.mark.parametrize("field,value", [("source_name", "Подменённый источник"), ("published_at", "2000-01-01T00:00:00Z")])
def test_client_cannot_invent_source_attribution_on_an_evidence_record(pilot, field, value):
    current = prepare_case(pilot, publish=False)
    draft = deepcopy(current["draft"])
    draft["evidence"][0][field] = value
    ok(pilot.editor.request("PUT", f"/api/editor/cases/{current['id']}/draft", json={
        "expected_version": current["working_version"], **draft,
    }), 422)


def test_unknown_claim_and_unlinked_message_cannot_become_approved_evidence(pilot):
    current = prepare_case(pilot, publish=False)
    for kind in ("claim", "message"):
        draft = deepcopy(current["draft"])
        if kind == "claim":
            draft["claims"][0]["source_claim_ids"] = ["not-an-observed-source-claim"]
        else:
            draft["evidence"][0]["message_id"] = "I08"
        ok(pilot.editor.request("PUT", f"/api/editor/cases/{current['id']}/draft", json={
            "expected_version": current["working_version"], **draft,
        }), 422)


def test_late_material_changes_only_draft_then_new_release_and_withdrawal(pilot):
    current = prepare_case(pilot)
    before = public_case(pilot.journalist, current["id"])
    assert all(claim["id"].startswith("cc_") for claim in before["claims"])
    assert {claim["verdict"] for claim in before["claims"]} >= {"unsupported", "insufficient"}
    assert before["publication_count"] == 5
    assert before["chain_count"] > 0
    military_citations = [entry for claim in before["claims"] for entry in claim["attributions"] if entry["chain_id"] == "chain_7b21"]
    assert len({entry["source_name"] for entry in military_citations}) == 3, "Перепечатка и перевод должны сохранить общую цепочку происхождения"
    assert {entry["reporting_role"] for entry in military_citations} == {"assertion", "reprint", "translation"}
    assert len(before["timeline"]) == 5
    assert all(entry["id"].startswith("tl_") for entry in before["timeline"])
    assert before["timeline"][0]["event_at"] is None

    import_case_materials(pilot.editor, "late")
    current = get_case(pilot.editor, current["id"])
    assert current["draft_status"] == "draft"
    assert current["working_version"] > before["revision"]
    assert public_case(pilot.journalist, current["id"]) == before
    current = review_case(pilot.editor, confirm_episode(pilot.editor, current, include_late=True), late=True)
    current = approve_case(pilot.editor, current)
    assert public_case(pilot.journalist, current["id"]) == before
    current = publish_case(pilot.editor, current, key="publish-late")
    after = public_case(pilot.journalist, current["id"])
    assert after["revision"] > before["revision"]
    assert after["summary"] != before["summary"]
    ok(pilot.journalist.request("POST", f"/api/journalist/cases/{current['id']}/lease", json={"revision": before["revision"]}), 409)

    revoke_case(pilot.editor, current)
    denied = ok(pilot.journalist.request("GET", f"/api/journalist/cases/{current['id']}"), 410)
    assert_no_raw(denied)
    assert "case" not in denied
    assert current["id"] not in {entry["id"] for entry in ok(pilot.journalist.request("GET", "/api/journalist/cases"))["items"]}


def test_stale_case_writes_and_publish_retries_preserve_versions(pilot):
    current = prepare_case(pilot, publish=False)
    request = {"expected_version": current["working_version"], "idempotency_key": "release-once"}
    first = ok(pilot.editor.request("POST", f"/api/editor/cases/{current['id']}/publish", json=request))
    retried = ok(pilot.editor.request("POST", f"/api/editor/cases/{current['id']}/publish", json=request))
    assert retried["working_version"] == first["working_version"]
    stale = {"expected_version": current["working_version"], **current["draft"]}
    ok(pilot.editor.request("PUT", f"/api/editor/cases/{current['id']}/draft", json=stale), 409)
    assert public_case(pilot.journalist, current["id"])["revision"] == current["approved_version"]


@pytest.mark.parametrize("delivery_class", ["EDITOR_ONLY", "MANAGED_REMOTE"])
def test_stricter_case_release_closes_old_personal_projection(pilot, delivery_class):
    current = prepare_case(pilot)
    before = public_case(pilot.journalist, current["id"])
    current = save_case(pilot.editor, current, delivery_class=delivery_class)
    current = approve_case(pilot.editor, current)
    assert public_case(pilot.journalist, current["id"]) == before
    current = publish_case(pilot.editor, current, key=f"publish-{delivery_class}")
    ok(pilot.journalist.request("GET", f"/api/journalist/cases/{current['id']}"), 403)
    assert ok(pilot.journalist.request("GET", "/api/journalist/cases"))["items"] == []


def test_journalist_direct_requests_cannot_read_investigation_drafts_or_sources(pilot):
    current = prepare_case(pilot)
    for path in (
        "/api/editor/casework/feed", f"/api/editor/cases/{current['id']}",
        "/api/editor/raw/I01", "/api/items", "/media_ua/restricted-fixture.txt",
    ):
        denied = ok(pilot.journalist.request("GET", path), 403)
        assert_no_raw(denied)
    ok(pilot.journalist.request("POST", "/api/editor/cases/from-message", json={
        "message_id": "I01", "idempotency_key": "forbidden-start",
    }), 403)


def test_published_case_and_source_ingestion_are_persistent(pilot):
    from app.main import create_app

    current = prepare_case(pilot)
    before = public_case(pilot.journalist, current["id"])
    with TestClient(create_app(pilot.settings)) as restarted:
        editor = login(restarted, "editor")
        assert len(import_case_materials(editor)["items"]) == 8
        assert get_case(editor, current["id"])["working_version"] == current["working_version"]
        journalist = login(restarted, "journalist")
        assert public_case(journalist, current["id"]) == before
