"""Ukrainian editorial output must not rewrite sources or invent provenance.

This exercises the real labelled classroom adapter, never a live language model.
The provider's requested language is checked separately in its HTTP contract test.
"""
from __future__ import annotations

from copy import deepcopy
import json

import pytest

from app.ai_review.provider import AiReviewEngine
from investigation_helpers import (
    approve_case, assert_no_raw, create_article, get_case, import_case_materials,
    ok, public_case, publish_case, start_case,
)
from test_ai_review import apply_plan, await_job, start_analysis


def classroom_job(pilot, seed="I01"):
    feed = import_case_materials(pilot.editor)
    originals = {message["id"]: message["raw_text"] for message in feed["items"]}
    current = start_case(pilot.editor, seed)["case"]
    pilot.app.state.ai_review.engine = AiReviewEngine(pilot.settings.model_copy(update={"ai_mode": "demo"}))
    status = ok(pilot.editor.request("GET", "/api/editor/ai/status"))
    assert status["mode"] == "demo" and status["available"] is True
    assert status["live_model_connected"] is False
    assert "Справжня модель не використовується" in status["reason"]
    job = await_job(pilot, start_analysis(pilot, current, key=f"uk-classroom-{seed}")["id"])
    assert job["status"] == "succeeded", job
    return current, job, originals


@pytest.mark.parametrize("seed", ["I01", "I02"])
def test_ukrainian_editorial_pipeline_preserves_original_quotes_chains_and_access(pilot, seed):
    current, job, originals = classroom_job(pilot, seed)
    plan = job["result"]
    assert plan["metadata"]["mode"] == "demo"
    assert plan["metadata"]["model"] is None
    assert plan["title"] == "Що відомо про запис біля зупинки"
    assert "без мовної моделі" in plan["limitations"]
    assert "Відеофайла немає" in plan["limitations"]
    assert get_case(pilot.editor, current["id"])["draft"] == current["draft"]

    claims = {claim["text"]: claim for claim in plan["claims"]}
    worked = claims["Людина працювала на ЗСУ."]
    assert worked["suggested_verdict"] == "unsupported"
    assert "не доводить хибність" in worked["explanation"]
    assert worked["sources"][0]["text"] == "Человек работал на ЗСУ."
    quotations = [quote for candidate in plan["candidates"] for quote in candidate["quotes"]]
    quotations += [quote for claim in plan["claims"] for quote in claim["sources"] + claim["evidence"]]
    for quote in quotations:
        assert originals[quote["message_id"]][quote["start"]:quote["end"]] == quote["text"]

    for path in ("/api/editor/casework/feed", f"/api/editor/analysis-jobs/{job['id']}", f"/api/editor/cases/{current['id']}"):
        denied = pilot.journalist.request("GET", path)
        assert denied.status_code == 403, denied.text
        assert "no-store" in denied.headers["cache-control"]
        assert_no_raw(denied.json())
    assert pilot.journalist.request("GET", f"/api/journalist/cases/{current['id']}").status_code == 404

    selected = [candidate["message_id"] for candidate in plan["candidates"] if candidate["batch_eligible"]]
    assert set(selected) == {"I01", "I02", "I03", "I04", "I05"}
    current = ok(apply_plan(pilot, current, job, selected=selected))
    assert current["draft_status"] == "draft" and current["published_version"] is None
    assert all(check["status"] == "unreviewed" for evidence in current["draft"]["evidence"] for check in evidence["checks"].values())
    current = publish_case(pilot.editor, approve_case(pilot.editor, current))
    published = public_case(pilot.journalist, current["id"])
    visible = {claim["text"]: claim for claim in published["claims"]}
    military = visible["Об’єкт удару був військовим."]["attributions"]
    worked_sources = visible["Людина працювала на ЗСУ."]["attributions"]
    served_sources = visible["Людина служила в ЗСУ."]["attributions"]
    assert {source["reporting_role"] for source in military} == {"assertion", "reprint", "translation"}
    assert {source["reporting_role"] for source in worked_sources} == {"assertion", "citation"}
    military_chains = {source["chain_id"] for source in military}
    worked_chains = {source["chain_id"] for source in worked_sources}
    served_chains = {source["chain_id"] for source in served_sources}
    assert len(military_chains) == len(worked_chains) == len(served_chains) == 1
    assert None not in military_chains | worked_chains | served_chains
    original_chains = {claim["id"]: claim["chain_id"] for message in current["messages"] for claim in message["claims"]}
    assert military_chains == {original_chains["I02-claim-1"]}
    assert worked_chains == {original_chains["I02-claim-2"]}
    assert served_chains == {original_chains["I03-claim-2"]}
    assert worked_chains.isdisjoint(served_chains), "Work and military service remain different assertions"

    article = create_article(pilot.journalist, published)
    assert article["generator_status"]["mode"] == "test_template"
    assert "ШІ тут не пише текст" in article["generator_status"]["message"]
    assert article["document"]["title"].startswith("Розбір тверджень:")
    assert {block["heading"] for block in article["document"]["blocks"]} >= {"Що залишається невідомим", "Джерела опублікованого розбору"}
    text = json.dumps(article["document"], ensure_ascii=False)
    assert "це не означає спростування" in text
    assert "переклад не підтверджує його зміст" in text
    assert "цитує чуже твердження для перевірки" in text
    assert "Человек работал на ЗСУ." not in text, "Private exact source fragments are not article inputs"
    assert_no_raw(article)
    assert article["review_status"] == "draft"
    feed_after = ok(pilot.editor.request("GET", "/api/editor/casework/feed"))
    assert {message["id"]: message["raw_text"] for message in feed_after["items"]} == originals


def test_new_editorial_wording_does_not_inherit_a_fixture_chain_by_translation_guess(pilot):
    current, job, _ = classroom_job(pilot)
    original = deepcopy(job["result"])
    worked = next(claim for claim in original["claims"] if claim["text"] == "Людина працювала на ЗСУ.")
    edit = {key: worked[key] for key in ("id", "text", "suggested_verdict", "explanation", "limitations", "next_step")}
    edit["text"] = "Людина мала службові зв’язки із ЗСУ."
    selected = [candidate["message_id"] for candidate in original["candidates"] if candidate["batch_eligible"]]
    current = ok(apply_plan(pilot, current, job, selected=selected, reviewed=[worked["id"]], edits=[edit]))
    current = publish_case(pilot.editor, approve_case(pilot.editor, current))
    published = public_case(pilot.journalist, current["id"])
    assert len(published["claims"]) == 1
    claim = published["claims"][0]
    assert claim["text"] == edit["text"]
    assert all(source["chain_id"] is None for source in claim["attributions"])
    assert published["chain_count"] == 0
    assert ok(pilot.editor.request("GET", f"/api/editor/analysis-jobs/{job['id']}"))["job"]["result"] == original
