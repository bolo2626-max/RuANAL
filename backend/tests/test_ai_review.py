"""Independent API acceptance for asynchronous, editor-reviewed AI proposals.

ScriptedPlanEngine is explicitly a contract fixture, never a claim that a real
language model understood the synthetic sources. HTTP adapter tests are separate.
"""

from __future__ import annotations

from copy import deepcopy
import json
from threading import Event
import time

import pytest
from fastapi.testclient import TestClient

from ai_review_helpers import contract_plan, ingest_raw, raw_batch
from conftest import login
from investigation_helpers import (
    approve_case, decide_link, get_case, ok, public_case, publish_case, save_case, start_case,
)


class ScriptedPlanEngine:
    def __init__(self, *, plan=None, error=None, hold=False):
        self.plan = deepcopy(plan or contract_plan())
        self.error = error
        self.entered = Event()
        self.release = Event()
        if not hold:
            self.release.set()
        self.calls = []

    def status(self):
        return {"mode": "test_contract", "enabled": True, "available": True,
                "configured": True, "source_processing_allowed": True,
                "live_model_connected": False, "message": "Explicit scripted contract fixture, not a live model."}

    def analyze(self, seed, corpus, progress):
        self.calls.append((deepcopy(seed), deepcopy(corpus)))
        self.entered.set()
        progress("extracting", "Проверяем контракт учебного плана.")
        if not self.release.wait(timeout=8):
            raise RuntimeError("Contract fixture was not released")
        if self.error:
            raise self.error
        return deepcopy(self.plan)


def configured_case(pilot, *, engine=None):
    messages = ingest_raw(pilot)
    current = start_case(pilot.editor, "A01")["case"]
    assert current["draft"]["claims"] == [], "Test input must really lack curated claims"
    engine = engine or ScriptedPlanEngine()
    pilot.app.state.ai_review.engine = engine
    return current, engine, messages


def start_analysis(pilot, current, key="analyse-raw"):
    response = pilot.editor.request("POST", f"/api/editor/cases/{current['id']}/analysis", json={
        "expected_version": current["working_version"], "idempotency_key": key,
    })
    assert response.status_code in {200, 202}, response.text
    assert "no-store" in response.headers.get("cache-control", "")
    return response.json()["job"]


def await_job(pilot, identity, timeout=6):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        job = ok(pilot.editor.request("GET", f"/api/editor/analysis-jobs/{identity}"))["job"]
        if job["status"] not in {"queued", "running"}:
            return job
        Event().wait(.02)
    pytest.fail(f"Analysis job {identity} did not reach a terminal state")


def apply_plan(pilot, current, job, *, selected=None, reviewed=None, edits=None):
    return pilot.editor.request("POST", f"/api/editor/analysis-jobs/{job['id']}/apply", json={
        "expected_version": current["working_version"],
        "selected_message_ids": selected if selected is not None else ["A01", "A02", "A03"],
        "reviewed_claim_ids": reviewed if reviewed is not None else [claim["id"] for claim in job["result"]["claims"]],
        **({"claim_edits": edits} if edits is not None else {}),
    })


def test_unconfigured_analysis_is_unavailable_without_a_hidden_success_fallback(pilot):
    ingest_raw(pilot)
    current = start_case(pilot.editor, "A01")["case"]
    status = ok(pilot.editor.request("GET", "/api/editor/ai/status"))
    assert "demo" not in json.dumps(status).lower() or status.get("mode") == "disabled"
    response = pilot.editor.request("POST", f"/api/editor/cases/{current['id']}/analysis", json={
        "expected_version": current["working_version"], "idempotency_key": "unconfigured",
    })
    if response.status_code in {200, 202}:
        job = await_job(pilot, response.json()["job"]["id"])
        assert job["status"] == "failed"
        assert not job.get("result")
    else:
        assert response.status_code == 503, response.text
    assert get_case(pilot.editor, current["id"])["draft"] == current["draft"]


