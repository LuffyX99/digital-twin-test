import json
import logging
import os
from datetime import datetime
from pathlib import Path

import database
from services.college_integration import (
    SENSOR_STALE_AFTER_SECONDS,
    is_authorized_sensor,
    is_fresh_sensor,
)

logger = logging.getLogger(__name__)
DEFAULT_RULES_PATH = Path(__file__).resolve().parent.parent / "config" / "sensor-rules.json"
RULES_PATH = Path(os.getenv("CAMPUS_RULES_FILE", DEFAULT_RULES_PATH))
with RULES_PATH.open(encoding="utf-8") as rules_file:
    RULE_CONFIG = json.load(rules_file)

THRESHOLDS = RULE_CONFIG["thresholds"]
THRESHOLD_RULES = {
    "Temperature": ("temperature_c", "High temperature", "Temperature is above the configured safe threshold", "Reduce heat load and inspect HVAC equipment."),
    "Humidity": ("humidity_percent", "High humidity", "Humidity is above the configured safe threshold", "Inspect ventilation and check for moisture ingress."),
    "CO2": ("co2_ppm", "High CO2", "CO2 is above the configured air-quality threshold", "Increase ventilation and check room occupancy."),
    "Air Quality": ("air_quality_aqi", "Poor air quality", "Air quality is above the configured AQI threshold", "Inspect ventilation and investigate the source of airborne pollutants."),
    "Electricity": ("electricity_kwh", "Abnormal electricity consumption", "Electricity use is above the configured consumption threshold", "Inspect the circuit and connected loads for abnormal consumption."),
    "Water": ("water_usage_liters", "Abnormal water consumption", "Water use is above the configured consumption threshold", "Inspect fixtures and compare with recent water-use history."),
}
SIGNAL_RULES = {
    "Water Leak": ("water_leak", "Water leak detected", "A dedicated water-leak sensor reports water.", "Isolate the water supply and inspect the affected area.", "Critical", ["Administrator", "Maintenance Staff"]),
    "Smoke": ("smoke_detected", "Smoke detected", "A smoke sensor reports smoke.", "Raise the fire-safety procedure and inspect the affected area.", "Critical", ["Administrator", "Security Staff", "Maintenance Staff"]),
    "Fire": ("fire_detected", "Fire detected", "A fire sensor reports an active fire condition.", "Activate the emergency response and contact emergency services.", "Critical", ["Administrator", "Security Staff", "Maintenance Staff"]),
    "Power Status": ("power_failure", "Power failure", "A power-status sensor reports loss of supply.", "Check the electrical supply and backup power system.", "Critical", ["Administrator", "Maintenance Staff"]),
    "Equipment Fault": ("equipment_fault", "Equipment fault detected", "An equipment sensor reports a fault.", "Assign a maintenance technician to inspect the equipment.", "Warning", ["Administrator", "Maintenance Staff"]),
}
DEVICE_RULES = {
    "Light Status": ("lights_on", "Light malfunction"),
    "Fan Status": ("fans_on", "Fan malfunction"),
    "Projector Status": ("projector_on", "Projector malfunction"),
}
MANAGED_RULE_CODES = {
    *(f"threshold_{key}" for key in THRESHOLD_RULES),
    *(rule[0] for rule in SIGNAL_RULES.values()),
    *(f"device_mismatch_{key}" for key in DEVICE_RULES),
    "door_left_open",
    "sensor_offline",
    "lights_wasted",
    "projector_wasted",
}


def _threshold_severity(value, rule_key):
    limits = THRESHOLDS[rule_key]
    if value >= limits["critical"]:
        return "Critical"
    if value >= limits["warning"]:
        return "Warning"
    return None


def _audience(severity, extra=None):
    roles = {"Administrator", "Maintenance Staff"}
    roles.update(extra or [])
    if severity == "Warning":
        roles.add("Faculty")
    return sorted(roles)


