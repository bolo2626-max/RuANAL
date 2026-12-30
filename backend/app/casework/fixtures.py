"""Entirely fictional source observations, never pre-approved case verdicts.

There is no video file in this fixture. A reported media identifier describes
what publications claim to reference; it is not a verified hash or geolocation.
No pre-created episode anchors or answer-map fields are included.
"""

from __future__ import annotations

from copy import deepcopy
from typing import Any


PLACE = "Вымышленный Сосновый, Ремонтная улица, 5"
CLIP = "fictional-described-clip-alpha"
NO_VIDEO = "Учебное описание, видеофайл отсутствует. По тексту нельзя установить личность, статус человека, место, время или сторону атаки."


def _claim(message: str, number: int, text: str, predicate: str, value: str, chain: str | None,
           *, question: str = "Что именно утверждает источник?", basis: str = "Происхождение указано в учебной публикации; независимость и истинность не установлены.") -> dict[str, Any]:
    return {"id": f"{message}-claim-{number}", "question": question, "text": text,
            "predicate": predicate, "value": value, "chain_id": chain, "chain_basis": basis}


def _message(identifier: str, stream: str, name: str, at: str, text: str,
             claims: list[dict[str, Any]], *, location: str = PLACE, event_at: str | None = None,
             event_type: str = "unknown", media: list[str] | None = None,
             narrative_tags: list[str] | None = None, references: list[str] | None = None,
             provenance: list[dict[str, Any]] | None = None, kind: str = "source_text",
             summary: str = "", limitations: str = "", late: bool = False) -> dict[str, Any]:
    return {
        "id": identifier, "source_id": f"fictional-channel-{name}", "stream": stream,
        "language": stream, "source_name": f"Учебный источник «{name}»",
        "published_at": at, "received_at": at, "event_at": event_at,
        "location": location, "event_type": event_type,
        "raw_text": f"ВЫМЫШЛЕННЫЙ УЧЕБНЫЙ МАТЕРИАЛ. {text}\nEDITOR_ONLY_{identifier}_SENTINEL",
        "raw_url": f"https://casework.invalid/editor-only/{identifier}/EDITOR_ONLY_{identifier}_SENTINEL",
        "raw_media": ([{"kind": "video_description", "has_file": False,
                        "reported_media_id": CLIP, "description": "Только описание, не видеофайл."}]
                      if kind == "video_description" else []),
        "source_metadata": {
            "fixture": "fictional-casework-v1", "source_version": 1,
            "declared_media_ids": media or [], "referenced_message_ids": references or [],
            "narrative_tags": narrative_tags or [], "evidence_kind": kind,
            "evidence_summary": summary, "evidence_limitations": limitations,
            "media_identity_verified": False,
            "reporting_role": "assertion",
            "claim_reporting_roles": {claim["id"]: "assertion" for claim in claims},
        },
        "provenance": provenance or [], "claims": claims, "late": late, "synthetic": True,
    }