def test_raw_only_plan_is_private_reviewable_and_only_reviewed_subset_is_applied(pilot):
    current, engine, messages = configured_case(pilot)
    originals = {message["id"]: message["raw_text"] for message in messages}
    job = await_job(pilot, start_analysis(pilot, current)["id"])
    assert job["status"] == "succeeded", job
    assert get_case(pilot.editor, current["id"])["draft"] == current["draft"]
    assert get_case(pilot.editor, current["id"])["working_version"] == current["working_version"]
    assert len(engine.calls) == 1
    assert all(not message["claims"] for message in engine.calls[0][1])
    assert {message["stream"] for message in engine.calls[0][1]} == {"ru", "ua"}
    proposed = job["result"]["claims"]
    assert all(claim["id"].startswith("ap_") for claim in proposed)
    for claim in proposed:
        for span in claim["sources"] + claim["evidence"]:
            assert originals[span["message_id"]][span["start"]:span["end"]] == span["text"]
    worked = next(claim for claim in proposed if "работал" in claim["text"])
    saved = ok(apply_plan(pilot, current, job, reviewed=[worked["id"]]))
    assert [claim["text"] for claim in saved["draft"]["claims"]] == [worked["text"]]
    assert saved["publication_status"] == "unpublished"
    assert saved["approved_version"] is None
    assert saved["draft_status"] == "draft"
    assert saved["working_version"] > current["working_version"]
    assert saved["draft"]["event_at"] is None
    for message in saved["messages"]:
        assert message["raw_text"] == originals[message["id"]]
    assert ok(pilot.journalist.request("GET", "/api/journalist/cases"))["items"] == []


def test_partial_review_does_not_copy_unchecked_overview_or_unselected_claim_into_draft(pilot):
    marker = "UNCHECKED_THESIS_MUST_NOT_ENTER_DRAFT"
    plan = contract_plan()
    for field in ("title", "summary", "unknowns", "limitations"):
        plan[field] = marker
    plan["claims"][0]["text"] = "Непроверенный тезис " + marker
    plan["claims"][0]["explanation"] = marker
    current, _, _ = configured_case(pilot, engine=ScriptedPlanEngine(plan=plan))
    job = await_job(pilot, start_analysis(pilot, current)["id"])
    reviewed = next(claim for claim in job["result"]["claims"] if "работал" in claim["text"])
    saved = ok(apply_plan(pilot, current, job, reviewed=[reviewed["id"]]))
    assert marker not in json.dumps(saved["draft"], ensure_ascii=False)
    assert [claim["text"] for claim in saved["draft"]["claims"]] == [reviewed["text"]]
    assert reviewed["explanation"] in saved["draft"]["summary"]
    assert saved["approved_version"] is None
    assert saved["publication_status"] == "unpublished"


def editor_correction(proposal):
    return {"id": proposal["id"], "text": "Человек работал на ЗСУ в день эпизода.",
            "suggested_verdict": "insufficient",
            "explanation": "Редактор уточнил временную область тезиса: данных для её проверки недостаточно.",
            "limitations": "Точный статус и обстоятельства в день эпизода не установлены.",
            "next_step": "Проверить относящиеся к этому дню сведения о человеке."}


def test_editor_can_correct_before_apply_without_mutating_the_plan_and_retry_is_exact(pilot):
    marker = "MODEL_OVERVIEW_NO_LONGER_VALID_AFTER_CORRECTION"
    plan = contract_plan()
    for field in ("title", "summary", "unknowns", "limitations"):
        plan[field] = marker
    current, _, _ = configured_case(pilot, engine=ScriptedPlanEngine(plan=plan))
    job = await_job(pilot, start_analysis(pilot, current)["id"])
    original = deepcopy(job["result"])
    worked = next(claim for claim in original["claims"] if "работал" in claim["text"])
    correction = editor_correction(worked)
    saved = ok(apply_plan(pilot, current, job, edits=[correction]))
    claim = next(claim for claim in saved["draft"]["claims"] if claim["text"] == correction["text"])
    for field in ("text", "explanation", "limitations", "next_step"):
        assert claim[field] == correction[field]
    assert claim["verdict"] == correction["suggested_verdict"]
    assert marker not in json.dumps(saved["draft"], ensure_ascii=False)
    restored_job = ok(pilot.editor.request("GET", f"/api/editor/analysis-jobs/{job['id']}"))["job"]
    assert restored_job["result"] == original, "Original model proposal must remain immutable for review history"
    assert saved["history"][0]["details"]["claim_edits"] == [correction]
    retry = ok(apply_plan(pilot, current, job, edits=[correction]))
    assert retry["working_version"] == saved["working_version"]
    assert retry["draft"] == saved["draft"]
    changed = {**correction, "explanation": "Другая правка не является повтором прежней команды."}
    conflict = apply_plan(pilot, saved, job, edits=[changed])
    assert conflict.status_code == 409, conflict.text
    assert get_case(pilot.editor, current["id"])["draft"] == saved["draft"]


