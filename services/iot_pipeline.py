import json
import logging
import os
import re
from datetime import datetime, timedelta, timezone

import database
from services.college_integration import verified_location

logger = logging.getLogger(__name__)
SUPPORTED_SENSOR_TYPES = {
    "Temperature", "Humidity", "Air Quality", "CO2", "Electricity", "Water",
    "Occupancy", "Light Level", "Noise", "Solar Generation", "Water Leak",
    "Smoke", "Fire", "Door Open", "Power Status", "Light Status", "Fan Status",
    "Projector Status", "AC Status", "Equipment Fault",
}
BINARY_SENSOR_TYPES = {
    "Water Leak", "Smoke", "Fire", "Door Open", "Power Status", "Light Status",
    "Fan Status", "Projector Status", "AC Status", "Equipment Fault",
}
ALLOWED_STATUS = {"Online", "Offline", "Error"}
_mqtt_client = None


def ingest_reading(payload, source="Real", *, allow_registration=False):
    if source != "Real":
        raise ValueError("Only real sensor readings can use the hardware ingestion pipeline.")
    if not isinstance(payload, dict):
        raise ValueError("The reading payload must be a JSON object.")

    sensor_key = payload.get("sensor_key")
    sensor_type = payload.get("sensor_type")
    college_entity_id = payload.get("college_entity_id")
    if not isinstance(college_entity_id, str) or not re.fullmatch(r"Q[1-9]\d*", college_entity_id):
        raise ValueError("college_entity_id must be the verified institution's Wikidata ID.")
    if not isinstance(sensor_key, str) or not sensor_key.strip() or len(sensor_key) > 160:
        raise ValueError("sensor_key must be a non-empty string of at most 160 characters.")
    if sensor_type not in SUPPORTED_SENSOR_TYPES:
        raise ValueError("sensor_type is not supported.")
    try:
        building_id = int(payload["building_id"])
    except (KeyError, OverflowError, TypeError, ValueError):
        raise ValueError("building_id must identify an existing building.") from None
    location = verified_location(building_id, college_entity_id)
    if not location:
        raise ValueError("Sensor location must be linked to a verified college and sourced building.")
    campus = location["campus"]

    room_id = payload.get("room_id")
    if room_id is None:
        raise ValueError("room_id is required so sensor readings remain room-scoped.")
    try:
        room_id = int(room_id)
    except (TypeError, ValueError):
        raise ValueError("room_id must identify a room in the selected building.") from None
    location = verified_location(building_id, college_entity_id, room_id)
    if not location:
        raise ValueError("Room not found in the selected building.")

    status = payload.get("status", "Online")
    if status not in ALLOWED_STATUS:
        raise ValueError("status must be Online, Offline or Error.")
    value = None
    if status == "Online":
        try:
            value = float(payload["value"])
        except (KeyError, TypeError, ValueError):
            raise ValueError("value must be a finite number for an online sensor.") from None
        if value != value or value in {float("inf"), float("-inf")}:
            raise ValueError("value must be a finite number.")
        if sensor_type in BINARY_SENSOR_TYPES and value not in {0, 1}:
            raise ValueError(f"{sensor_type} values must be 0 or 1.")
    metadata = payload.get("metadata") or {}
    if not isinstance(metadata, dict) or len(metadata) > 32:
        raise ValueError("metadata must be an object with at most 32 fields.")
    if "open_duration_seconds" in metadata:
        try:
            duration = float(metadata["open_duration_seconds"])
        except (OverflowError, TypeError, ValueError):
            raise ValueError("metadata.open_duration_seconds must be a non-negative number.") from None
        if duration < 0 or duration != duration or duration in {float("inf"), float("-inf")}:
            raise ValueError("metadata.open_duration_seconds must be a non-negative number.")
        metadata["open_duration_seconds"] = duration

    now = datetime.now(timezone.utc)
    observed_at = payload.get("observed_at")
    if observed_at:
        try:
            observed = datetime.fromisoformat(str(observed_at).replace("Z", "+00:00"))
        except ValueError:
            raise ValueError("observed_at must be an ISO 8601 timestamp.") from None
        if observed.tzinfo is None:
            observed = observed.replace(tzinfo=timezone.utc)
        if observed > now + timedelta(minutes=5):
            raise ValueError("observed_at cannot be more than five minutes in the future.")
        recorded_at = observed.astimezone(timezone.utc).replace(tzinfo=None).isoformat()
    else:
        recorded_at = now.replace(tzinfo=None).isoformat()
    received_at = now.replace(tzinfo=None).isoformat()

    sensor = database.find_one("sensors", {
        "source": "Real",
        "external_key": sensor_key.strip(),
    })
    if sensor and (
        sensor.get("college_entity_id") != college_entity_id
        or sensor["building_id"] != building_id
        or sensor["sensor_type"] != sensor_type
        or sensor.get("room_id") != room_id
    ):
        raise ValueError("sensor_key is already registered to a different location or sensor type.")
    if not sensor:
        if not allow_registration:
            raise ValueError("sensor_key is not registered; ask an administrator to authorize it first.")
        sensor_id = database.insert("sensors", {
            "college_entity_id": college_entity_id,
            "campus_id": campus["id"],
            "building_id": building_id,
            "room_id": room_id,
            "sensor_type": sensor_type,
            "unit": payload.get("unit", "state" if sensor_type in BINARY_SENSOR_TYPES else ""),
            "external_key": sensor_key.strip(),
            "source": "Real",
            "data_source": "Real sensor",
            "status": status,
            "last_value": value,
            "updated_at": received_at,
            "last_seen_at": received_at if status == "Online" else None,
            "metadata": metadata,
        })
    else:
        sensor_id = sensor["id"]
        updates = {
            "college_entity_id": college_entity_id,
            "campus_id": campus["id"],
            "status": status,
            "updated_at": received_at,
            "metadata": metadata,
        }
        if status == "Online":
            updates["last_value"] = value
            updates["last_seen_at"] = received_at
        database.update_one("sensors", {"id": sensor_id}, {"$set": updates})

    if status == "Online":
        database.insert("sensor_readings", {
            "college_entity_id": college_entity_id,
            "campus_id": campus["id"],
            "sensor_id": sensor_id,
            "sensor_type": sensor_type,
            "value": value,
            "recorded_at": recorded_at,
            "data_source": "Real",
            "quality": payload.get("quality", "Good"),
        })

    return {
        "sensor_id": sensor_id,
        "college_entity_id": college_entity_id,
        "campus_id": campus["id"],
        "sensor_key": sensor_key.strip(),
        "building_id": building_id,
        "room_id": room_id,
        "sensor_type": sensor_type,
        "status": status,
        "data_source": "Real sensor",
        "recorded_at": recorded_at,
    }


