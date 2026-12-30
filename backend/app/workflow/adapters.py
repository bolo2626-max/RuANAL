"""Explicit source boundary. No adapter here opens the collector database.

The legacy mapper is a pure transformation for caller-supplied rows. Enabling a
live collector, choosing its timezone and supplying reviewed event anchors are
separate integration work; demo readiness is not evidence of live connectivity.
"""

from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone, tzinfo
from hashlib import sha256
import json
from typing import Any, Iterable, Mapping, Protocol


class SourceAdapter(Protocol):
    name: str

    def read_batch(self, stage: str) -> dict[str, Any]: ...


class SyntheticAdapter:
    name = "synthetic-fixtures"

    def read_batch(self, stage: str) -> dict[str, Any]:
        from .fixtures import fixture_batch

        return fixture_batch(stage)


class LegacyRowAdapter:
    """Map supplied collector observations, with versioned immutable IDs.

    ``metadata.editorial_claims`` is an explicit upstream extraction field, not
    an instruction to this mapper. With no supplied claims the message remains
    unreviewed evidence. Neither source text nor a model output can publish it.
    """

    name = "legacy-mysql"

    def __init__(
        self,
        source_timezone: tzinfo | None = None,
        *,
        rows: Iterable[Mapping[str, Any]] | None = None,
        stream: str | None = None,
        event_anchors: list[dict[str, Any]] | None = None,
    ):
        self.source_timezone = source_timezone
        self._rows = tuple(deepcopy(dict(row)) for row in rows) if rows is not None else None
        self._stream = stream
        self._anchors = deepcopy(event_anchors or [])

    def read_batch(self, stage: str = "supplied-rows") -> dict[str, Any]:
        """The same adapter contract, backed only by explicitly supplied rows."""
        if self._rows is None or self._stream is None:
            raise RuntimeError("No collector rows supplied; live connectivity is not configured")
        if stage != "supplied-rows":
            raise ValueError("The collector adapter only supports supplied-rows")
        result = self.rows_to_batch(self._rows, stream=self._stream)
        result["events"] = deepcopy(self._anchors)
        return result

    def _time(self, value: Any) -> str | None:
        if value is None:
            return None
        parsed = value if isinstance(value, datetime) else datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            if self.source_timezone is None:
                raise ValueError("An explicit source timezone is required for naive collector timestamps")
            parsed = parsed.replace(tzinfo=self.source_timezone)
        return parsed.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")

    def rows_to_batch(self, rows: Iterable[Mapping[str, Any]], *, stream: str) -> dict[str, Any]:
        if stream not in {"ru", "ua"}:
            raise ValueError("Unknown collector stream")
        messages = []
        for row in rows:
            metadata = deepcopy(row.get("metadata") or {})
            if isinstance(metadata, str):
                metadata = json.loads(metadata)
            if not isinstance(metadata, dict):
                raise ValueError("Collector metadata must be an object")
            published = self._time(row.get("published_at"))
            if published is None:
                raise ValueError("Collector publication time is required; do not infer it from ingestion time")
            raw_text = str(row.get("text") or row.get("title") or "")
            media = deepcopy(row.get("media_json"))
            if isinstance(media, str):
                try:
                    media = json.loads(media)
                except json.JSONDecodeError:
                    # Preserve malformed source metadata without interpreting it
                    # as an address to fetch or silently losing the observation.
                    pass
            native_metadata = {
                "collector_id": str(row["id"]),
                "external_id": row.get("external_id"),
                "grouped_id": row.get("grouped_id"),
                "content_hash": row.get("content_hash"),
                "media_count": row.get("media_count"),
                "media_json": media,
                "source_type": row.get("source_type"),
                "source_id": row.get("source_id"),
                "source_name": row.get("source_name"),
                "source_table": f"content_items_{stream}",
                "collector_metadata": metadata,
            }
            # Source identity, media, corrections and metadata all participate in
            # the version. A content edit never overwrites an earlier raw row.
            material = {"text": raw_text, "url": row.get("url"), "source": native_metadata, "published_at": published}
            digest = sha256(json.dumps(material, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()[:20]
            identity = f"legacy:{stream}:{row['id']}:{digest}"
            native_metadata["source_revision"] = digest
            if isinstance(media, list):
                raw_media = [entry if isinstance(entry, dict) else {"source_value": entry} for entry in media]
            elif media is None:
                raw_media = []
            else:
                raw_media = [media if isinstance(media, dict) else {"source_value": media}]
            claims = []
            for index, value in enumerate(metadata.get("editorial_claims", [])):
                if not isinstance(value, dict):
                    raise ValueError("Collector claims must be objects")
                claims.append({
                    "id": f"{identity}:claim:{index}",
                    "question": value.get("question", "Что сообщил источник?"),
                    "text": value["text"],
                    "chain_id": value.get("chain_id"),
                    "chain_basis": value.get("chain_basis", ""),
                    "predicate": value.get("predicate"),
                    "value": value.get("value"),
                    "total": value.get("total"),
                })
            messages.append({
                "id": identity,
                "source_id": str(row.get("source_id") or row.get("source_name") or "unknown"),
                "source_name": str(row.get("source_name") or "Источник не указан"),
                "stream": stream,
                "language": metadata.get("language"),
                "published_at": published,
                "event_at": self._time(metadata.get("event_at")),
                "location": str(metadata.get("location") or ""),
                "event_type": str(metadata.get("event_type") or "unknown"),
                "raw_text": raw_text,
                "raw_url": row.get("url"),
                "raw_media": raw_media,
                "source_metadata": native_metadata,
                "claims": claims,
                "provenance": metadata.get("provenance", []),
                "synthetic": False,
            })
        return {"synthetic": False, "events": [], "messages": messages, "stage": "supplied-rows"}