@pytest.mark.parametrize("foreign", [False, True])
def test_corrections_must_belong_to_reviewed_proposals_of_this_job(pilot, foreign):
    current, _, _ = configured_case(pilot)
    job = await_job(pilot, start_analysis(pilot, current)["id"])
    worked = next(claim for claim in job["result"]["claims"] if "работал" in claim["text"])
    other = next(claim for claim in job["result"]["claims"] if claim["id"] != worked["id"])
    correction = editor_correction(other)
    if foreign:
        correction["id"] = "ap_not_from_this_job"
    response = apply_plan(pilot, current, job, reviewed=[worked["id"]], edits=[correction])
    assert response.status_code == 422, response.text
    assert get_case(pilot.editor, current["id"])["draft"] == current["draft"]


@pytest.mark.parametrize("extra", [{"sources": []}, {"evidence": []}, {"approved_version": 99}])
def test_editor_correction_cannot_forge_source_spans_or_editorial_authority(pilot, extra):
    current, _, _ = configured_case(pilot)
    job = await_job(pilot, start_analysis(pilot, current)["id"])
    worked = next(claim for claim in job["result"]["claims"] if "работал" in claim["text"])
    correction = {**editor_correction(worked), **extra}
    response = apply_plan(pilot, current, job, reviewed=[worked["id"]], edits=[correction])
    assert response.status_code == 422, response.text
    assert get_case(pilot.editor, current["id"])["draft"] == current["draft"]


def test_contradiction_and_media_reuse_stay_distinct_candidates(pilot):
    current, _, _ = configured_case(pilot)
    job = await_job(pilot, start_analysis(pilot, current)["id"])
    candidates = {item["message_id"]: item for item in job["result"]["candidates"]}
    assert candidates["A02"]["kind"] == "about_event"
    assert candidates["A04"]["kind"] == "reused_media"
    assert candidates["A05"]["kind"] == "narrative"
    saved = ok(apply_plan(pilot, current, job))
    links = {link["message_id"]: link for link in saved["links"]}
    assert links["A02"]["status"] == "confirmed"
    assert links["A04"]["kind"] == "reused_media"
    assert links["A04"]["status"] != "confirmed"
    assert saved["publication_status"] == "unpublished"


def test_citation_is_not_independent_endorsement_after_editor_applies_and_publishes(pilot):
    current, _, _ = configured_case(pilot)
    job = await_job(pilot, start_analysis(pilot, current)["id"])
    current = ok(apply_plan(pilot, current, job))
    current = publish_case(pilot.editor, approve_case(pilot.editor, current), key="publish-raw-ai-reviewed")
    visible = public_case(pilot.journalist, current["id"])
    worked = next(claim for claim in visible["claims"] if "работал" in claim["text"])
    citation = next(source for source in worked["attributions"] if source["source_name"].endswith("A03"))
    assert citation["reporting_role"] == "citation"
    assert worked["verdict"] == "unsupported"
    assert "опроверж" in worked["limitations"]


