"""An explicitly labelled classroom adapter, never a substitute for a model."""
from __future__ import annotations

from types import SimpleNamespace

from ..casework.matching import candidates
from .provider import resolve_quote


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
                       "limitations": "Вывод ограничен вымышленной учебной выборкой. Первичный видеофайл отсутствует; личность и сторона атаки не установлены.",
                       "next_step": next_step,
                       "evidence": [evidence(*entry) for entry in supporting if entry[0] in included]})

    if seed["id"] in {"I01", "I02", "I03", "I04", "I05", "I09", "I10"}:
        observed = [("I01", "Автор описывает запись: человек у входа и вспышка.",
                     "В учебной публикации описаны человек у входа и вспышка.",
                     "Это текстовое описание, а не проверенная запись; оно задаёт область проверки.")]
        add("На описанной записи есть человек и вспышка.",
            [("I01", "Автор описывает запись: человек у входа и вспышка.", "assertion")],
            "insufficient", "Доступно описание записи. По нему нельзя подтвердить наблюдаемое действие, место или время съёмки.",
            "Получить исходный файл и проверить происхождение, последовательность, место и время.", observed)
        add("Человек был гражданским.",
            [("I01", "Автор называет человека гражданским; первичная запись и основания статуса не приложены.", "assertion")],
            "insufficient", "Источник называет человека гражданским, но основание для проверки личности и статуса не предоставлено.",
            "Найти независимые сведения о личности и статусе, относящиеся к моменту эпизода.", observed)
        add("Объект удара был военным.",
            [("I02", "Это был военный объект.", "assertion"), ("I03", "военный объект", "reprint"), ("I04", "военный объект", "translation")],
            "unsupported", "В проверенной учебной выборке военное назначение объекта не подтверждено. Перепечатка и перевод не создают независимых оснований.",
            "Проверить назначение и фактическое использование объекта именно на дату эпизода.",
            [("I05", "на предыдущую неделю была заявлена мастерская бытового ремонта.",
              "Учебная выписка описывает мастерскую по этому адресу на предыдущую неделю.",
              "Предшествующая запись даёт контекст; она не устанавливает использование здания в момент эпизода.")])
        add("Человек работал на ЗСУ.",
            [("I02", "Человек работал на ЗСУ.", "assertion"), ("I04", "работал на ЗСУ", "citation")],
            "unsupported", "Представлено заявление источника и его цитирование. Проверяемого основания работы на ЗСУ в выборке нет; это не доказывает ложность тезиса.",
            "Уточнить смысл слова «работал» и запросить конкретное основание заявления.", observed)
        add("Человек служил в ЗСУ.",
            [("I03", "человек служил в ЗСУ", "assertion")],
            "unsupported", "В пересказе появилось утверждение о службе. Оно отличается от исходного заявления о работе и требует отдельного основания.",
            "Проверить, на каком основании пересказ заменил работу утверждением о службе.",
            [("I02", "Человек работал на ЗСУ.", "Исходная формулировка источника относится к работе, а не к военной службе.",
              "Разница формулировок не подтверждает и не опровергает принадлежность человека.")])
        if "I09" in included:
            add("Источник позднее ограничил своё заявление о принадлежности человека.",
                [("I09", "сведениями о службе человека источник не располагает.", "correction")],
                "insufficient", "Позднее уточнение меняет заявленную область сведений источника. Статус человека этим не установлен.",
                "Перепроверить первоначальные тезисы с учётом уточнения.",
                [("I09", "сведениями о службе человека источник не располагает.", "Источник сообщает об отсутствии у него сведений о службе.", "Уточнение относится к знаниям источника, а не устанавливает статус человека.")])
    if not claims:
        fragment = _sentence(seed)
        claims = [{"text": "Источник сообщает: " + fragment, "sources": [source(seed["id"], fragment)],
                   "suggested_verdict": "insufficient", "explanation": "Для проверки содержания этого сообщения нужны независимые основания.",
                   "limitations": "Учебный составитель использует текст публикации. Он не подтверждает факты или подлинность медиа.",
                   "next_step": "Проверить сообщение и найти относящиеся к нему материалы.",
                   "evidence": [evidence(seed["id"], fragment, "Описание исходной публикации.", "Факт наличия заявления не подтверждает его содержание.")]}]
    return {"title": "Что известно о записи у остановки" if seed["id"] in {"I01", "I02", "I03", "I04", "I05", "I09", "I10"} else "Проверка выбранного сообщения",
            "summary": "Подготовлены отдельные вопросы о наблюдаемом действии, назначении объекта и статусе человека. В учебной выборке остаются неподтверждённые заявления и существенные неизвестные.",
            "unknowns": "Первичная запись, время и место съёмки, личность человека и сторона атаки не установлены.",
            "limitations": "Это вымышленный учебный разбор, подготовленный без языковой модели. Доступны только тексты и описания; видеофайла нет.",
            "candidates": candidate_rows, "claims": claims,
            "metadata": {"mode": "demo", "model": None, "embedding_model": None, "prompt_version": "ruanal-classroom-v1",
                         "corpus_count": len(corpus), "searched_count": len(corpus), "selected_count": len(proposed) + 1,
                         "truncated_message_ids": [], "retrieval_method": "declared-links-classroom-only"}}
