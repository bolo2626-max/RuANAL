"""Deterministic retrieval signals, never findings of fact or source independence."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import re

from ..workflow.models import Message


@dataclass(frozen=True)
class Proposal:
    kind: str
    signals: tuple[str, ...]


def _strings(message: Message, key: str) -> set[str]:
    values = (message.source_metadata or {}).get(key, [])
    return {item for item in values if isinstance(item, str) and item} if isinstance(values, list) else set()


def references(message: Message) -> set[str]:
    return _strings(message, "referenced_message_ids") | {
        item["message_id"] for item in message.provenance or []
        if isinstance(item, dict) and isinstance(item.get("message_id"), str)
    }


def _normalized(value: str) -> str:
    return " ".join(re.findall(r"\w+", value.casefold()))


def propose(anchor: Message, candidate: Message) -> Proposal | None:
    if anchor.synthetic != candidate.synthetic or anchor.id == candidate.id:
        return None
    shared_media = _strings(anchor, "declared_media_ids") & _strings(candidate, "declared_media_ids")
    direct_reference = anchor.id in references(candidate) or candidate.id in references(anchor)
    location_a, location_b = _normalized(anchor.location), _normalized(candidate.location)
    same_location = bool(location_a and location_b and location_a == location_b)
    location_conflict = bool(location_a and location_b and location_a != location_b)
    hours = None
    if anchor.event_at and candidate.event_at:
        hours = abs((datetime.fromisoformat(anchor.event_at.replace("Z", "+00:00")) -
                     datetime.fromisoformat(candidate.event_at.replace("Z", "+00:00"))).total_seconds()) / 3600
    time_conflict = hours is not None and hours > 3
    signals = []
    if shared_media:
        signals.append("Джерела вказують той самий ідентифікатор матеріалу. Чи збігаються файли — ще не перевірено.")
    if direct_reference:
        signals.append("Є пряме посилання, цитування або виправлення публікації. Її зміст ще потребує перевірки.")
    if shared_media and (location_conflict or time_conflict):
        signals.append("У джерелах різні місце або час. Можливо, матеріал використали для іншого епізоду.")
        return Proposal("reused_media", tuple(signals))
    if (shared_media or direct_reference) and not (location_conflict or time_conflict):
        if same_location:
            signals.append("У джерелах збігається заявлене місце. Геолокацію ще не перевірено.")
        if not anchor.event_at or not candidate.event_at:
            signals.append("Час принаймні одного запису невідомий. Час публікації не встановлює час події.")
        if anchor.event_type != candidate.event_type:
            signals.append("Джерела по-різному описують подію. Цей матеріал усе одно може стосуватися епізоду.")
        return Proposal("about_event", tuple(signals))
    if same_location and hours is not None and hours <= 3:
        return Proposal("about_event", ("Збігаються заявлене місце й близький час події. Редактор має перевірити зв’язок.",))
    if _strings(anchor, "narrative_tags") & _strings(candidate, "narrative_tags"):
        return Proposal("narrative", ("Твердження мають спільну тему. Це не доводить, що йдеться про один епізод, узгоджені дії або навмисну брехню.",))
    return None


def candidates(seed: Message, messages: list[Message], confirmed_anchors: list[Message]) -> dict[str, Proposal]:
    """One bounded expansion through direct about-event signals, not narratives."""
    anchors = {item.id: item for item in [seed, *confirmed_anchors]}
    for message in messages:
        proposal = propose(seed, message)
        if proposal and proposal.kind == "about_event":
            anchors[message.id] = message
    rank = {"about_event": 0, "reused_media": 1, "narrative": 2}
    results = {}
    for message in messages:
        if message.id == seed.id:
            continue
        choices = [item for anchor in anchors.values() if (item := propose(anchor, message))]
        if choices:
            # A direct media/place conflict with the seed must not be overruled
            # by a third publication which omits that place or date.
            direct = propose(seed, message)
            selected = direct if direct and direct.kind == "reused_media" else min(choices, key=lambda p: rank[p.kind])
            results[message.id] = selected
    return results