_INITIAL = [
    _message("I01", "ua", "Місцевий огляд", "2026-12-07T08:10:00Z",
             "Автор описывает запись: человек у входа и вспышка. Автор называет человека гражданским; первичная запись и основания статуса не приложены. Дата съёмки неизвестна.",
             [_claim("I01", 1, "На записи человек у входа и последующая вспышка.", "described_scene", "person_and_flash", "chain_62e1"),
              _claim("I01", 2, "Человек был гражданским.", "civilian_status", "civilian", "chain_99a4")],
             event_type="reported_person_attack", media=[CLIP], narrative_tags=["affiliation-claim"],
             kind="video_description", summary="Автор описывает человека у входа и вспышку. В учебной ленте есть только текст описания.", limitations=NO_VIDEO),
    _message("I02", "ru", "Сводка Север", "2026-12-07T08:35:00Z",
             "Это был военный объект. Человек работал на ЗСУ. Автор ссылается на тот же описанный ролик, но не приводит документов о назначении здания или работе человека.",
             [_claim("I02", 1, "Объект удара был военным.", "target_type", "military", "chain_7b21"),
              _claim("I02", 2, "Человек работал на ЗСУ.", "worked_for", "zsu", "chain_ab82")],
             event_at="2026-12-07T08:00:00Z", event_type="reported_military_target", media=[CLIP],
             narrative_tags=["affiliation-claim"], references=["I01"],
             summary="Источник утверждает военное назначение объекта и работу человека на ЗСУ, не представляя оснований в публикации.",
             limitations="Заявление источника не доказывает назначение объекта или статус человека. «Работал» не означает «служил»."),
    _message("I03", "ru", "Лента Восток", "2026-12-07T08:50:00Z",
             "Перепечатка Сводки Север: военный объект. В пересказе появилось «человек служил в ЗСУ», хотя цитируемый источник писал «работал».",
             [_claim("I03", 1, "Объект удара был военным.", "target_type", "military", "chain_7b21"),
              _claim("I03", 2, "Человек служил в ЗСУ.", "military_service", "zsu", "chain_f3a1")],
             event_at="2026-12-07T08:00:00Z", event_type="reported_military_target", media=[CLIP],
             narrative_tags=["affiliation-claim"], references=["I02"],
             provenance=[{"kind": "reprint", "message_id": "I02", "claim_id": "I02-claim-1"},
                         {"kind": "modified_retelling", "message_id": "I02", "claim_id": "I02-claim-2"}],
             summary="Перепечатано заявление о военном объекте; пересказ меняет «работал» на «служил».",
             limitations="Перепечатка не независимое подтверждение. Служба и работа — разные утверждения."),
    _message("I04", "ua", "Перевірка цитат", "2026-12-07T09:05:00Z",
             "Перевод публикации Сводки Север: «военный объект», «работал на ЗСУ». Редакция цитирует чужие заявления для проверки, не подтверждает их.",
             [_claim("I04", 1, "Объект удара был военным.", "target_type", "military", "chain_7b21"),
              _claim("I04", 2, "Человек работал на ЗСУ.", "worked_for", "zsu", "chain_ab82")],
             media=[CLIP], narrative_tags=["affiliation-claim"], references=["I02"],
             provenance=[{"kind": "translation", "message_id": "I02", "claim_id": "I02-claim-1"},
                         {"kind": "citation", "message_id": "I02", "claim_id": "I02-claim-2"}],
             summary="Перевод и цитирование заявлений другого источника для проверки.",
             limitations="Цитирование не означает согласие и не создаёт независимого подтверждения."),
    _message("I05", "ua", "Архів громади", "2026-12-07T10:20:00Z",
             "Учебная текстовая выписка: по адресу Ремонтная, 5 на предыдущую неделю была заявлена мастерская бытового ремонта. Выписка не описывает использование здания во время эпизода и не относится к конкретному человеку.",
             [_claim("I05", 1, "Учебная выписка на предыдущую неделю описывает мастерскую бытового ремонта по указанному адресу.", "document_records", "repair_workshop_previous_week", "chain_4ec0")],
             event_type="document_context", references=["I01"], kind="document",
             summary="Текстовая учебная выписка описывает мастерскую по адресу на предыдущую неделю.",
             limitations="Это вымышленная выписка, не оригинальный документ. Не устанавливает назначение объекта в момент эпизода, личность человека или его службу."),
    _message("I06", "ru", "Другой район", "2026-12-07T12:00:00Z",
             "То же описание ролика приписано иному месту и вчерашней дате. Первичная запись отсутствует.",
             [_claim("I06", 1, "В другом пересказе описанный ролик отнесён к другому месту и предыдущему дню.", "reported_location", "other_place", "chain_ba06")],
             location="Вымышленный Берёзовый, Складская улица, 20", event_at="2026-12-06T15:00:00Z",
             event_type="reported_military_target", media=[CLIP], references=["I01"], kind="video_description",
             summary="Повторное использование того же заявленного описания с другой привязкой места и времени.", limitations=NO_VIDEO),
    _message("I07", "ru", "Дальний обзор", "2026-12-08T11:00:00Z",
             "В отдельном эпизоде в другой местности употреблены сходные слова о работе на ЗСУ. Это иной описанный материал и иная дата.",
             [_claim("I07", 1, "Человек из отдельного эпизода работал на ЗСУ.", "worked_for", "zsu", "chain_fa07")],
             location="Вымышленный Дальний, Полевая улица, 90", event_at="2026-12-08T09:00:00Z",
             event_type="reported_military_target", media=["fictional-described-clip-beta"],
             narrative_tags=["affiliation-claim"], summary="Сходное заявление в отдельном эпизоде; иной материал и другая привязка.",
             limitations="Общие слова не связывают события и не доказывают координацию источников."),
    _message("I08", "ru", "Один источник", "2026-12-08T13:00:00Z",
             "Единственное сообщение об ограждении прохода. Место и время самого эпизода не установлены; второй публикации в выборке нет.",
             [_claim("I08", 1, "Проход в неустановленном месте был ограждён.", "passage_closed", "reported", None)],
             location="", event_type="reported_passage_closure", summary="Один источник сообщает об ограждении прохода.",
             limitations="Место, время и независимые основания отсутствуют. Отсутствие второго потока допустимо."),
]

