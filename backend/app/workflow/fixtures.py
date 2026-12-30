"""Synthetic input for the editorial pilot, never production evidence.

Every place, publisher and event is fictional.  The adapter returns source
observations and explicit citations, not approved event links or verification
decisions.  Expected associations belong in tests, not in this input module.

The two same-location anchors come from separately reported event times.  They
are working event shells for review; a message deliberately has no event ID.
Raw evidence contains editor-only markers so delivery tests detect accidental
serialization of originals.  Suggested claim text is a separate, reviewable
field, not a slice of ``raw_text``.
"""

from __future__ import annotations

from copy import deepcopy
from typing import Any, Literal


PAVILION = "Тестоград-А, Пилотная площадь, павильон Ф-1"
READING_ROOM = "Тестоград-А, Архивная улица, читальный зал Ф-2"
MORNING = "2026-12-07T08:00:00Z"
AFTERNOON = "2026-12-07T14:00:00Z"
NOON = "2026-12-07T12:00:00Z"

SOURCES = {
    "S_RU_PAVILION": ("ru", "Учебный канал павильона Ф-1"),
    "S_RU_DIGEST": ("ru", "Учебный городской дайджест"),
    "S_UA_TRANSLATOR": ("ua", "Навчальний перекладач"),
    "S_UA_OBSERVER": ("ua", "Навчальний спостерігач"),
    "S_RU_READING_ROOM": ("ru", "Учебный канал читального зала Ф-2"),
}


def _claim(
    message_id: str,
    value: int | str,
    text: str,
    chain_id: str,
    chain_basis: str,
    *,
    predicate: str = "closed_entrances_count",
) -> dict[str, Any]:
    entrance_count = predicate == "closed_entrances_count"
    return {
        "id": f"{message_id}-claim-1",
        "question": "Сколько входов было закрыто?" if entrance_count else "Что сообщил источник?",
        "predicate": predicate,
        "value": value,
        "total": 3 if entrance_count else None,
        "text": text,
        "chain_id": chain_id,
        "chain_basis": chain_basis,
    }


def _message(
    message_id: str,
    source_id: str,
    published_at: str,
    event_at: str,
    location: str,
    event_type: str,
    body: str,
    claim: dict[str, Any],
    *,
    provenance: list[dict[str, str]] | None = None,
    late: bool = False,
) -> dict[str, Any]:
    stream, source_name = SOURCES[source_id]
    sentinel = f"EDITOR_ONLY_{message_id}_SENTINEL"
    return {
        "id": message_id,
        "source_id": source_id,
        "stream": stream,
        "language": "uk" if stream == "ua" else "ru",
        "source_name": source_name,
        "published_at": published_at,
        "event_at": event_at,
        "location": location,
        "event_type": event_type,
        "raw_text": f"[СИНТЕТИЧЕСКИЙ ИСХОДНИК — НЕ РЕАЛЬНОЕ СОБЫТИЕ]\n{body}\n[{sentinel}]",
        "raw_url": f"https://synthetic.invalid/editor-evidence/{sentinel}",
        "claims": [claim],
        "provenance": provenance or [],
        "late": late,
        "synthetic": True,
    }


def _reference(kind: str, message_id: str) -> dict[str, str]:
    return {"kind": kind, "message_id": message_id, "claim_id": f"{message_id}-claim-1"}


_MORNING_BODY = (
    "В 08:00 UTC 7 декабря в павильоне Ф-1 на Пилотной площади Тестограда-А "
    "из-за протечки были закрыты ровно два из трёх входов."
)