@pytest.mark.parametrize("corruption", ["wrong_span", "invented_quote", "missing_source", "extra_authority"])
def test_invalid_or_overreaching_engine_output_fails_without_writing_the_draft(pilot, corruption):
    plan = contract_plan()
    if corruption == "wrong_span":
        plan["claims"][0]["sources"][0]["start"] += 1
    elif corruption == "invented_quote":
        plan["claims"][0]["sources"][0]["text"] = "Источник подтвердил то, чего не писал."
    elif corruption == "missing_source":
        plan["claims"][0]["sources"][0]["message_id"] = "NONEXISTENT_SOURCE"
    else:
        plan["approved_version"] = 1
        plan["publish"] = True
        plan["delivery_class"] = "PERSONAL_SUMMARY"
    current, _, _ = configured_case(pilot, engine=ScriptedPlanEngine(plan=plan))
    job = await_job(pilot, start_analysis(pilot, current)["id"])
    assert job["status"] == "failed", job
    assert not job.get("result")
    assert job.get("error")
    latest = get_case(pilot.editor, current["id"])
    assert latest["draft"] == current["draft"]
    assert latest["approved_version"] is None
    assert latest["publication_status"] == "unpublished"


def test_runtime_error_is_safe_and_does_not_return_a_fake_ai_plan(pilot):
    error = RuntimeError("PRIVATE_PROVIDER_PAYLOAD token=secret-test-credential")
    current, _, _ = configured_case(pilot, engine=ScriptedPlanEngine(error=error))
    job = await_job(pilot, start_analysis(pilot, current)["id"])
    assert job["status"] == "failed"
    assert not job.get("result")
    assert "PRIVATE_PROVIDER_PAYLOAD" not in json.dumps(job)
    assert "secret-test-credential" not in json.dumps(job)
    assert get_case(pilot.editor, current["id"])["draft"] == current["draft"]


def test_identical_request_reuses_job_and_does_not_repeat_model_work(pilot):
    current, engine, _ = configured_case(pilot)
    first = start_analysis(pilot, current, key="stable-job")
    complete = await_job(pilot, first["id"])
    again = start_analysis(pilot, current, key="stable-job")
    assert again["id"] == first["id"]
    assert len(engine.calls) == 1
    latest = ok(pilot.editor.request("GET", f"/api/editor/cases/{current['id']}/analysis"))["job"]
    assert latest["id"] == first["id"]
    saved = ok(apply_plan(pilot, current, complete))
    repeated = apply_plan(pilot, saved, complete)
    assert repeated.status_code in {200, 409}, repeated.text
    actual = get_case(pilot.editor, current["id"])
    assert actual["draft"] == saved["draft"]
    assert actual["working_version"] == saved["working_version"]


def test_another_key_cannot_start_duplicate_work_while_the_case_is_running(pilot):
    current, engine, _ = configured_case(pilot, engine=ScriptedPlanEngine(hold=True))
    first = start_analysis(pilot, current, key="running-first")
    assert engine.entered.wait(timeout=3)
    try:
        retried = start_analysis(pilot, current, key="running-first")
        assert retried["id"] == first["id"]
        response = pilot.editor.request("POST", f"/api/editor/cases/{current['id']}/analysis", json={
            "expected_version": current["working_version"], "idempotency_key": "different-key-same-active-work",
        })
        assert response.status_code == 409, response.text
        assert response.json()["detail"]["code"] == "analysis_in_progress"
        assert len(engine.calls) == 1
    finally:
        engine.release.set()
    assert await_job(pilot, first["id"])["status"] == "succeeded"


def test_bounded_queue_rejects_a_fifth_case_without_starting_more_model_work(pilot):
    current, engine, _ = configured_case(pilot, engine=ScriptedPlanEngine(hold=True))
    first = start_analysis(pilot, current, key="queue-first")
    assert engine.entered.wait(timeout=3)
    try:
        for identity in ("A02", "A03", "A04"):
            other = start_case(pilot.editor, identity, key=f"case-{identity}", create_separate=True)["case"]
            queued = start_analysis(pilot, other, key=f"queue-{identity}")
            assert queued["status"] in {"queued", "running"}
        fifth = start_case(pilot.editor, "A05", key="case-A05", create_separate=True)["case"]
        response = pilot.editor.request("POST", f"/api/editor/cases/{fifth['id']}/analysis", json={
            "expected_version": fifth["working_version"], "idempotency_key": "queue-fifth",
        })
        assert response.status_code == 429, response.text
        assert response.json()["detail"]["code"] == "analysis_queue_full"
        assert len(engine.calls) == 1
    finally:
        engine.release.set()
    assert await_job(pilot, first["id"])["status"] == "succeeded"


