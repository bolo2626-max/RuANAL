"""An explicitly labelled classroom adapter, never a substitute for a model."""
from __future__ import annotations

from types import SimpleNamespace

from ..casework.matching import candidates
from .provider import resolve_quote


# These are authored classroom translations, not model-provided provenance.
# Every binding requires this exact original quote and the unchanged original
# Claim row. The store enables them only for the known synthetic fixture and a
# demo job. They do not establish truth or independence between sources.
_SOURCE_CLAIM_BINDINGS = {
    ("I01", "Автор описывает запись: человек у входа и вспышка.", "На описаному записі є людина і спалах."):
        ("I01-claim-1", "На записи человек у входа и последующая вспышка."),
    ("I01", "Автор называет человека гражданским; первичная запись и основания статуса не приложены.", "Людина була цивільною."):
        ("I01-claim-2", "Человек был гражданским."),
    ("I02", "Это был военный объект.", "Об’єкт удару був військовим."):
        ("I02-claim-1", "Объект удара был военным."),
    ("I03", "военный объект", "Об’єкт удару був військовим."):
        ("I03-claim-1", "Объект удара был военным."),
    ("I04", "военный объект", "Об’єкт удару був військовим."):
        ("I04-claim-1", "Объект удара был военным."),
    ("I02", "Человек работал на ЗСУ.", "Людина працювала на ЗСУ."):
        ("I02-claim-2", "Человек работал на ЗСУ."),
    ("I04", "работал на ЗСУ", "Людина працювала на ЗСУ."):
        ("I04-claim-2", "Человек работал на ЗСУ."),
    ("I03", "человек служил в ЗСУ", "Людина служила в ЗСУ."):
        ("I03-claim-2", "Человек служил в ЗСУ."),
    ("I09", "сведениями о службе человека источник не располагает.", "Джерело згодом звузило свою заяву про належність людини."):
        ("I09-claim-1", "Источник позднее уточнил, что подтверждений первоначальной формулировки о работе не представил и сведениями о службе не располагает."),
}

_SINGLE_MESSAGE_CLAIMS = {
    "I06": ("В іншому переказі описаний ролик віднесено до іншого місця й попереднього дня.",
            "В другом пересказе описанный ролик отнесён к другому месту и предыдущему дню."),
    "I07": ("Людина з окремого епізоду працювала на ЗСУ.", "Человек из отдельного эпизода работал на ЗСУ."),
    "I08": ("Прохід у невстановленому місці було огороджено.", "Проход в неустановленном месте был ограждён."),
}


def known_source_claim(message_id, quote_text, proposition):
    """Return a fixed original identity/text pair, never a new chain ID."""
    return _SOURCE_CLAIM_BINDINGS.get((message_id, quote_text, proposition))


def _sentence(document):
    raw = document["raw_text"]
    clean = raw.replace("ВЫМЫШЛЕННЫЙ УЧЕБНЫЙ МАТЕРИАЛ. ", "", 1).split("\nEDITOR_ONLY_", 1)[0].strip()
    return clean.split(". ", 1)[0].rstrip(".") + ("." if "." in clean else "")