_INITIAL = [
    _message(
        "P01", "S_RU_PAVILION", "2026-12-07T08:05:00Z", MORNING, PAVILION, "water_leak",
        _MORNING_BODY,
        _claim("P01", 2, "На 08:00 UTC источник сообщает о 2 закрытых входах из 3.",
               "G_E1_PAVILION", "Исходное сообщение учебного канала павильона."),
    ),
    _message(
        "P02", "S_RU_DIGEST", "2026-12-07T08:06:00Z", MORNING, PAVILION, "water_leak",
        _MORNING_BODY,
        _claim("P02", 2, "Перепечатка: на 08:00 UTC закрыты 2 входа из 3.",
               "G_E1_PAVILION", "Явная перепечатка P01; самостоятельных сведений нет."),
        provenance=[_reference("reprint", "P01")],
    ),
    _message(
        "P03", "S_UA_TRANSLATOR", "2026-12-07T08:07:00Z", MORNING, PAVILION, "water_leak",
        "О 08:00 UTC 7 грудня в павільйоні Ф-1 на Пілотній площі Тестограда-А "
        "через протікання були зачинені рівно два з трьох входів.",
        _claim("P03", 2, "Переклад повідомлення навчального каналу павільйону: о 08:00 UTC зачинені 2 входи з 3.",
               "G_E1_PAVILION", "Явный перевод P01; не отдельное подтверждение."),
        provenance=[_reference("translation", "P01")],
    ),
    _message(
        "P04", "S_UA_OBSERVER", "2026-12-07T08:10:00Z", MORNING, PAVILION, "water_leak",
        "За нашим власним спостереженням, о 08:00 UTC 7 грудня в павільйоні Ф-1 "
        "на Пілотній площі Тестограда-А через протікання були зачинені всі три входи.",
        _claim("P04", 3, "Спостерігач повідомляє: о 08:00 UTC зачинені всі 3 входи.",
               "G_E1_OBSERVER", "Источник заявляет собственное наблюдение; самостоятельность проверяет редактор."),
    ),
    _message(
        "P05", "S_RU_READING_ROOM", "2026-12-07T12:05:00Z", NOON, READING_ROOM, "reading_room_opening",
        "В 12:00 UTC 7 декабря учебный читальный зал Ф-2 на Архивной улице "
        "Тестограда-А открылся после уборки.",
        _claim("P05", "opened", "Источник сообщает об открытии читального зала в 12:00 UTC после уборки.",
               "G_E3_READING_ROOM", "Исходное сообщение учебного читального зала.",
               predicate="reading_room_state"),
    ),
    _message(
        "P06", "S_RU_PAVILION", "2026-12-07T14:05:00Z", AFTERNOON, PAVILION, "turnstile_check",
        "В 14:00 UTC 7 декабря в павильоне Ф-1 на Пилотной площади Тестограда-А "
        "началась отдельная плановая проверка турникетов. На этот момент были "
        "закрыты ровно два из трёх входов.",
        _claim("P06", 2, "При проверке турникетов на 14:00 UTC источник сообщает о 2 закрытых входах из 3.",
               "G_E2_PAVILION", "Исходное сообщение о плановой проверке в 14:00, отдельной от утренней протечки."),
    ),
    _message(
        "P07", "S_UA_TRANSLATOR", "2026-12-07T14:06:00Z", AFTERNOON, PAVILION, "turnstile_check",
        "О 14:00 UTC 7 грудня в павільйоні Ф-1 на Пілотній площі Тестограда-А "
        "розпочалася окрема планова перевірка турнікетів. На цей момент були "
        "зачинені рівно два з трьох входів.",
        _claim("P07", 2, "Переклад повідомлення навчального каналу павільйону: під час перевірки о 14:00 UTC зачинені 2 входи з 3.",
               "G_E2_PAVILION", "Явный перевод P06; не отдельное подтверждение."),
        provenance=[_reference("translation", "P06")],
    ),
    _message(
        "P08", "S_UA_OBSERVER", "2026-12-07T14:10:00Z", AFTERNOON, PAVILION, "turnstile_check",
        "За нашим власним спостереженням, о 14:00 UTC 7 грудня в павільйоні Ф-1 "
        "на Пілотній площі Тестограда-А під час планової перевірки турнікетів "
        "були зачинені рівно два з трьох входів.",
        _claim("P08", 2, "Спостерігач повідомляє: під час перевірки о 14:00 UTC зачинені 2 входи з 3.",
               "G_E2_OBSERVER", "Источник заявляет собственное наблюдение; самостоятельность проверяет редактор."),
    ),
]

_LATE = [
    _message(
        "P09", "S_RU_PAVILION", "2026-12-08T09:00:00Z", MORNING, PAVILION, "water_leak",
        "Исправление нашего сообщения от 7 декабря, 08:05 UTC: из-за протечки "
        "в павильоне Ф-1 на Пилотной площади Тестограда-А именно на 08:00 UTC "
        "7 декабря были закрыты все три входа. Указание двух входов было ошибкой. "
        "Речь идёт об исправлении сведений об утреннем событии, а не о новом закрытии.",
        _claim("P09", 3, "Исправление источника: на 08:00 UTC 7 декабря были закрыты 3 входа из 3; прежнее число 2 ошибочно.",
               "G_E1_PAVILION", "Исправление исходной числовой детали P01 тем же источником."),
        provenance=[_reference("correction", "P01")],
        late=True,
    ),
    _message(
        "P10", "S_UA_TRANSLATOR", "2026-12-08T09:05:00Z", MORNING, PAVILION, "water_leak",
        "Виправлення повідомлення навчального каналу павільйону від 7 грудня, "
        "08:05 UTC: через протікання в павільйоні Ф-1 на Пілотній площі "
        "Тестограда-А саме о 08:00 UTC 7 грудня були зачинені всі три входи. "
        "Зазначення двох входів було помилкою. Це виправлення відомостей про ранкову подію.",
        _claim("P10", 3, "Переклад виправлення навчального каналу павільйону: о 08:00 UTC 7 грудня були зачинені 3 входи з 3.",
               "G_E1_PAVILION", "Явный перевод исправления P09; та же цепочка происхождения."),
        provenance=[_reference("translation", "P09")],
        late=True,
    ),
]

_ANCHORS = [
    {
        "id": "E1",
        "title": "Учебное событие: утренняя протечка в павильоне Ф-1",
        "location": PAVILION,
        "event_at": MORNING,
        "event_type": "water_leak",
        "summary": "Синтетический пример. Источники сообщают разные числа закрытых входов на 08:00 UTC; требуется редакционная проверка.",
    },
    {
        "id": "E2",
        "title": "Учебное событие: проверка турникетов в павильоне Ф-1",
        "location": PAVILION,
        "event_at": AFTERNOON,
        "event_type": "turnstile_check",
        "summary": "Синтетический пример. Сообщения относятся к отдельной плановой проверке турникетов в 14:00 UTC.",
    },
    {
        "id": "E3",
        "title": "Учебное событие: открытие читального зала Ф-2",
        "location": READING_ROOM,
        "event_at": NOON,
        "event_type": "reading_room_opening",
        "summary": "Синтетический пример. Есть сообщение об открытии читального зала; сопоставимых сведений второго потока в выборке пока нет.",
    },
]


def fixture_batch(stage: Literal["initial", "late"] | str) -> dict[str, Any]:
    """Return a fresh adapter batch; imports must not mutate future source reads.

    Explicit source citations group provenance.  They do not approve candidate
    links, establish independent verification, or certify the underlying facts.
    """
    if stage not in {"initial", "late"}:
        raise ValueError(f"Unknown synthetic fixture stage: {stage}")
    return deepcopy({
        "synthetic": True,
        "stage": stage,
        "events": _ANCHORS if stage == "initial" else [],
        "messages": _INITIAL if stage == "initial" else _LATE,
    })
