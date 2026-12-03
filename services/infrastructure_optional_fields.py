"""Validation helpers for additive, optional infrastructure fields."""

from __future__ import annotations

import math
from datetime import datetime
from urllib.parse import urlsplit


ROOM_TYPES = frozenset({"classroom", "lab", "seminar_hall", "study_room", "other"})


def validate_room_type(value):
    if value is None:
        return None
    if not isinstance(value, str) or value not in ROOM_TYPES:
        raise ValueError("type must be classroom, lab, seminar_hall, study_room, other, or null.")
    return value


def validate_quantity(value):
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError("quantity must be a positive integer or null.")
    return value


def validate_confidence(value):
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("confidence must be a number from 0 to 1 or null.")
    if not math.isfinite(value) or not 0 <= value <= 1:
        raise ValueError("confidence must be a number from 0 to 1 or null.")
    return float(value)


def validate_sources(value):
    if value is None:
        return None
    if not isinstance(value, list):
        raise ValueError("sources must be an array or null.")
    validated = []
    for index, source in enumerate(value, 1):
        if not isinstance(source, dict):
            raise ValueError(f"sources[{index - 1}] must be an object.")
        if not {"url", "fetched_at", "evidence"}.issubset(source):
            raise ValueError(f"sources[{index - 1}] must include url, fetched_at, and evidence.")
        url = source["url"]
        parsed = urlsplit(url) if isinstance(url, str) else None
        if parsed is None or parsed.scheme != "https" or not parsed.hostname:
            raise ValueError(f"sources[{index - 1}].url must be an absolute HTTPS URL.")
        fetched_at = source["fetched_at"]
        if fetched_at is not None:
            if not isinstance(fetched_at, str):
                raise ValueError(f"sources[{index - 1}].fetched_at must be an ISO-8601 timestamp or null.")
            try:
                parsed_date = datetime.fromisoformat(fetched_at.replace("Z", "+00:00"))
            except ValueError:
                raise ValueError(f"sources[{index - 1}].fetched_at must be an ISO-8601 timestamp or null.") from None
            if parsed_date.tzinfo is None:
                raise ValueError(f"sources[{index - 1}].fetched_at must include a timezone.")
        evidence = source["evidence"]
        if evidence is not None and not isinstance(evidence, (str, dict, list)):
            raise ValueError(f"sources[{index - 1}].evidence must be text, an object, an array, or null.")
        validated.append(dict(source))
    return validated


def optional_fields_from_payload(payload, entity_type):
    """Return only supported optional fields explicitly present in an API body."""
    optional = {}
    if entity_type == "room" and "type" in payload:
        optional["type"] = validate_room_type(payload["type"])
    if entity_type == "equipment" and "quantity" in payload:
        optional["quantity"] = validate_quantity(payload["quantity"])
    if "sources" in payload:
        optional["sources"] = validate_sources(payload["sources"])
    if "confidence" in payload:
        optional["confidence"] = validate_confidence(payload["confidence"])
    return optional


def reviewed_source_entry(row):
    """Build the additive source entry from already-reviewed import provenance."""
    url = row.get("source_url")
    if not isinstance(url, str) or not url:
        return None
    evidence = {
        key: row[key]
        for key in (
            "source_wording", "source_evidence_description", "source_locator",
            "source_content_sha256",
        )
        if row.get(key) is not None
    }
    return {
        "url": url,
        "fetched_at": row.get("source_collected_at"),
        "evidence": evidence or None,
    }
