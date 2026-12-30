"""Bounded template adapter. No external model, search or raw-source access.

The protocol deliberately accepts one published projection, not a database,
request object or raw source. A production model can implement the same contract
after a separate integration and quality review; this adapter is labelled test.
"""
from __future__ import annotations
from copy import deepcopy
from typing import Any, Protocol


CASE_FIELDS = ("id", "revision", "title", "summary", "location", "event_at",
               "context_limitations", "unknowns", "origin_stream", "delivery_class", "synthetic",
               "publication_count", "chain_count", "approved_at", "published_at")
CLAIM_FIELDS = ("id", "text", "verdict", "explanation", "limitations", "next_step")
ATTRIBUTION_FIELDS = ("source_name", "stream", "published_at", "chain_id", "reporting_role", "material_relation")
EVIDENCE_FIELDS = ("id", "relation", "summary", "limitations", "source_name", "stream", "published_at", "locator", "explanation", "material_relation")
TIMELINE_FIELDS = ("id", "source_name", "stream", "published_at", "received_at", "event_at",
                   "relation_type", "chain_ids", "summary", "material_relation")


def permitted_context(case: dict[str, Any]) -> dict[str, Any]:
    """A second positive list at the generator boundary, including nested data."""
    result = {key: deepcopy(case[key]) for key in CASE_FIELDS if key in case}
    result["claims"] = []
    for claim in case.get("claims", []):
        value = {key: deepcopy(claim[key]) for key in CLAIM_FIELDS if key in claim}
        value["attributions"] = [
            {key: deepcopy(source[key]) for key in ATTRIBUTION_FIELDS if key in source}
            for source in claim.get("attributions", [])
        ]
        value["evidence_summaries"] = [
            {key: deepcopy(evidence[key]) for key in EVIDENCE_FIELDS if key in evidence}
            for evidence in claim.get("evidence_summaries", [])
        ]
        result["claims"].append(value)
    result["timeline"] = [
        {key: deepcopy(entry[key]) for key in TIMELINE_FIELDS if key in entry}
        for entry in case.get("timeline", [])
    ]
    return result


class ArticleGenerator(Protocol):
    name: str
    def generate(self, case: dict[str, Any]) -> dict[str, Any]: ...


VERDICTS = {
    "unverified": "редакція ще не перевірила твердження",
    "supported": "твердження підтверджено в межах, які вказала редакція",
    "refuted": "твердження спростовано матеріалами, які вказала редакція",
    "unsupported": "у перевірених матеріалах підтверджень не знайдено; це не означає спростування",
    "insufficient": "наявних даних недостатньо для висновку",
}
REPORTING_ROLES = {
    "assertion": "висловлює твердження", "reprint": "передруковує повідомлення",
    "translation": "перекладає чуже повідомлення; переклад не підтверджує його зміст",
    "citation": "цитує чуже твердження для перевірки",
    "correction": "публікує уточнення", "unknown": "роль публікації не встановлено",
}
EVIDENCE_RELATIONS = {"supports": "підтримує твердження", "contradicts": "суперечить твердженню",
                      "context": "дає контекст", "inconclusive": "не дає змоги перевірити твердження"}


def _text(value: Any) -> str:
    if isinstance(value, list):
        return " ".join(str(part) for part in value if part)
    return str(value or "").strip()


class TemplateArticleGenerator:
    name = "approved-projection-template-v2-uk"

    def generate(self, case: dict[str, Any]) -> dict[str, Any]:
        claims = case.get("claims", [])
        ids = [claim["id"] for claim in claims]
        blocks = []
        for index, claim in enumerate(claims, 1):
            sources = list(dict.fromkeys(
                f"{source['source_name']} ({REPORTING_ROLES.get(source.get('reporting_role'), 'роль публікації не встановлено')})"
                for source in claim.get("attributions", []) if source.get("source_name")
            ))
            attribution = f"В опублікованому розборі вказано: {'; '.join(sources)}. " if sources else ""
            # This is explicitly an editorial paraphrase, never a manufactured quote.
            sentences = [f"{attribution}Редакція перевіряла таке твердження: {claim['text']}",
                         f"Результат перевірки: {VERDICTS.get(claim.get('verdict'), VERDICTS['unverified'])}."]
            if claim.get("explanation"):
                sentences.append(_text(claim["explanation"]))
            for evidence in claim.get("evidence_summaries", []):
                if evidence.get("summary"):
                    relation = EVIDENCE_RELATIONS.get(evidence.get("relation"), "зв’язок із твердженням не оцінено")
                    sentences.append(f"Матеріал для перевірки ({relation}): {_text(evidence['summary'])}")
                if evidence.get("explanation"):
                    sentences.append(f"Що дає цей матеріал для перевірки: {_text(evidence['explanation'])}")
                if evidence.get("limitations"):
                    sentences.append(f"Обмеження цього матеріалу: {_text(evidence['limitations'])}")
            if claim.get("limitations"):
                sentences.append(f"Межі висновку: {_text(claim['limitations'])}")
            if claim.get("next_step"):
                sentences.append(f"Ще потрібно перевірити: {_text(claim['next_step'])}")
            blocks.append({"id": f"claim_{index}", "heading": f"Твердження для перевірки {index}",
                           "text": "\n\n".join(sentences), "basis_claim_ids": [claim["id"]]})
        unknown = " ".join(_text(case.get(key)) for key in ("context_limitations", "unknowns")).strip()
        if unknown:
            blocks.append({"id": "limitations", "heading": "Що залишається невідомим",
                           "text": unknown, "basis_claim_ids": ids})
        timeline = case.get("timeline", [])
        if timeline:
            entries = [f"{entry.get('published_at') or 'Час публікації не встановлено'} — "
                       f"{entry.get('source_name') or 'Назву джерела не вказано'}. "
                       f"{_text(entry.get('summary'))}" for entry in timeline]
            blocks.append({"id": "timeline", "heading": "Як поширювалися повідомлення",
                           "text": "Послідовність публікацій у перевіреній вибірці. Найраніша знайдена публікація не обов’язково є першоджерелом.\n\n" + "\n\n".join(entries),
                           "basis_claim_ids": ids})
        sources = list(dict.fromkeys(
            f"{source.get('source_name', 'Назву джерела не вказано')} — {source.get('published_at') or 'час публікації не вказано'}"
            for claim in claims for source in claim.get("attributions", [])
        ))
        if sources:
            blocks.append({"id": "sources", "heading": "Джерела опублікованого розбору",
                           "text": "\n".join(sources), "basis_claim_ids": ids})
        return {"title": f"Розбір тверджень: {case['title']}", "title_basis": ids,
                "lead": _text(case.get("summary")) or f"Редакційний розбір стосується епізоду: {case['title']}. Нижче — результати перевірки окремих тверджень та межі цих висновків.",
                "lead_basis": ids, "blocks": blocks}