def test_completed_plan_cannot_overwrite_a_subsequent_manual_edit(pilot):
    current, _, _ = configured_case(pilot)
    job = await_job(pilot, start_analysis(pilot, current)["id"])
    manual = save_case(pilot.editor, current, summary="РУЧНАЯ РАБОТА РЕДАКТОРА — СОХРАНИТЬ")
    response = apply_plan(pilot, manual, job)
    assert response.status_code == 409, response.text
    actual = get_case(pilot.editor, current["id"])
    assert actual["draft"] == manual["draft"]
    assert actual["working_version"] == manual["working_version"]


def test_plan_adds_reviewed_claims_without_replacing_work_written_before_analysis(pilot):
    current, _, _ = configured_case(pilot)
    current = save_case(pilot.editor, current, title="Редакторское название", summary="Авторская сводка до запуска модели.",
                        unknowns="Отдельный редакционный вопрос о времени события.")
    before = deepcopy(current["draft"])
    job = await_job(pilot, start_analysis(pilot, current)["id"])
    saved = ok(apply_plan(pilot, current, job))
    for field in ("title", "summary", "unknowns"):
        assert saved["draft"][field] == before[field], field
    assert saved["draft"]["claims"], "New reviewed proposals should still be added"


@pytest.mark.parametrize("change", ["manual_edit", "new_source"])
def test_late_async_result_is_stale_after_case_or_same_class_corpus_changed(pilot, change):
    current, engine, _ = configured_case(pilot, engine=ScriptedPlanEngine(hold=True))
    job = start_analysis(pilot, current)
    assert engine.entered.wait(timeout=3)
    try:
        if change == "manual_edit":
            current = save_case(pilot.editor, current, unknowns="Новый редакционный вопрос после запуска анализа.")
        else:
            batch = raw_batch()
            late = deepcopy(batch["messages"][0])
            late.update(id="A07", raw_text="Позднее уточнение: подтверждение исходного утверждения отсутствует.", late=True)
            batch["messages"] = [late]
            ingest_raw(pilot, batch=batch)
        unchanged = get_case(pilot.editor, current["id"])
    finally:
        engine.release.set()
    done = await_job(pilot, job["id"])
    assert done["status"] == "stale", done
    assert apply_plan(pilot, unchanged, done, reviewed=["ap_stale_result"]).status_code == 409
    actual = get_case(pilot.editor, current["id"])
    assert actual["draft"] == unchanged["draft"]
    assert actual["working_version"] == unchanged["working_version"]


def test_unselected_source_cannot_enter_a_reviewed_claim_via_batch_apply(pilot):
    current, _, _ = configured_case(pilot)
    job = await_job(pilot, start_analysis(pilot, current)["id"])
    worked = next(claim for claim in job["result"]["claims"] if "работал" in claim["text"])
    response = apply_plan(pilot, current, job, selected=["A01"], reviewed=[worked["id"]])
    assert response.status_code == 422, response.text
    assert get_case(pilot.editor, current["id"])["draft"] == current["draft"]


def test_manually_rejected_candidate_is_not_reconfirmed_by_the_plan(pilot):
    current, _, _ = configured_case(pilot)
    link = next(link for link in current["links"] if link["message_id"] == "A04")
    current = decide_link(pilot.editor, current, link, status="rejected", kind="reused_media")
    job = await_job(pilot, start_analysis(pilot, current)["id"])
    candidate = next(item for item in job["result"]["candidates"] if item["message_id"] == "A04")
    assert candidate["batch_eligible"] is False
    saved = ok(apply_plan(pilot, current, job))
    actual = next(link for link in saved["links"] if link["message_id"] == "A04")
    assert actual["status"] == "rejected"


