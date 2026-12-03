import random
from datetime import datetime, timezone

import database
from services.alert_service import RULE_CONFIG

DEMO_SOURCE = "DEMO / SIMULATED"
DEMO_CAMPUS_KEY = "smart-campus-demo-v1"
READING_RETENTION_LIMIT = 5000
THRESHOLD_RULES = {
    "Temperature": ("temperature_c", "High temperature"),
    "Humidity": ("humidity_percent", "High humidity"),
    "CO2": ("co2_ppm", "High CO2"),
    "Air Quality": ("air_quality_aqi", "Poor air quality"),
    "Electricity": ("electricity_kwh", "Abnormal electricity consumption"),
    "Water": ("water_usage_liters", "Abnormal water consumption"),
}
VALUE_RANGES = {
    "Temperature": (20.0, 34.0),
    "Humidity": (38.0, 82.0),
    "Air Quality": (22.0, 105.0),
    "CO2": (420.0, 1250.0),
    "Electricity": (3.0, 68.0),
    "Water": (5.0, 250.0),
}


def _simulated_value(sensor, rng):
    sensor_type = sensor.get("sensor_type")
    if sensor_type == "Occupancy":
        room = database.find_one("rooms", {"id": sensor.get("room_id")}) or {}
        capacity = room.get("capacity") or 0
        return float(rng.randint(0, capacity)) if capacity else 0.0
    lower, upper = VALUE_RANGES[sensor_type]
    return round(rng.uniform(lower, upper), 1)


def _evaluate_demo_threshold(sensor, value, now_text, active_by_sensor):
    rule = THRESHOLD_RULES.get(sensor.get("sensor_type"))
    if not rule:
        return
    rule_key, title = rule
    limits = RULE_CONFIG["thresholds"][rule_key]
    severity = (
        "Critical" if value >= limits["critical"]
        else "Warning" if value >= limits["warning"]
        else None
    )
    existing = active_by_sensor.pop(sensor["id"], None)
    if severity is None:
        if existing:
            database.update_one("alerts", {"id": existing["id"]}, {"$set": {
                "status": "Resolved",
                "resolved_at": now_text,
                "resolution_note": "Simulated demo value returned below its configured threshold.",
                "updated_at": now_text,
            }})
        return

    fields = {
        "campus_id": sensor["campus_id"],
        "building_id": sensor["building_id"],
        "room_id": sensor["room_id"],
        "sensor_id": sensor["id"],
        "sensor_type": sensor["sensor_type"],
        "sensor_value": value,
        "unit": sensor.get("unit"),
        "rule_code": f"demo_threshold_{sensor['sensor_type'].casefold().replace(' ', '_')}",
        "alert_type": "DEMO / SIMULATED",
        "problem_name": title,
        "message": f"DEMO / SIMULATED {sensor['sensor_type']} reading crossed its configured {severity.lower()} threshold.",
        "severity": severity,
        "status": "Open",
        "data_source": DEMO_SOURCE,
        "created_at": now_text,
        "updated_at": now_text,
    }
    if existing:
        database.update_one("alerts", {"id": existing["id"]}, {"$set": {
            "sensor_value": value,
            "severity": severity,
            "message": fields["message"],
            "updated_at": now_text,
        }})
    else:
        database.insert("alerts", fields)


def tick():
    campus = database.find_one("campuses", {"demo_seed_key": DEMO_CAMPUS_KEY})
    if not campus:
        raise RuntimeError("The isolated demo campus has not been seeded.")

    sensors = database.find("sensors", {
        "campus_id": campus["id"],
        "source": "Simulated",
        "data_classification": "simulated_demo",
    })
    if not sensors:
        raise RuntimeError("The isolated demo campus has no simulated sensors.")

    now = datetime.now(timezone.utc)
    now_text = now.isoformat()
    rng = random.Random(now.timestamp())
    active_alerts = database.find("alerts", {
        "campus_id": campus["id"],
        "data_source": DEMO_SOURCE,
        "status": "Open",
        "sensor_id": {"$exists": True},
    })
    active_by_sensor = {alert["sensor_id"]: alert for alert in active_alerts}
    readings = []

    for sensor in sensors:
        value = _simulated_value(sensor, rng)
        database.update_one("sensors", {"id": sensor["id"]}, {"$set": {
            "last_value": value,
            "status": "Online",
            "updated_at": now_text,
            "last_seen_at": now_text,
            "data_source": DEMO_SOURCE,
        }})
        database.db.sensor_readings.insert_one({
            "campus_id": campus["id"],
            "building_id": sensor["building_id"],
            "room_id": sensor["room_id"],
            "sensor_id": sensor["id"],
            "sensor_type": sensor["sensor_type"],
            "value": value,
            "recorded_at": now_text,
            "data_source": DEMO_SOURCE,
        })
        if sensor["sensor_type"] == "Occupancy":
            database.update_one("rooms", {"id": sensor["room_id"]}, {"$set": {
                "occupancy": value,
                "occupancy_updated_at": now_text,
                "occupancy_source": DEMO_SOURCE,
            }})
        if sensor.get("equipment_id"):
            database.update_one("equipment", {"id": sensor["equipment_id"]}, {"$set": {
                "status": "Online",
                "last_communication_at": now_text,
                "status_source": DEMO_SOURCE,
            }})
        _evaluate_demo_threshold(sensor, value, now_text, active_by_sensor)
        readings.append({
            "sensor_id": sensor["id"],
            "room_id": sensor["room_id"],
            "sensor_type": sensor["sensor_type"],
            "value": value,
            "unit": sensor.get("unit"),
            "data_source": DEMO_SOURCE,
            "recorded_at": now_text,
        })

    for alert in active_by_sensor.values():
        database.update_one("alerts", {"id": alert["id"]}, {"$set": {
            "status": "Resolved",
            "resolved_at": now_text,
            "resolution_note": "Simulated demo value returned below its configured threshold.",
            "updated_at": now_text,
        }})

    database.db.security_devices.update_many(
        {
            "campus_id": campus["id"],
            "data_classification": "simulated_demo",
        },
        {"$set": {
            "status": "Online",
            "last_communication_at": now_text,
            "status_source": DEMO_SOURCE,
        }},
    )

    reading_count = database.count("sensor_readings", {
        "campus_id": campus["id"],
        "data_source": DEMO_SOURCE,
    })
    if reading_count > READING_RETENTION_LIMIT:
        oldest = list(database.db.sensor_readings.find(
            {"campus_id": campus["id"], "data_source": DEMO_SOURCE},
            {"_id": 1},
        ).sort("recorded_at", 1).limit(reading_count - READING_RETENTION_LIMIT))
        if oldest:
            database.db.sensor_readings.delete_many({
                "_id": {"$in": [reading["_id"] for reading in oldest]},
            })

    return {
        "campus_id": campus["id"],
        "generated_at": now_text,
        "data_source": DEMO_SOURCE,
        "readings": readings,
        "active_alerts": database.count("alerts", {
            "campus_id": campus["id"],
            "data_source": DEMO_SOURCE,
            "status": "Open",
        }),
    }