def demo_plan(seed, corpus):
    originals = {document["id"]: document for document in corpus}
    originals[seed["id"]] = seed
    objects = [SimpleNamespace(**document) for document in originals.values()]
    proposed = candidates(SimpleNamespace(**seed), objects, [])
    included = {seed["id"]} | {identity for identity, proposal in proposed.items() if proposal.kind == "about_event"}

    def quote(identity, text):
        return resolve_quote({"message_id": identity, "text": text}, originals)

    def source(identity, text, role="assertion"):
        return {**quote(identity, text), "reporting_role": role}

    def evidence(identity, text, summary, explanation):
        return {**quote(identity, text), "summary": summary, "relation": "context", "explanation": explanation}

    candidate_rows = [{"message_id": identity, "kind": proposal.kind,
                       "relevance": "high" if proposal.kind == "about_event" else "medium",
                       "reason": " ".join(proposal.signals), "signals": list(proposal.signals),
                       "quotes": [quote(identity, _sentence(originals[identity]))]}
                      for identity, proposal in proposed.items()]
    claims = []

    def add(text, entries, verdict, explanation, next_step, supporting):
        selected = [(identity, fragment, role) for identity, fragment, role in entries if identity in included]
        if not selected:
            return
        claims.append({"text": text, "sources": [source(*entry) for entry in selected],
                       "suggested_verdict": verdict, "explanation": explanation,
                       "limitations": "Висновок обмежено вигаданою навчальною вибіркою. Вихідного відеофайла немає. Особу людини й сторону атаки не встановлено.",
                       "next_step": next_step,
                       "evidence": [evidence(*entry) for entry in supporting if entry[0] in included]})

    if seed["id"] in {"I01", "I02", "I03", "I04", "I05", "I09", "I10"}:
        observed = [("I01", "Автор описывает запись: человек у входа и вспышка.",
                     "У навчальній публікації описано людину біля входу та спалах.",
                     "Доступний лише текстовий опис. Він визначає, що потрібно перевірити; сам запис не переглянуто.")]
        add("На описаному записі є людина і спалах.",
            [("I01", "Автор описывает запись: человек у входа и вспышка.", "assertion")],
            "insufficient", "Є лише опис запису. За ним не можна підтвердити дію в кадрі, місце або час зйомки.",
            "Отримати вихідний файл і перевірити його походження, послідовність подій, місце та час.", observed)
        add("Людина була цивільною.",
            [("I01", "Автор называет человека гражданским; первичная запись и основания статуса не приложены.", "assertion")],
            "insufficient", "Джерело називає людину цивільною, але не надає відомостей, за якими можна перевірити її особу та статус.",
            "Знайти незалежні відомості про особу та її статус на момент епізоду.", observed)
        add("Об’єкт удару був військовим.",
            [("I02", "Это был военный объект.", "assertion"), ("I03", "военный объект", "reprint"), ("I04", "военный объект", "translation")],
            "unsupported", "У перевіреній навчальній вибірці військове призначення об’єкта не підтверджено. Передрук і переклад не є незалежними підставами.",
            "Перевірити призначення й фактичне використання об’єкта саме на дату епізоду.",
            [("I05", "на предыдущую неделю была заявлена мастерская бытового ремонта.",
              "Навчальний витяг описує майстерню за цією адресою станом на попередній тиждень.",
              "Попередній запис дає контекст. Він не встановлює, як використовували будівлю в момент епізоду.")])
        add("Людина працювала на ЗСУ.",
            [("I02", "Человек работал на ЗСУ.", "assertion"), ("I04", "работал на ЗСУ", "citation")],
            "unsupported", "Є заява джерела та її цитування. У вибірці немає перевірюваних підтверджень роботи на ЗСУ. Це не доводить хибність твердження.",
            "Уточнити, що джерело має на увазі під роботою на ЗСУ, і запросити підставу заяви.", observed)
        add("Людина служила в ЗСУ.",
            [("I03", "человек служил в ЗСУ", "assertion")],
            "unsupported", "У переказі з’явилося твердження про службу. Воно відрізняється від початкової заяви про роботу й потребує окремої підстави.",
            "Перевірити, на якій підставі в переказі роботу замінили твердженням про службу.",
            [("I02", "Человек работал на ЗСУ.", "Початкове формулювання джерела стосується роботи, а не військової служби.",
              "Відмінність формулювань не підтверджує й не спростовує належність людини до війська.")])
        if "I09" in included:
            add("Джерело згодом звузило свою заяву про належність людини.",
                [("I09", "сведениями о службе человека источник не располагает.", "correction")],
                "insufficient", "Пізніше уточнення звужує те, що джерело заявляло про свої відомості. Статус людини цим не встановлено.",
                "Повторно перевірити початкові твердження з урахуванням уточнення.",
                [("I09", "сведениями о службе человека источник не располагает.", "Джерело повідомляє, що не має відомостей про службу людини.", "Уточнення стосується відомостей джерела й не встановлює статус людини.")])
    if not claims:
        fragment = _sentence(seed)
        translation = _SINGLE_MESSAGE_CLAIMS.get(seed["id"])
        known_fixture = ((seed.get("source_metadata") or {}).get("fixture") == "fictional-casework-v1"
                         and translation and any(item.get("text") == translation[1] for item in seed.get("claims", [])))
        claim_text = translation[0] if known_fixture else "Джерело повідомляє: «" + fragment + "»"
        claims = [{"text": claim_text,
                   "sources": [source(seed["id"], fragment)],
                   "suggested_verdict": "insufficient", "explanation": "Щоб перевірити зміст цього повідомлення, потрібні незалежні підстави.",
                   "limitations": "Навчальний помічник використовує текст публікації. Він не підтверджує факти чи справжність медіа.",
                   "next_step": "Перевірити повідомлення й знайти матеріали, що його стосуються.",
                   "evidence": [evidence(seed["id"], fragment, "Опис вихідної публікації.", "Наявність заяви не підтверджує її зміст.")]}]
    return {"title": "Що відомо про запис біля зупинки" if seed["id"] in {"I01", "I02", "I03", "I04", "I05", "I09", "I10"} else "Перевірка вибраного повідомлення",
            "summary": "Підготовлено окремі питання про дію в кадрі, призначення об’єкта та статус людини. У навчальній вибірці залишаються непідтверджені заяви й важливі невідомі обставини.",
            "unknowns": "Вихідний запис, час і місце зйомки, особу людини та сторону атаки не встановлено.",
            "limitations": "Це вигаданий навчальний розбір, підготовлений без мовної моделі. Доступні лише тексти й описи. Відеофайла немає.",
            "candidates": candidate_rows, "claims": claims,
            "metadata": {"mode": "demo", "model": None, "embedding_model": None, "prompt_version": "ruanal-classroom-v2-uk",
                         "corpus_count": len(corpus), "searched_count": len(corpus), "selected_count": len(proposed) + 1,
                         "truncated_message_ids": [], "retrieval_method": "declared-links-classroom-only"}}