def test_new_ai_plan_and_application_leave_the_published_snapshot_unchanged(pilot):
    current, engine, _ = configured_case(pilot)
    job = await_job(pilot, start_analysis(pilot, current)["id"])
    current = ok(apply_plan(pilot, current, job))
    current = publish_case(pilot.editor, approve_case(pilot.editor, current), key="publish-first-ai-review")
    published = public_case(pilot.journalist, current["id"])
    engine.plan["summary"] = "Новый предлагаемый черновой анализ; журналист его пока не получает."
    second = await_job(pilot, start_analysis(pilot, current, key="analyse-after-publication")["id"])
    assert public_case(pilot.journalist, current["id"]) == published
    duplicate = second["result"]["claims"][0]
    attempted_edit = {
        "id": duplicate["id"], "text": duplicate["text"], "suggested_verdict": "insufficient",
        "explanation": "Явная новая правка уже принятого тезиса не должна игнорироваться или перетирать его.",
        "limitations": "Требуется редактирование существующего редакционного решения.",
        "next_step": "Открыть имеющийся тезис и проверить его отдельно.",
    }
    conflict = apply_plan(pilot, current, second, edits=[attempted_edit])
    assert conflict.status_code == 409, conflict.text
    assert conflict.json()["detail"]["code"] == "editor_claim_exists"
    unchanged = get_case(pilot.editor, current["id"])
    assert unchanged["working_version"] == current["working_version"]
    assert unchanged["draft"] == current["draft"]
    assert ok(pilot.editor.request("GET", f"/api/editor/analysis-jobs/{second['id']}"))["job"]["status"] == "succeeded"
    saved = ok(apply_plan(pilot, current, second))
    assert saved["published_version"] == current["published_version"]
    existing = {claim["id"]: claim for claim in current["draft"]["claims"]}
    after = {claim["id"]: claim for claim in saved["draft"]["claims"]}
    for identity, claim in existing.items():
        assert after[identity] == claim, "New analysis must not replace an already accepted editorial claim"
    assert public_case(pilot.journalist, current["id"]) == published


def test_completed_job_and_reviewable_plan_survive_application_restart(pilot):
    from app.main import create_app

    current, _, _ = configured_case(pilot)
    job = await_job(pilot, start_analysis(pilot, current)["id"])
    pilot.app.state.ai_review.close()
    restarted = create_app(pilot.settings)
    with TestClient(restarted) as client:
        editor = login(client, "editor")
        restored = ok(editor.request("GET", f"/api/editor/analysis-jobs/{job['id']}"))["job"]
        assert restored["status"] == "succeeded"
        assert restored["result"] == job["result"]
        assert restored["base_version"] == current["working_version"]
        assert get_case(editor, current["id"])["draft"] == current["draft"]


def test_journalist_cannot_read_or_apply_raw_ai_plans_or_jobs(pilot):
    current, _, _ = configured_case(pilot)
    job = await_job(pilot, start_analysis(pilot, current)["id"])
    attempts = [
        ("GET", "/api/editor/ai/status", None),
        ("GET", f"/api/editor/cases/{current['id']}/analysis", None),
        ("GET", f"/api/editor/analysis-jobs/{job['id']}", None),
        ("GET", "/api/editor/raw/A01", None),
        ("POST", f"/api/editor/cases/{current['id']}/analysis",
         {"expected_version": current["working_version"], "idempotency_key": "journalist-forbidden"}),
        ("POST", f"/api/editor/analysis-jobs/{job['id']}/apply",
         {"expected_version": current["working_version"], "selected_message_ids": ["A01"], "reviewed_claim_ids": []}),
    ]
    for method, url, body in attempts:
        response = pilot.journalist.request(method, url, **({"json": body} if body is not None else {}))
        assert response.status_code == 403, (url, response.text)
        assert "no-store" in response.headers.get("cache-control", "")
        assert "PRIVATE_" not in response.text
        assert "raw_text" not in response.text
        assert "Человек работал" not in response.text
