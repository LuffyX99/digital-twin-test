from datetime import datetime, timezone
import json
import os
from pathlib import Path
from urllib.parse import urlparse

import database

_RULES_PATH = Path(__file__).resolve().parent.parent / "config" / "sensor-rules.json"
with _RULES_PATH.open(encoding="utf-8") as _rules_file:
    _sensor_stale_default = json.load(_rules_file)["thresholds"]["sensor_offline_seconds"]
SENSOR_STALE_AFTER_SECONDS = int(os.getenv(
    "SENSOR_STALE_AFTER_SECONDS", str(_sensor_stale_default),
))


def _has_https_source(record, field):
    source_url = (record or {}).get(field)
    if not isinstance(source_url, str):
        return False
    parsed = urlparse(source_url)
    return parsed.scheme == "https" and bool(parsed.netloc)


def verified_location(building_id, college_entity_id, room_id=None):
    building = database.find_one("buildings", {"id": building_id})
    if (
        not building
        or building.get("verification_status") != "Verified"
        or not _has_https_source(building, "source_url")
    ):
        return None

    campus = database.find_one("campuses", {
        "id": building.get("campus_id"),
        "college_entity_id": college_entity_id,
        "verification_status": "Verified",
    })
    if not campus or not _has_https_source(campus, "official_source_url"):
        return None

    room = None
    if room_id is not None:
        room = database.find_one("rooms", {
            "id": room_id,
            "building_id": building_id,
            "verification_status": "Verified",
        })
        if not room or not _has_https_source(room, "source_url"):
            return None
    return {"campus": campus, "building": building, "room": room}


def is_authorized_sensor(sensor):
    if (
        not sensor
        or sensor.get("source") != "Real"
        or not sensor.get("college_entity_id")
        or not isinstance(sensor.get("campus_id"), int)
    ):
        return False
    location = verified_location(
        sensor.get("building_id"),
        sensor["college_entity_id"],
        sensor.get("room_id"),
    )
    return bool(location and location["campus"]["id"] == sensor["campus_id"])


def is_fresh_sensor(sensor, now=None, max_age_seconds=None):
    if not sensor or sensor.get("status") != "Online":
        return False
    try:
        value = float(sensor["last_value"])
    except (KeyError, OverflowError, TypeError, ValueError):
        return False
    if value != value or value in {float("inf"), float("-inf")}:
        return False
    observed_at = sensor.get("last_seen_at") or sensor.get("updated_at")
    if isinstance(observed_at, str):
        try:
            observed_at = datetime.fromisoformat(observed_at.replace("Z", "+00:00"))
        except ValueError:
            return False
    if not isinstance(observed_at, datetime):
        return False
    if observed_at.tzinfo is None:
        observed_at = observed_at.replace(tzinfo=timezone.utc)
    current_time = now or datetime.now(timezone.utc)
    if current_time.tzinfo is None:
        current_time = current_time.replace(tzinfo=timezone.utc)
    age_seconds = (current_time - observed_at).total_seconds()
    max_age = SENSOR_STALE_AFTER_SECONDS if max_age_seconds is None else max_age_seconds
    return 0 <= age_seconds <= max_age