def start_mqtt_consumer(on_reading, on_status=None):
    global _mqtt_client
    host = os.getenv("MQTT_HOST")
    if not host:
        raise RuntimeError("MQTT_HOST must be set when MQTT_ENABLED is true.")
    try:
        import paho.mqtt.client as mqtt
    except ImportError as error:
        raise RuntimeError("MQTT is enabled but paho-mqtt is not installed.") from error

    topic = os.getenv("MQTT_TOPIC", "smart-campus/+/+/telemetry")
    port = int(os.getenv("MQTT_PORT", "8883" if os.getenv("MQTT_TLS") == "true" else "1883"))
    client = mqtt.Client(
        mqtt.CallbackAPIVersion.VERSION2,
        client_id=os.getenv("MQTT_CLIENT_ID", "smart-campus-ingest"),
    )
    username = os.getenv("MQTT_USERNAME")
    if username:
        client.username_pw_set(username, os.getenv("MQTT_PASSWORD"))
    if os.getenv("MQTT_TLS", "false").lower() == "true":
        client.tls_set()

    def on_connect(mqtt_client, userdata, flags, reason_code, properties):
        if reason_code.is_failure:
            logger.error("MQTT connection failed: %s", reason_code)
            if on_status:
                on_status(f"error: {reason_code}")
            return
        mqtt_client.subscribe(topic, qos=1)
        logger.info("MQTT sensor consumer subscribed to %s", topic)
        if on_status:
            on_status("connected")

    def on_disconnect(mqtt_client, userdata, disconnect_flags, reason_code, properties):
        if on_status:
            on_status("disconnected")

    def on_message(mqtt_client, userdata, message):
        try:
            payload = json.loads(message.payload.decode("utf-8"))
            on_reading(payload)
        except (UnicodeDecodeError, json.JSONDecodeError, ValueError):
            logger.exception("Rejected invalid MQTT telemetry message on %s", message.topic)
        except Exception:
            logger.exception("Failed to process MQTT telemetry message on %s", message.topic)

    client.on_connect = on_connect
    client.on_message = on_message
    client.connect(host, port, keepalive=60)
    client.loop_start()
    _mqtt_client = client
    return client