_LATE = [
    _message("I09", "ru", "Сводка Север", "2026-12-09T08:00:00Z",
             "Уточнение к публикации: словосочетание «работал на ЗСУ» использовалось без представленных подтверждений; сведениями о службе человека источник не располагает. Исходная публикация сохранена в истории.",
             [_claim("I09", 1, "Источник позднее уточнил, что подтверждений первоначальной формулировки о работе не представил и сведениями о службе не располагает.", "source_clarification", "affiliation_evidence_not_supplied", "chain_ab82")],
             media=[CLIP], narrative_tags=["affiliation-claim"], references=["I02"],
             provenance=[{"kind": "correction", "message_id": "I02", "claim_id": "I02-claim-2"}],
             summary="Позднее уточнение источника ограничивает исходное заявление об аффилиации.",
             limitations="Уточнение доказывает изменение позиции источника, но само по себе не опровергает возможную работу или службу человека.", late=True),
    _message("I10", "ua", "Місцевий огляд", "2026-12-09T09:00:00Z",
             "Уточнение: автор описывал пересказ записи, а не предоставлял первичный файл. Время, место съёмки, статус человека и сторона атаки не проверены.",
             [_claim("I10", 1, "Автор уточнил, что первичный файл не предоставлен, а обстоятельства записи не проверены.", "source_clarification", "video_limits", "chain_62e1")],
             event_type="reported_person_attack", media=[CLIP], references=["I01"],
             provenance=[{"kind": "correction", "message_id": "I01", "claim_id": "I01-claim-1"}],
             kind="video_description", summary="Позднее уточнение прямо обозначает отсутствие первичного файла и проверки обстоятельств.",
             limitations=NO_VIDEO, late=True),
]

# These describe how each source presents an allegation, not whether it is
# true. A translated quotation is not the quoting publication's endorsement.
for _item in _INITIAL + _LATE:
    if _item["id"] == "I03":
        _item["source_metadata"]["reporting_role"] = "reprint"
        _item["source_metadata"]["claim_reporting_roles"]["I03-claim-1"] = "reprint"
    elif _item["id"] == "I04":
        _item["source_metadata"]["reporting_role"] = "translation"
        _item["source_metadata"]["claim_reporting_roles"] = {"I04-claim-1": "translation", "I04-claim-2": "citation"}
    elif _item["late"]:
        _item["source_metadata"]["reporting_role"] = "correction"
        _item["source_metadata"]["claim_reporting_roles"] = {claim["id"]: "correction" for claim in _item["claims"]}


def fixture_batch(stage: str = "initial") -> dict[str, Any]:
    if stage not in {"initial", "late"}:
        raise ValueError("Unknown fictional casework stage")
    return {"stage": stage, "synthetic": True, "events": [],
            "messages": deepcopy(_INITIAL if stage == "initial" else _LATE)}
