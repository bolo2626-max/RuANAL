"""Deterministic candidate retrieval, never a truth or independence score."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import re
import unicodedata


@dataclass(frozen=True)
class MatchProposal:
    score: float
    signals: tuple[str, ...]


def _tokens(value: str) -> set[str]:
    return set(re.findall(r"\w+", unicodedata.normalize("NFKC", value).casefold()))


def _instant(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return parsed if parsed.tzinfo is not None else None
    except ValueError:
        return None


def propose(event: object, message: object, *, window_seconds: int = 3 * 3600) -> MatchProposal | None:
    """Require contextual anchors, not merely matching words or place names.

    Delayed publication uses the reported event time, never publication time.
    Missing/ambiguous times deliberately remain unmatched in this pilot. A live
    adapter must surface them for manual review instead of inventing a time.
    """
    event_place = _tokens(getattr(event, "location", ""))
    message_place = _tokens(getattr(message, "location", ""))
    if not event_place or not message_place:
        return None
    place_overlap = len(event_place & message_place) / len(event_place | message_place)
    if place_overlap < 0.8:
        return None
    event_time = _instant(getattr(event, "event_at", None))
    message_time = _instant(getattr(message, "event_at", None))
    if event_time is None or message_time is None:
        return None
    delta = abs((event_time - message_time).total_seconds())
    if delta > window_seconds:
        return None
    event_type = getattr(event, "event_type", "unknown") or "unknown"
    message_type = getattr(message, "event_type", "unknown") or "unknown"
    known_types = event_type != "unknown" and message_type != "unknown"
    if known_types and event_type != message_type:
        return None
    signals = ["location_overlap", "reported_event_time_window"]
    score = 0.45 * place_overlap + 0.35 * (1 - delta / window_seconds)
    if known_types:
        score += 0.15
        signals.append("same_reported_event_type")
    title_tokens = _tokens(getattr(event, "title", ""))
    text_tokens = _tokens(getattr(message, "raw_text", ""))
    lexical_overlap = len(title_tokens & text_tokens) / max(1, len(title_tokens | text_tokens))
    if lexical_overlap:
        score += 0.05 * lexical_overlap
        signals.append("lexical_overlap")
    return MatchProposal(round(min(score, 1.0), 4), tuple(signals))