def _add_condition(conditions, key, *, rule_code, sensor=None, room=None,
                   problem_name, message, action, severity, emergency=False):
    source = (sensor or {}).get("source") or (sensor or {}).get("data_source") or "Simulated"
    conditions[key] = {
        "rule_code": rule_code,
        "sensor_id": sensor.get("id") if sensor else None,
        "sensor_type": sensor.get("sensor_type") if sensor else None,
        "sensor_value": sensor.get("last_value") if sensor else None,
        "unit": sensor.get("unit") if sensor else None,
        "building_id": (sensor or room)["building_id"],
        "room_id": (sensor or {}).get("room_id") if sensor else room.get("id"),
        "room_name": room.get("name") if room else None,
        "problem_name": problem_name,
        "message": message,
        "description": message,
        "recommended_action": action,
        "severity": severity,
        "emergency": emergency,
        "data_source": source,
        "audience_roles": _audience(
            severity,
            ["Security Staff"] if emergency else None,
        ),
    }


def evaluate_alerts(on_alert=None):
    now = datetime.utcnow()
    now_text = now.isoformat()
    sensors = database.find("sensors")
    rooms = {room["id"]: room for room in database.find("rooms")}
    conditions = {}
    sensors_by_room = {}

    for sensor in sensors:
        sensor_id = sensor["id"]
        sensor_type = sensor.get("sensor_type")
        source = sensor.get("source") or sensor.get("data_source") or "Simulated"
        room = rooms.get(sensor.get("room_id"))
        if source != "Real" or not is_authorized_sensor(sensor):
            continue
        if room:
            sensors_by_room.setdefault(room["id"], []).append(sensor)
        stale_after = SENSOR_STALE_AFTER_SECONDS
        if not is_fresh_sensor(sensor, now=now, max_age_seconds=stale_after):
            _add_condition(
                conditions, (sensor_id, "sensor_offline"),
                rule_code="sensor_offline", sensor=sensor, room=room,
                problem_name="Sensor offline",
                message=f"{sensor_type} sensor {sensor.get('external_key', sensor_id)} is not reporting.",
                action="Check the sensor power, network connection and gateway.",
                severity="Warning",
            )
            continue
        raw_value = sensor.get("last_value")
        try:
            value = float(raw_value)
        except (OverflowError, TypeError, ValueError):
            continue
        if value != value or value in {float("inf"), float("-inf")}:
            continue

        if sensor_type in THRESHOLD_RULES:
            rule_key, problem_name, message, action = THRESHOLD_RULES[sensor_type]
            severity = _threshold_severity(value, rule_key)
            if severity:
                _add_condition(
                    conditions, (sensor_id, f"threshold_{sensor_type}"),
                    rule_code=f"threshold_{sensor_type}", sensor=sensor, room=room,
                    problem_name=problem_name,
                    message=f"{message} ({value:g} {sensor.get('unit', '')}).",
                    action=action,
                    severity=severity,
                )

        signal_rule = SIGNAL_RULES.get(sensor_type)
        if signal_rule and value >= 0.5:
            rule_code, problem_name, message, action, severity, audiences = signal_rule
            _add_condition(
                conditions, (sensor_id, rule_code),
                rule_code=rule_code, sensor=sensor, room=room,
                problem_name=problem_name,
                message=message,
                action=action,
                severity=severity,
                emergency=sensor_type in {"Smoke", "Fire"},
            )
            conditions[(sensor_id, rule_code)]["audience_roles"] = _audience(severity, audiences)

        if sensor_type == "Door Open" and value >= 0.5:
            metadata = sensor.get("metadata") or {}
            try:
                open_seconds = float(metadata.get("open_duration_seconds", 0))
            except (TypeError, ValueError):
                open_seconds = 0
            if open_seconds >= float(THRESHOLDS["door_open_seconds"]):
                _add_condition(
                    conditions, (sensor_id, "door_left_open"),
                    rule_code="door_left_open", sensor=sensor, room=room,
                    problem_name="Door left open",
                    message=f"Door has remained open for {round(open_seconds)} seconds.",
                    action="Check the door and close it if the area should be secured.",
                    severity="Warning",
                    emergency=True,
                )

        device_rule = DEVICE_RULES.get(sensor_type)
        if room and device_rule:
            device_field, device_name = device_rule
            command = (room.get("device_commands") or {}).get(device_field)
            if not isinstance(command, dict) or command.get("source") != "Real":
                continue
            expected = int(bool(command.get("enabled")))
            if int(value >= 0.5) != expected:
                rule_code = f"device_mismatch_{device_field}"
                _add_condition(
                    conditions, (sensor_id, rule_code),
                    rule_code=rule_code, sensor=sensor, room=room,
                    problem_name=f"{device_name} malfunction",
                    message=f"{device_name} commanded {'ON' if expected else 'OFF'} but its sensor reports {'ON' if value >= 0.5 else 'OFF'}.",
                    action=f"Inspect the {device_name.lower()} and its control circuit.",
                    severity="Warning",
                )

    stale_after = SENSOR_STALE_AFTER_SECONDS

    def numeric_value(sensor):
        try:
            value = float(sensor.get("last_value"))
        except (OverflowError, TypeError, ValueError):
            return None
        return value if value == value and value not in {float("inf"), float("-inf")} else None

    def is_fresh(sensor):
        return is_fresh_sensor(sensor, now=now, max_age_seconds=stale_after)

    for room in rooms.values():
        if room.get("room_type", "").lower() != "classroom":
            continue
        room_sensors = sensors_by_room.get(room["id"], [])
        occupancy_sensors = [
            sensor for sensor in room_sensors
            if sensor.get("sensor_type") == "Occupancy" and is_fresh(sensor)
        ]
        if not occupancy_sensors or any(numeric_value(sensor) > 0 for sensor in occupancy_sensors):
            continue
        for sensor_type, rule_code, device_name in (
            ("Light Status", "lights_wasted", "Lights"),
            ("Projector Status", "projector_wasted", "Projector"),
        ):
            for sensor in room_sensors:
                reading = numeric_value(sensor)
                device_is_on = reading is not None and reading >= 0.5
                if sensor.get("sensor_type") != sensor_type or not is_fresh(sensor) or not device_is_on:
                    continue
                _add_condition(
                    conditions, (sensor["id"], rule_code),
                    rule_code=rule_code, sensor=sensor, room=room,
                    problem_name=f"{device_name} left on in an empty classroom",
                    message=f"Real {device_name.lower()} and occupancy sensors report an empty classroom with {device_name.lower()} ON.",
                    action=f"Switch off the {device_name.lower()} or confirm that the room is in use.",
                    severity="Warning",
                )

    active_alerts = database.find(
        "alerts",
        {"status": "Open", "rule_code": {"$in": sorted(MANAGED_RULE_CODES)}},
    )
    suppressed_alerts = database.find(
        "alerts",
        {
            "status": "Resolved",
            "manual_suppressed_until_clear": True,
            "rule_code": {"$in": sorted(MANAGED_RULE_CODES)},
        },
    )
    active_by_key = {}
    for alert in active_alerts:
        if alert.get("sensor_id") is not None:
            key = (alert["sensor_id"], alert.get("rule_code"))
        else:
            key = (None, alert.get("room_id"), alert.get("rule_code"))
        active_by_key[key] = alert
    suppressed_by_key = {}
    for alert in suppressed_alerts:
        if alert.get("sensor_id") is not None:
            key = (alert["sensor_id"], alert.get("rule_code"))
        else:
            key = (None, alert.get("room_id"), alert.get("rule_code"))
        suppressed_by_key[key] = alert

    created = 0
    for key, condition in conditions.items():
        existing = active_by_key.pop(key, None)
        if key in suppressed_by_key:
            suppressed_by_key.pop(key)
            continue
        if existing:
            if existing.get("severity") != condition["severity"]:
                database.update_one("alerts", {"id": existing["id"]}, {"$set": {
                    "severity": condition["severity"],
                    "sensor_value": condition["sensor_value"],
                    "updated_at": now_text,
                }})
            continue
        alert = {
            **condition,
            "status": "Open",
            "notification_status": "Pending",
            "created_at": now_text,
            "detected_at": now_text,
        }
        alert["id"] = database.insert("alerts", alert)
        if on_alert:
            on_alert(alert)
        database.update_one("alerts", {"id": alert["id"]}, {"$set": {
            "notification_status": "In-app queued",
        }})
        created += 1

    for alert in active_by_key.values():
        database.update_one("alerts", {"id": alert["id"]}, {"$set": {
            "status": "Resolved",
            "resolution_note": "Condition returned within the configured safe range.",
            "resolved_at": now_text,
            "updated_at": now_text,
        }})
    for alert in suppressed_by_key.values():
        database.update_one("alerts", {"id": alert["id"]}, {"$set": {
            "manual_suppressed_until_clear": False,
            "updated_at": now_text,
        }})
    return created
