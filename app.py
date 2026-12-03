import csv
import hmac
import io
import logging
import os
import re
import secrets
import statistics
from datetime import datetime, timedelta, timezone
from functools import wraps
from pathlib import Path
from urllib.parse import urlparse
from uuid import uuid4

from flask import Flask, abort, flash, jsonify, redirect, render_template, request, send_from_directory, session, url_for, Response
from flask_socketio import SocketIO, disconnect, join_room
from pymongo.errors import DuplicateKeyError, PyMongoError
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.utils import secure_filename

import database
from college_directory import CollegeDirectoryError, get_college, search_colleges
from services import academic_service
from services.bengaluru_colleges import (
    COLLEGE_CATEGORIES,
    ensure_bengaluru_college_directory,
)
from services.alert_service import RULE_CONFIG, evaluate_alerts
from services.batch_content_extractor import BatchContentExtractor
from services.college_batch_state import create_batch as create_college_research_batch
from services.college_directory_snapshot import (
    MongoSnapshotReader,
    capture_snapshot,
)
from services.college_integration import (
    SENSOR_STALE_AFTER_SECONDS,
    is_authorized_sensor,
    is_fresh_sensor,
    verified_location,
)
from services.iot_pipeline import ingest_reading, start_mqtt_consumer
from services.sensor_simulator import tick as simulate_demo_tick
from services.source_registry import FetchPolicy, SafeFetcher, SourceRegistry
from services.infrastructure_candidate_format import InfrastructureCandidateNormalizer
from services.infrastructure_import_workflow import (
    BATCH_ROOT as INFRASTRUCTURE_BATCH_ROOT,
    WorkflowFileError,
    approved_import_package as build_approved_infrastructure_package,
    candidate_review_map as infrastructure_candidate_review_map,
    candidate_documents as infrastructure_candidate_documents,
    latest_discovery as latest_infrastructure_discovery,
    list_batches as list_infrastructure_batches,
    load_batch as load_infrastructure_batch,
    save_discovery_suggestions,
    save_candidate_review,
    save_source_domain_review,
    source_domain_review_map as infrastructure_source_domain_review_map,
    require_verified_official_source,
    workspace_for as infrastructure_workspace_for,
)
from services.infrastructure_importer import InfrastructureImporter
from services.infrastructure_optional_fields import optional_fields_from_payload
from scripts.import_infrastructure import import_indexes_ready
from services.notification_service import send_alert_email
from services.osm_college_directory import (
    OpenStreetMapDirectoryError,
    fetch_bengaluru_colleges,
)
from services.prediction_service import refresh_predictions

def _resolve_secret_key():
    secret_key = os.getenv("SECRET_KEY")
    if secret_key:
        return secret_key
    if os.getenv("FLASK_ENV", "").lower() == "production":
        raise RuntimeError("SECRET_KEY must be configured in production.")
    return secrets.token_urlsafe(32)


app = Flask(__name__)
logger = logging.getLogger(__name__)
app.secret_key = _resolve_secret_key()
socketio = SocketIO(app, async_mode="threading", cors_allowed_origins=[])
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.getenv(
        "SESSION_COOKIE_SECURE",
        "true" if os.getenv("FLASK_ENV") == "production" else "false",
    ).strip().lower() in {"1", "true", "yes", "on"},
    MAX_CONTENT_LENGTH=5 * 1024 * 1024,
)
MAINTENANCE_EVIDENCE_DIRECTORY = Path(app.instance_path) / "maintenance_evidence"
_mqtt_status = "disabled"
REGISTERED_DATA_CLASSIFICATIONS = ("admin_registered", "verified_external")
DEMO_CAMPUS_SEED_KEY = "smart-campus-demo-v1"
DEMO_DATA_SOURCE = "DEMO / SIMULATED"
DEVICE_SENSOR_TYPES = {
    "Fan Status", "Projector Status", "Light Status", "AC Status",
    "Water Leak", "Power Status", "Equipment Fault",
}
PENDING_MAINTENANCE_STATUSES = {"new", "pending", "assigned", "in progress"}
COMPLETED_MAINTENANCE_STATUSES = {"completed", "closed", "resolved"}


def _bengaluru_college_query(search=None):
    directory_query = _bengaluru_directory_query(search)
    campus_ids = [
        item["campus_id"]
        for item in database.find(
            "college_directory",
            directory_query,
            projection={"campus_id": 1},
        )
        if isinstance(item.get("campus_id"), int)
    ]
    return {"id": {"$in": campus_ids}}


def _bengaluru_directory_query(search=None, category=None):
    filters = [
        {"city": {"$regex": "^Bengaluru$", "$options": "i"}},
        {"state": {"$regex": "^Karnataka$", "$options": "i"}},
        {"is_active": {"$ne": False}},
    ]
    if category:
        filters.append({"category": category})
    if search:
        pattern = {"$regex": re.escape(search), "$options": "i"}
        filters.append({"$or": [
            {"name": pattern},
            {"address": pattern},
            {"city": pattern},
            {"state": pattern},
        ]})
    return {"$and": filters}


def _bengaluru_colleges(search=None, include_metrics=False, category=None):
    directory = database.find(
        "college_directory",
        _bengaluru_directory_query(search, category),
        sort=[("name", 1)],
        limit=200,
    )
    colleges = []
    for entry in directory:
        campus_id = entry.get("campus_id")
        campus = database.find_one("campuses", {"id": campus_id}) if campus_id is not None else None
        if not campus:
            continue
        college = {**campus, **entry, "id": campus_id, "campus_id": campus_id}
        colleges.append(college)
        if include_metrics:
            summary = campus_dashboard_metrics(campus_id)
            college["metrics"] = summary["metrics"] if summary else {}
    return colleges


def _default_bengaluru_campus_id():
    selected_id = session.get("campus_id")
    if selected_id is not None and database.find_one(
        "campuses",
        {"$and": [{"id": selected_id}, _bengaluru_college_query()]},
        {"id": 1},
    ):
        return selected_id
    colleges = database.find(
        "campuses",
        _bengaluru_college_query(),
        sort=[("name", 1)],
        limit=1,
    )
    return colleges[0]["id"] if colleges else None


def _demo_campus():
    return database.find_one("campuses", {"demo_seed_key": DEMO_CAMPUS_SEED_KEY})


def _admin_management_campus(campus_id):
    demo = _demo_campus()
    if demo and demo.get("demo_seed_key") == DEMO_CAMPUS_SEED_KEY and demo["id"] == campus_id:
        return demo
    return database.find_one(
        "campuses",
        {"$and": [{"id": campus_id}, _bengaluru_college_query()]},
    )


def _admin_management_campuses():
    campuses = _bengaluru_colleges()
    demo = _demo_campus()
    if demo and demo.get("demo_seed_key") == DEMO_CAMPUS_SEED_KEY:
        campuses.append(demo)
    return sorted(campuses, key=lambda campus: campus.get("name", "").casefold())


def _admin_management_entity_query(query=None):
    query = query or {}
    demo = _demo_campus()
    if not demo or demo.get("demo_seed_key") != DEMO_CAMPUS_SEED_KEY:
        return _registered_entity_query(query)
    return {"$or": [
        _registered_entity_query(query),
        {
            "$and": [
                query,
                {"campus_id": demo["id"], "data_classification": "simulated_demo"},
            ],
        },
    ]}


def _admin_management_record_metadata(campus_id):
    campus = _demo_campus()
    if campus and campus.get("demo_seed_key") == DEMO_CAMPUS_SEED_KEY and campus["id"] == campus_id:
        return {
            "source": DEMO_DATA_SOURCE,
            "data_source": DEMO_DATA_SOURCE,
            "data_classification": "simulated_demo",
            "verification_status": "Demo only",
        }
    return {
        "source": "Administrator registration",
        "data_source": "Administrator registration",
        "data_classification": "admin_registered",
        "verification_status": "Admin Registered",
    }


def _admin_registered_infrastructure(campus_id):
    """Return only non-demo records linked to this campus' registered buildings."""
    buildings = database.find(
        "buildings",
        _registered_entity_query({"campus_id": campus_id}),
        sort=[("name", 1)],
    )
    building_by_id = {item["id"]: item for item in buildings}
    building_ids = set(building_by_id)

    def linked_records(collection, sort=None):
        records = database.find(
            collection,
            _registered_entity_query({"building_id": {"$in": sorted(building_ids)}}),
            sort=sort,
        ) if building_ids else []
        return [
            item for item in records
            if item.get("building_id") in building_ids
            and item.get("campus_id", campus_id) == campus_id
        ]

    floors = linked_records("floors", [("building_id", 1), ("floor_number", 1)])
    floor_by_id = {item["id"]: item for item in floors}
    rooms = [
        item for item in linked_records("rooms", [("building_id", 1), ("name", 1)])
        if item.get("floor_id") is None
        or (
            item.get("floor_id") in floor_by_id
            and floor_by_id[item["floor_id"]].get("building_id") == item.get("building_id")
        )
    ]
    room_ids = {item["id"] for item in rooms}
    equipment = [
        item for item in linked_records("equipment", [("building_id", 1), ("name", 1)])
        if item.get("room_id") is None or item.get("room_id") in room_ids
    ]
    return {
        "campus": database.find_one("campuses", {"id": campus_id}),
        "buildings": buildings,
        "floors": floors,
        "rooms": rooms,
        "equipment": equipment,
    }


def _infrastructure_registration_status(building, floors, rooms, equipment):
    if building.get("verification_status") == "Verified":
        return "Verified"
    if floors and rooms and equipment:
        return "Registered"
    return "Partially Registered"


def _registered_entity_query(query=None):
    filters = [
        {"data_classification": {"$ne": "simulated_demo"}},
        {"$or": [
            {"data_classification": {"$in": list(REGISTERED_DATA_CLASSIFICATIONS)}},
            {"verification_status": "Verified"},
        ]},
    ]
    if query:
        filters.insert(0, query)
    return {"$and": filters}


def _entity_name_key(value):
    return " ".join(value.casefold().split())


def _optional_infrastructure_response_fields(record, field_names):
    """Append only optional infrastructure fields already present in a record."""
    return {field: record[field] for field in field_names if field in record}


def _emit_campus_stats_updated(campus_id):
    socketio.emit(
        "campus_stats_updated",
        {"campus_id": campus_id},
        to=f"campus:{campus_id}",
    )


@app.after_request
def add_security_headers(response):
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    return response


def _visible_alert_query(username, role):
    source_query = {
        "$or": [
            {"data_source": "Real"},
            {"alert_type": "Announcement"},
        ],
    }
    if role == "Administrator":
        return source_query
    if role == "Maintenance Staff":
        role_query = {"$or": [
            {"audience_roles": "Maintenance Staff"},
            {"assigned_to": username},
        ]}
    elif role == "Security Staff":
        role_query = {"$or": [
            {"audience_roles": "Security Staff"},
            {"assigned_to": username},
        ]}
    elif role != "Faculty":
        return {"_id": {"$exists": False}}
    else:
        user = database.find_one("users", {"username": username}) or {}
        room_ids = user.get("assigned_room_ids", [])
        building_ids = user.get("assigned_building_ids", [])
        room_query = []
        if room_ids:
            room_query.append({"room_id": {"$in": room_ids}})
        if building_ids:
            room_query.append({"building_id": {"$in": building_ids}})
        room_query.append({
            "alert_type": "Announcement",
            "audience_roles": "Faculty",
        })
        room_query.append({"assigned_to": username})
        role_query = {"$or": room_query}
    return {"$and": [source_query, role_query]}


def _visible_alerts(username, role, limit=50):
    query = _visible_alert_query(username, role)
    alerts = database.find(
        "alerts", query, sort=[("created_at", -1)], limit=limit,
    )
    return _alerts_with_details(alerts)


def _alert_recipients(alert):
    recipients = set()
    building_id = alert.get("building_id")
    room_id = alert.get("room_id")
    audience_roles = alert.get("audience_roles", [])
    for user in database.find("users", projection={
        "username": 1, "role": 1, "assigned_room_ids": 1, "assigned_building_ids": 1,
    }):
        role = user.get("role")
        if role == "Administrator":
            recipients.add(user["username"])
        elif role == "Maintenance Staff" and (
            role in audience_roles or alert.get("assigned_to") == user["username"]
        ):
            recipients.add(user["username"])
        elif role == "Security Staff" and (
            role in audience_roles or alert.get("assigned_to") == user["username"]
        ):
            recipients.add(user["username"])
        elif role == "Faculty" and (
            room_id in user.get("assigned_room_ids", [])
            or building_id in user.get("assigned_building_ids", [])
            or alert.get("assigned_to") == user["username"]
            or (alert.get("alert_type") == "Announcement" and role in audience_roles)
            or (not room_id and not building_id and "Faculty" in audience_roles)
        ):
            recipients.add(user["username"])
    return recipients


def _publish_alert_notification(alert):
    if alert.get("data_source") != "Real" and alert.get("alert_type") != "Announcement":
        return
    enriched = _alerts_with_details([dict(alert)])[0]
    usernames = _alert_recipients(alert)
    for username in usernames:
        socketio.emit("campus_notification", enriched, room=f"user:{username}")
    recipients = database.find("users", {"username": {"$in": list(usernames)}}) if usernames else []
    email_status = send_alert_email(enriched, recipients)
    if alert.get("id"):
        database.update_one("alerts", {"id": alert["id"]}, {"$set": {
            "notification_status": "In-app queued" if usernames else "No eligible recipients",
            "email_status": email_status,
        }})


def _process_hardware_reading(payload):
    result = ingest_reading(payload, source="Real")
    evaluate_alerts(_publish_alert_notification)
    building = database.find_one("buildings", {"id": result["building_id"]})
    if building:
        snapshot = campus_twin_data(building["campus_id"])
        if snapshot:
            socketio.emit(
                "campus_twin_snapshot",
                snapshot,
                room=f"campus:{building['campus_id']}",
            )
    socketio.emit("sensor_reading_update", result, room=f"building:{result['building_id']}")
    return result


database.init_db()
database.add_verified_sir_mvit()
ensure_bengaluru_college_directory()


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not session.get("user"):
            return redirect(url_for("login"))
        return view(*args, **kwargs)
    return wrapped


def admin_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not session.get("user"):
            if request.path.startswith("/api/"):
                return jsonify({"error": "Authentication required"}), 401
            return redirect(url_for("login"))
        if session.get("role") != "Administrator":
            if request.path.startswith("/api/"):
                return jsonify({"error": "Administrator access required"}), 403
            abort(403)
        return view(*args, **kwargs)
    return wrapped


def operations_staff_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not session.get("user"):
            return jsonify({"error": "Authentication required"}), 401
        if session.get("role") not in {"Administrator", "Maintenance Staff", "Security Staff", "Faculty"}:
            return jsonify({"error": "Operations staff access required"}), 403
        return view(*args, **kwargs)
    return wrapped


def campus_dashboard_metrics(campus_id):
    campus = database.find_one("campuses", {"id": campus_id})
    if not campus:
        return None

    buildings = database.find(
        "buildings",
        _registered_entity_query({"campus_id": campus_id}),
        sort=[("name", 1)],
    )
    building_ids = [building["id"] for building in buildings]
    parent_filter = {"building_id": {"$in": building_ids}}
    floors = database.find(
        "floors", _registered_entity_query(parent_filter),
    ) if building_ids else []
    rooms = database.find(
        "rooms", _registered_entity_query(parent_filter),
    ) if building_ids else []
    equipment = database.find(
        "equipment", _registered_entity_query(parent_filter),
    ) if building_ids else []

    sensors = database.find(
        "sensors",
        {
            "building_id": {"$in": building_ids},
            "source": "Real",
            "sensor_type": {"$in": sorted(DEVICE_SENSOR_TYPES)},
        },
    ) if building_ids else []
    authorized_device_sensors = [
        sensor for sensor in sensors
        if is_authorized_sensor(sensor)
    ]
    connected_sensors = [
        sensor for sensor in authorized_device_sensors if is_fresh_sensor(sensor)
    ]
    known_devices = {
        sensor.get("device_id") or sensor.get("id")
        for sensor in authorized_device_sensors
        if sensor.get("device_id") is not None or sensor.get("id") is not None
    }
    connected_devices = {
        sensor.get("device_id") or sensor.get("id")
        for sensor in connected_sensors
        if sensor.get("device_id") is not None or sensor.get("id") is not None
    }

    active_alerts = database.count(
        "alerts",
        {
            "building_id": {"$in": building_ids},
            "data_source": "Real",
            "status": {"$in": ["Open", "New", "Pending", "Assigned", "In Progress", "Unresolved"]},
        },
    ) if building_ids else 0

    requests = database.find(
        "maintenance_requests",
        {"building_id": {"$in": building_ids}},
    ) if building_ids else []
    issues = database.find(
        "facility_issues",
        {"building_id": {"$in": building_ids}},
    ) if building_ids else []
    request_ids = {item.get("id") for item in requests}
    linked_issue_ids = {
        item.get("legacy_issue_id")
        for item in requests
        if item.get("legacy_issue_id") is not None
    }
    pending_maintenance = sum(
        1 for item in requests
        if str(item.get("status", "")).casefold() in PENDING_MAINTENANCE_STATUSES
    )
    completed_maintenance = sum(
        1 for item in requests
        if (
            str(item.get("status", "")).casefold() in {"completed", "closed"}
            and item.get("completion_verified_at")
            and item.get("verified_by")
        )
    )
    for issue in issues:
        if (
            issue.get("id") in linked_issue_ids
            or issue.get("maintenance_request_id") in request_ids
        ):
            continue
        status = str(issue.get("status", "")).casefold()
        if status in PENDING_MAINTENANCE_STATUSES or status == "open":
            pending_maintenance += 1
        elif status == "resolved" and issue.get("verified_by"):
            completed_maintenance += 1

    demo_records = {
        "buildings": database.count("buildings", {"data_classification": "simulated_demo"}),
        "rooms": database.count("rooms", {"data_classification": "simulated_demo"}),
        "equipment": database.count("equipment", {"data_classification": "simulated_demo"}),
        "sensors": database.count("sensors", {"data_classification": "simulated_demo"}),
        "alerts_without_real_source": database.count(
            "alerts", {"data_source": {"$ne": "Real"}},
        ),
    }
    metrics = {
        "buildings": len(buildings),
        "floors": len(floors),
        "rooms": len(rooms),
        "equipment": len(equipment),
        "connected_devices": len(connected_devices),
        "known_devices": len(known_devices),
        "inactive_devices": max(0, len(known_devices) - len(connected_devices)),
        "active_alerts": active_alerts,
        "alerts": active_alerts,
        "pending_maintenance": pending_maintenance,
        "completed_maintenance": completed_maintenance,
        "maintenance_status": (
            "Pending" if pending_maintenance
            else "Completed" if completed_maintenance
            else "No registered maintenance records"
        ),
        "data_source_status": (
            "Connected to authorized live devices"
            if connected_devices
            else "No authorized live device data"
        ),
        "last_device_communication": max(
            (
                str(sensor.get("last_seen_at") or sensor.get("updated_at"))
                for sensor in connected_sensors
                if sensor.get("last_seen_at") or sensor.get("updated_at")
            ),
            default=None,
        ),
    }
    if any((metrics["buildings"], metrics["floors"], metrics["rooms"], metrics["equipment"])):
        data_message = (
            "Counts include Admin-registered and source-verified records; "
            "simulated development records are excluded."
        )
    else:
        data_message = (
            f"No Admin-registered or source-verified infrastructure is recorded for {campus['name']}. "
            f"Demo counts shown are database-wide and are not records for this college: "
            f"{demo_records['buildings']} demo buildings, {demo_records['rooms']} demo rooms, "
            f"{demo_records['equipment']} unverified equipment records, and "
            f"{demo_records['sensors']} simulated sensors. Admins can register this college's "
            "infrastructure; those entries remain labeled Admin Registered until independently verified."
        )
    return {
        "campus_id": campus_id,
        "campus_name": campus["name"],
        "registered_building_ids": building_ids,
        "metrics": metrics,
        "calculated_at": datetime.now(timezone.utc).isoformat(),
        "data_quality_message": data_message,
        "excluded_demo_records": demo_records,
    }


def dashboard_data(selected_campus_id=None):
    building_query = {"campus_id": selected_campus_id} if selected_campus_id is not None else {}
    buildings = database.find("buildings", building_query, sort=[("name", 1)])
    campuses = {
        campus["id"]: campus
        for campus in database.find("campuses", projection={
            "id": 1, "college_entity_id": 1, "verification_status": 1,
        })
    }
    verified_buildings = [
        building for building in buildings
        if (
            building.get("verification_status") == "Verified"
            and campuses.get(building.get("campus_id"), {}).get("college_entity_id")
            and verified_location(
                building["id"],
                campuses[building["campus_id"]]["college_entity_id"],
            )
        )
    ]
    verified_building_ids = {building["id"] for building in verified_buildings}
    rooms = [
        room for room in database.find("rooms")
        if (
            room.get("verification_status") == "Verified"
            and room.get("building_id") in verified_building_ids
            and verified_location(
                room["building_id"],
                campuses[next(
                    building["campus_id"] for building in verified_buildings
                    if building["id"] == room["building_id"]
                )]["college_entity_id"],
                room["id"],
            )
        )
    ]
    buildings = verified_buildings
    authorized_sensors = [
        sensor for sensor in database.find("sensors")
        if (
            sensor.get("source") == "Real"
            and is_authorized_sensor(sensor)
            and sensor.get("building_id") in verified_building_ids
        )
    ]
    sensors = [sensor for sensor in authorized_sensors if is_fresh_sensor(sensor)]
    alerts = database.find(
        "alerts",
        {"$and": [
            {"status": {"$in": ["Open", "In Progress"]}, "data_source": "Real"},
            {"building_id": {"$in": list(verified_building_ids)}},
        ]},
        sort=[("created_at", -1)],
        limit=6,
    )
    buildings_by_id = {building["id"]: building for building in buildings}
    for building in buildings:
        building_alerts = [
            alert for alert in alerts
            if alert.get("building_id") == building["id"]
        ]
        building["health_score"] = None
        building["status"] = (
            "Critical" if any(alert.get("severity") == "Critical" for alert in building_alerts)
            else "Warning" if building_alerts
            else "Normal" if any(sensor.get("building_id") == building["id"] for sensor in sensors)
            else "Unknown"
        )
    electricity = [sensor["last_value"] for sensor in sensors if sensor["sensor_type"] == "Electricity"]
    water = [sensor["last_value"] for sensor in sensors if sensor["sensor_type"] == "Water"]
    temperatures = [sensor["last_value"] for sensor in sensors if sensor["sensor_type"] == "Temperature"]
    air_quality = [sensor["last_value"] for sensor in sensors if sensor["sensor_type"] == "Air Quality"]
    occupancy_by_room = {}
    for sensor in sensors:
        if sensor.get("sensor_type") == "Occupancy" and sensor.get("room_id") is not None:
            occupancy_by_room[sensor["room_id"]] = float(sensor["last_value"])
    occupancy = [
        occupancy_by_room[room["id"]] * 100.0 / room["capacity"]
        for room in rooms
        if room.get("capacity", 0) > 0 and room["id"] in occupancy_by_room
    ]
    device_sensors = [
        sensor for sensor in sensors
        if sensor.get("sensor_type") in {
            "Light Status", "Fan Status", "Projector Status", "AC Status",
            "Water Leak", "Power Status", "Equipment Fault",
        }
    ]
    authorized_device_sensors = [
        sensor for sensor in authorized_sensors
        if sensor.get("sensor_type") in {
            "Light Status", "Fan Status", "Projector Status", "AC Status",
            "Water Leak", "Power Status", "Equipment Fault",
        }
    ]
    source_query = _visible_alert_query(session.get("user"), session.get("role"))
    floors = database.count("floors", {
        "building_id": {"$in": list(verified_building_ids)},
        "verification_status": "Verified",
    }) if verified_building_ids else 0
    equipment = database.count("equipment", {
        "building_id": {"$in": verified_building_ids},
        "source": "Real",
        "verification_status": "Verified",
    }) if verified_building_ids else 0
    pending_maintenance = database.count(
        "facility_issues",
        {
            "building_id": {"$in": list(verified_building_ids)},
            "status": {"$in": ["Open", "In Progress"]},
        },
    ) if verified_building_ids else 0
    completed_maintenance = database.count(
        "facility_issues",
        {
            "building_id": {"$in": list(verified_building_ids)},
            "status": "Resolved",
            "verified_by": {"$type": "string", "$ne": ""},
        },
    ) if verified_building_ids else 0
    maintenance_requests = database.find(
        "maintenance_requests",
        {"building_id": {"$in": list(verified_building_ids)}},
    ) if verified_building_ids else []
    pending_maintenance += sum(
        1 for item in maintenance_requests
        if item.get("status") not in {"Closed", "Completed"}
    )
    completed_maintenance += sum(
        1 for item in maintenance_requests
        if item.get("status") in {"Closed", "Completed"}
        and item.get("completion_verified_at")
    )
    metrics = {
        "buildings": len(verified_buildings),
        "floors": floors,
        "rooms": len(rooms),
        "equipment": equipment,
        "colleges": database.count("college_directory", _bengaluru_directory_query()),
        "pending_maintenance": pending_maintenance,
        "completed_maintenance": completed_maintenance,
        "classrooms": sum(1 for room in rooms if room.get("room_type", "").lower() == "classroom"),
        "sensors": len(sensors),
        "real_sensors": len(sensors),
        "simulated_sensors": 0,
        "energy": round(sum(electricity), 1) if electricity else None,
        "water": round(sum(water), 1) if water else None,
        "temperature": round(sum(temperatures) / len(temperatures), 1) if temperatures else None,
        "occupancy": round(sum(occupancy) / len(occupancy)) if occupancy else None,
        "alerts": database.count("alerts", {"$and": [
            source_query, {"status": {"$in": ["Open", "In Progress"]}},
            {"building_id": {"$in": list(verified_building_ids)}},
        ]}),
        "critical_alerts": database.count("alerts", {"$and": [
            source_query, {"status": {"$in": ["Open", "In Progress"]}, "severity": "Critical"},
            {"building_id": {"$in": list(verified_building_ids)}},
        ]}),
        "active_problems": database.count("alerts", {"$and": [
            source_query, {"status": {"$in": ["Open", "In Progress"]}, "rule_code": {"$exists": True}, "data_source": "Real"},
            {"building_id": {"$in": list(verified_building_ids)}},
        ]}),
        "normal_equipment": None,
        "total_alerts": database.count("alerts", {"$and": [
            source_query, {"building_id": {"$in": list(verified_building_ids)}},
        ]}),
        "active_devices": len(device_sensors),
        "inactive_devices": max(
            0,
            len(authorized_device_sensors) - len(device_sensors),
        ),
        "air_quality": round(sum(air_quality) / len(air_quality)) if air_quality else None,
        "data_source_status": "Connected" if sensors else "No Live Data Available",
        "last_updated": max(
            (str(sensor.get("last_seen_at") or sensor.get("updated_at") or "") for sensor in sensors),
            default=None,
        ),
    }
    electricity_sensor_ids = [
        sensor["id"] for sensor in sensors if sensor["sensor_type"] == "Electricity"
    ]
    chart = database.aggregate("sensor_readings", [
        {"$match": {
            "sensor_id": {"$in": electricity_sensor_ids},
            "data_source": "Real",
            "sensor_type": "Electricity",
        }},
        {"$group": {
            "_id": {"$substrBytes": ["$recorded_at", 11, 2]},
            "value": {"$avg": "$value"},
        }},
        {"$project": {"_id": 0, "hour": {"$concat": ["$_id", ":00"]}, "value": {"$round": ["$value", 1]}}},
        {"$sort": {"hour": 1}},
    ]) if electricity_sensor_ids else []
    maintenance_events = database.find(
        "maintenance_events", sort=[("created_at", -1)], limit=5,
    )
    for alert in alerts:
        building = buildings_by_id.get(alert["building_id"])
        alert["building_name"] = building["name"] if building else "Unknown building"
    return {
        "metrics": metrics,
        "buildings": buildings,
        "chart": chart,
        "alerts": alerts,
        "maintenance_events": maintenance_events,
    }


def campus_summary(campus_id):
    campus = database.find_one("campuses", {"id": campus_id})
    if not campus:
        return None
    buildings = database.find("buildings", {"campus_id": campus_id}, sort=[("name", 1)])
    ids = [building["id"] for building in buildings]
    verified_buildings = [
        building for building in buildings
        if (
            building.get("verification_status") == "Verified"
            and campus.get("college_entity_id")
            and verified_location(building["id"], campus["college_entity_id"])
        )
    ]
    verified_building_ids = {building["id"] for building in verified_buildings}
    rooms = database.find("rooms", {"building_id": {"$in": ids}})
    verified_rooms = [
        room for room in rooms
        if (
            room.get("verification_status") == "Verified"
            and room.get("building_id") in verified_building_ids
            and verified_location(
                room["building_id"],
                campus["college_entity_id"],
                room["id"],
            )
        )
    ]
    verified_room_ids = {room["id"] for room in verified_rooms}
    registered_sensors = [
        item for item in database.find("sensors", {"building_id": {"$in": ids}})
        if item.get("source") == "Real" and is_authorized_sensor(item)
    ]
    live_sensors = [
        item for item in registered_sensors if is_fresh_sensor(item)
    ]
    alerts = database.count("alerts", {
        "status": {"$in": ["Open", "In Progress"]},
        "data_source": "Real",
        "building_id": {"$in": list(verified_building_ids)},
    })
    for building in buildings:
        building_sensors = [
            item for item in registered_sensors
            if item["building_id"] == building["id"]
        ]
        current_sensors = [
            item for item in live_sensors
            if item["building_id"] == building["id"]
        ]
        building_alerts = database.find("alerts", {
            "status": "Open",
            "data_source": "Real",
            "building_id": building["id"],
        })
        building["health_score"] = None
        building["status"] = (
            "Unknown" if not building_sensors
            else "Offline" if not current_sensors
            else "Critical" if any(item.get("severity") == "Critical" for item in building_alerts)
            else "Warning" if building_alerts
            else "Normal"
        )
    electricity = [item["last_value"] for item in live_sensors if item["sensor_type"] == "Electricity"]
    water = [item["last_value"] for item in live_sensors if item["sensor_type"] == "Water"]
    temperatures = [item["last_value"] for item in live_sensors if item["sensor_type"] == "Temperature"]
    humidity = [item["last_value"] for item in live_sensors if item["sensor_type"] == "Humidity"]
    rooms_by_id = {room["id"]: room for room in verified_rooms}
    occupancy = [
        float(item["last_value"]) * 100 / rooms_by_id[item["room_id"]]["capacity"]
        for item in live_sensors
        if item["sensor_type"] == "Occupancy"
        and item.get("room_id") in rooms_by_id
        and rooms_by_id[item["room_id"]].get("capacity")
    ]
    device_sensor_types = {
        "Fan Status", "Projector Status", "Light Status", "AC Status",
        "Water Leak", "Power Status", "Equipment Fault",
    }
    connected_devices = sum(
        1 for item in live_sensors
        if item.get("sensor_type") in device_sensor_types
    )
    floors = database.count("floors", {
        "building_id": {"$in": list(verified_building_ids)},
        "verification_status": "Verified",
    }) if verified_building_ids else 0
    equipment_count = database.count("equipment", {
        "building_id": {"$in": list(verified_building_ids)},
        "source": "Real",
        "verification_status": "Verified",
    }) if verified_building_ids else 0
    maintenance_requests = database.find(
        "maintenance_requests",
        {"building_id": {"$in": list(verified_building_ids)}},
    ) if verified_building_ids else []
    pending_requests = sum(
        1 for item in maintenance_requests
        if item.get("status") not in {"Closed", "Completed"}
    )
    completed_requests = sum(
        1 for item in maintenance_requests
        if item.get("status") in {"Closed", "Completed"}
        and item.get("completion_verified_at")
    )
    legacy_pending = database.count("facility_issues", {
        "building_id": {"$in": list(verified_building_ids)},
        "status": {"$in": ["Open", "In Progress"]},
    }) if verified_building_ids else 0
    legacy_completed = database.count("facility_issues", {
        "building_id": {"$in": list(verified_building_ids)},
        "status": "Resolved",
        "verified_by": {"$type": "string", "$ne": ""},
    }) if verified_building_ids else 0
    latest_sensor_update = max(
        (str(item.get("last_seen_at") or item.get("updated_at") or "") for item in live_sensors),
        default=None,
    )
    metrics = {
        "buildings": len(verified_buildings),
        "rooms": len(verified_rooms),
        "floors": floors,
        "equipment": equipment_count,
        "connected_devices": connected_devices,
        "classrooms": sum(
            1 for room in verified_rooms
            if room.get("room_type", "").lower() == "classroom"
        ),
        "sensors": len(live_sensors),
        "occupancy": round(sum(occupancy) / len(occupancy)) if occupancy else None,
        "energy": round(sum(electricity), 1) if electricity else None,
        "water": round(sum(water), 1) if water else None,
        "temperature": round(sum(temperatures) / len(temperatures), 1) if temperatures else None,
        "humidity": round(sum(humidity) / len(humidity), 1) if humidity else None,
        "alerts": alerts,
        "pending_maintenance": pending_requests + legacy_pending,
        "completed_maintenance": completed_requests + legacy_completed,
        "maintenance_status": (
            "Pending" if pending_requests + legacy_pending
            else "Completed" if completed_requests + legacy_completed
            else "No verified maintenance records"
        ),
        "data_source_status": (
            "Connected" if live_sensors else "LIVE DATA SOURCE NOT CONNECTED"
        ),
        "last_updated": latest_sensor_update,
    }
    return {
        "campus": campus,
        "buildings": buildings,
        "verified_building_ids": sorted(verified_building_ids),
        "verified_room_ids": sorted(verified_room_ids),
        "metrics": metrics,
    }


def _demo_campus_twin_data(summary):
    campus_id = summary["campus"]["id"]
    buildings = database.find(
        "buildings", {"campus_id": campus_id}, sort=[("name", 1)],
    )
    building_ids = [building["id"] for building in buildings]
    rooms = database.find("rooms", {"campus_id": campus_id}, sort=[("name", 1)])
    sensors = database.find("sensors", {
        "campus_id": campus_id,
        "source": "Simulated",
        "data_classification": "simulated_demo",
    })
    alerts = database.find("alerts", {
        "campus_id": campus_id,
        "data_source": DEMO_DATA_SOURCE,
        "status": {"$in": ["Open", "In Progress"]},
    })
    sensors_by_building = {}
    sensors_by_room = {}
    rooms_by_building = {}
    alerts_by_building = {}
    alerts_by_room = {}
    for sensor in sensors:
        sensors_by_building.setdefault(sensor["building_id"], []).append(sensor)
        if sensor.get("room_id") is not None:
            sensors_by_room.setdefault(sensor["room_id"], []).append(sensor)
    for room in rooms:
        rooms_by_building.setdefault(room["building_id"], []).append(room)
    for alert in alerts:
        alerts_by_building.setdefault(alert["building_id"], []).append(alert)
        if alert.get("room_id") is not None:
            alerts_by_room.setdefault(alert["room_id"], []).append(alert)

    for building in buildings:
        building_rooms = rooms_by_building.get(building["id"], [])
        building_sensors = sensors_by_building.get(building["id"], [])
        readings_by_type = {}
        for sensor in building_sensors:
            if sensor.get("last_value") is not None:
                readings_by_type.setdefault(sensor["sensor_type"], []).append(sensor["last_value"])
        occupancy = [
            room.get("occupancy")
            for room in building_rooms
            if isinstance(room.get("occupancy"), (int, float))
        ]
        room_details = []
        for room in building_rooms:
            room_sensors = sensors_by_room.get(room["id"], [])
            room_readings = {}
            for sensor in room_sensors:
                if sensor.get("last_value") is not None:
                    room_readings.setdefault(sensor["sensor_type"], []).append(sensor["last_value"])
            room_alerts = alerts_by_room.get(room["id"], [])
            room_details.append({
                "id": room["id"],
                "name": room["name"],
                "room_type": room.get("room_type", "Facility"),
                "verification_status": "Demo only",
                "occupancy": round(room["occupancy"]) if isinstance(room.get("occupancy"), (int, float)) else None,
                "capacity": room.get("capacity"),
                **_optional_infrastructure_response_fields(room, ("type", "sources", "confidence")),
                "fans_on": None,
                "lights_on": None,
                "projector_on": None,
                "ac_on": None,
                "temperature": round(sum(room_readings.get("Temperature", [])) / len(room_readings["Temperature"]), 1) if room_readings.get("Temperature") else None,
                "humidity": round(sum(room_readings.get("Humidity", [])) / len(room_readings["Humidity"]), 1) if room_readings.get("Humidity") else None,
                "water_usage": round(sum(room_readings.get("Water", [])), 1) if room_readings.get("Water") else None,
                "electricity": round(sum(room_readings.get("Electricity", [])), 1) if room_readings.get("Electricity") else None,
                "status": "Critical" if any(item.get("severity") == "Critical" for item in room_alerts) else "Warning" if room_alerts else "Normal" if any(is_fresh_sensor(item) for item in room_sensors) else "Unknown",
                "active_alerts": len(room_alerts),
                "sensor_count": len(room_sensors),
                "online_sensors": sum(1 for item in room_sensors if is_fresh_sensor(item)),
                "data_sources": [DEMO_DATA_SOURCE] if room_sensors else [],
                "reading_sources": {sensor_type: DEMO_DATA_SOURCE for sensor_type in room_readings},
                "updated_at": max((item.get("updated_at", "") for item in room_sensors), default=None),
                "data_source": DEMO_DATA_SOURCE if room_sensors else "Unavailable Data",
            })
        building_alerts = alerts_by_building.get(building["id"], [])
        building.update({
            "verification_status": "Demo only",
            "health_score": None,
            "status": "Critical" if any(item.get("severity") == "Critical" for item in building_alerts) else "Warning" if building_alerts else "Normal" if any(is_fresh_sensor(item) for item in building_sensors) else "Offline" if building_sensors else "Unknown",
            "floors": database.count("floors", {"building_id": building["id"]}),
            "classrooms": sum(1 for room in building_rooms if room.get("room_type", "").casefold() == "classroom"),
            "classroom_details": [item for item in room_details if item["room_type"].casefold() == "classroom"],
            "rooms": room_details,
            "active_alerts": len(building_alerts),
            "data_sources": [DEMO_DATA_SOURCE],
            "reading_sources": {key: DEMO_DATA_SOURCE for key in readings_by_type},
            "occupancy": round(sum(occupancy)) if occupancy else None,
            "occupancy_percent": round(sum(occupancy) * 100 / sum(room.get("capacity", 0) for room in building_rooms)) if occupancy and sum(room.get("capacity", 0) for room in building_rooms) else None,
            "capacity": sum(room.get("capacity", 0) for room in building_rooms),
            "temperature": round(sum(readings_by_type.get("Temperature", [])) / len(readings_by_type["Temperature"]), 1) if readings_by_type.get("Temperature") else None,
            "humidity": round(sum(readings_by_type.get("Humidity", [])) / len(readings_by_type["Humidity"]), 1) if readings_by_type.get("Humidity") else None,
            "air_quality": round(sum(readings_by_type.get("Air Quality", [])) / len(readings_by_type["Air Quality"]), 1) if readings_by_type.get("Air Quality") else None,
            "electricity": round(sum(readings_by_type.get("Electricity", [])), 1) if readings_by_type.get("Electricity") else None,
            "water": round(sum(readings_by_type.get("Water", [])), 1) if readings_by_type.get("Water") else None,
            "sensor_count": len(building_sensors),
            "online_sensors": sum(1 for item in building_sensors if is_fresh_sensor(item)),
            "updated_at": max((item.get("updated_at", "") for item in building_sensors), default=None),
            "data_source": DEMO_DATA_SOURCE if building_sensors else "DEMO / SIMULATED · awaiting first simulator tick",
        })
    summary["buildings"] = buildings
    summary["data_source_status"] = DEMO_DATA_SOURCE
    return summary


def campus_twin_data(campus_id):
    summary = campus_summary(campus_id)
    if not summary:
        return None
    if summary["campus"].get("demo_seed_key") == DEMO_CAMPUS_SEED_KEY:
        return _demo_campus_twin_data(summary)

    verified_building_ids = set(summary["verified_building_ids"])
    buildings = [
        building for building in summary["buildings"]
        if building["id"] in verified_building_ids
    ]

    building_ids = [building["id"] for building in buildings]
    registered_sensors = [
        item for item in database.find("sensors", {"building_id": {"$in": building_ids}})
        if item.get("source") == "Real" and is_authorized_sensor(item)
    ]
    sensors = [item for item in registered_sensors if is_fresh_sensor(item)]
    verified_room_ids = set(summary["verified_room_ids"])

    rooms = [
        room for room in database.find(
            "rooms", {"building_id": {"$in": building_ids}}
        )
        if room["id"] in verified_room_ids
    ]
    sensors_by_building = {}
    sensors_by_room = {}
    rooms_by_building = {}
    alerts_by_building = {}
    alerts_by_room = {}
    active_alerts = database.find(
        "alerts",
        {
            "building_id": {"$in": building_ids},
            "status": "Open",
            "data_source": "Real",
        },
    )
    for alert in active_alerts:
        alerts_by_building.setdefault(alert["building_id"], []).append(alert)
        if alert.get("room_id") is not None:
            alerts_by_room.setdefault(alert["room_id"], []).append(alert)
    for sensor in sensors:
        sensors_by_building.setdefault(sensor["building_id"], []).append(sensor)
        if sensor.get("room_id") is not None:
            sensors_by_room.setdefault(sensor["room_id"], []).append(sensor)
    for room in rooms:
        rooms_by_building.setdefault(room["building_id"], []).append(room)

    threshold_config = RULE_CONFIG["thresholds"]
    threshold_keys = {
        "Temperature": "temperature_c",
        "Humidity": "humidity_percent",
        "Air Quality": "air_quality_aqi",
        "CO2": "co2_ppm",
        "Electricity": "electricity_kwh",
        "Water": "water_usage_liters",
    }
    for building in buildings:
        building_sensors = sensors_by_building.get(building["id"], [])
        registered_building_sensors = [
            item for item in registered_sensors
            if item["building_id"] == building["id"]
        ]
        building_rooms = rooms_by_building.get(building["id"], [])
        by_type = {}
        for sensor in building_sensors:
            by_type.setdefault(sensor["sensor_type"], []).append(sensor)
        selected_readings = {}
        reading_sources = {}
        readings = {}
        for sensor_type, values in by_type.items():
            selected = values
            selected_readings[sensor_type] = selected
            reading_sources[sensor_type] = "Authorized IoT Sensor Data"
            readings[sensor_type] = (
                round(sum(item["last_value"] for item in selected), 1)
                if sensor_type in {"Electricity", "Water", "Occupancy"}
                else round(sum(item["last_value"] for item in selected) / len(selected), 1)
            )
        exceeded = []
        for sensor_type, threshold_key in threshold_keys.items():
            values = [item["last_value"] for item in by_type.get(sensor_type, [])]
            limits = threshold_config[threshold_key]
            if values and max(values) >= limits["critical"]:
                exceeded.append("Critical")
            elif values and max(values) >= limits["warning"]:
                exceeded.append("Warning")
        status = (
            "Unknown" if not registered_building_sensors
            else "Offline" if not building_sensors
            else "Critical" if "Critical" in exceeded or (
                building["health_score"] is not None and building["health_score"] < 55
            )
            else "Warning" if "Warning" in exceeded or (
                building["health_score"] is not None and building["health_score"] < 76
            )
            else "Normal"
        )
        verified_rooms = [
            room for room in building_rooms
            if room["id"] in summary["verified_room_ids"]
        ]
        capacity = sum(room.get("capacity", 0) for room in verified_rooms)
        measured_occupancy = [
            sum(item["last_value"] for item in sensors_by_room.get(room["id"], [])
                if item.get("sensor_type") == "Occupancy")
            for room in verified_rooms
            if any(
                item.get("sensor_type") == "Occupancy"
                for item in sensors_by_room.get(room["id"], [])
            )
        ]
        occupancy = sum(measured_occupancy) if measured_occupancy else None
        room_details = []
        for room in building_rooms:
            room_sensors = sensors_by_room.get(room["id"], [])
            room_readings = {}
            for sensor in room_sensors:
                room_readings.setdefault(sensor["sensor_type"], []).append(sensor)
            room_sources_by_type = {
                sensor_type: "Authorized IoT Sensor Data"
                for sensor_type in room_readings
            }
            room_alerts = alerts_by_room.get(room["id"], [])
            active_severity = (
                "Critical" if any(item.get("severity") == "Critical" for item in room_alerts)
                else "Warning" if room_alerts
                else "Normal" if room_sensors
                else "Unknown"
            )
            room_sources = ["Authorized IoT Sensor Data"] if room_sensors else []
            room_verified = room["id"] in summary["verified_room_ids"]
            occupancy_values = room_readings.get("Occupancy", [])
            occupancy_value = (
                round(sum(item["last_value"] for item in occupancy_values))
                if occupancy_values else None
            )
            device_statuses = {
                "fans_on": "Fan Status",
                "lights_on": "Light Status",
                "projector_on": "Projector Status",
                "ac_on": "AC Status",
            }
            room_details.append({
                "id": room["id"],
                "name": room["name"],
                "room_type": room.get("room_type", "Facility"),
                "verification_status": "Verified" if room_verified else "Unverified",
                "occupancy": occupancy_value,
                "capacity": room.get("capacity") if room_verified else None,
                **_optional_infrastructure_response_fields(room, ("type", "sources", "confidence")),
                **{
                    field: (
                        bool(next(
                            item["last_value"] for item in room_readings[sensor_type]
                            if item.get("sensor_type") == sensor_type
                        ) >= 0.5)
                        if any(
                            item.get("sensor_type") == sensor_type
                            for item in room_sensors
                        ) and sensor_type in room_readings
                        else None
                    )
                    for field, sensor_type in device_statuses.items()
                },
                "temperature": round(
                    sum(item["last_value"] for item in room_readings.get("Temperature", []))
                    / len(room_readings["Temperature"]), 1,
                ) if room_readings.get("Temperature") else None,
                "humidity": round(
                    sum(item["last_value"] for item in room_readings.get("Humidity", []))
                    / len(room_readings["Humidity"]), 1,
                ) if room_readings.get("Humidity") else None,
                "water_usage": round(
                    sum(item["last_value"] for item in room_readings.get("Water", [])), 1,
                ) if room_readings.get("Water") else None,
                "electricity": round(
                    sum(item["last_value"] for item in room_readings.get("Electricity", [])), 1,
                ) if room_readings.get("Electricity") else None,
                "status": active_severity,
                "active_alerts": len(room_alerts),
                "sensor_count": len(room_sensors),
                "online_sensors": sum(1 for item in room_sensors if item.get("status") == "Online"),
                "data_sources": room_sources,
                "reading_sources": room_sources_by_type,
                "updated_at": max(
                    (item.get("updated_at", "") for item in room_sensors),
                    default=None,
                ),
                "data_source": room_sources[0] if room_sources else "Unavailable Data",
            })
        building_alerts = alerts_by_building.get(building["id"], [])
        if any(item.get("severity") == "Critical" for item in building_alerts):
            status = "Critical"
        elif building_alerts and status == "Normal":
            status = "Warning"
        sources = ["Authorized IoT Sensor Data"] if registered_building_sensors else []
        classroom_details = [
            room for room in room_details
            if room["room_type"].lower() == "classroom"
            and room["verification_status"] == "Verified"
        ]
        building.update({
            "status": status,
            "classrooms": sum(
                1 for room in verified_rooms
                if "classroom" in room.get("room_type", "").lower()
            ),
            "classroom_details": classroom_details,
            "rooms": room_details,
            "active_alerts": len(building_alerts),
            "data_sources": sources,
            "reading_sources": reading_sources,
            "occupancy": round(occupancy) if occupancy is not None else None,
            "occupancy_percent": (
                round(occupancy * 100 / capacity)
                if occupancy is not None and capacity else None
            ),
            "temperature": readings.get("Temperature"),
            "humidity": readings.get("Humidity"),
            "air_quality": readings.get("Air Quality"),
            "electricity": readings.get("Electricity"),
            "water": readings.get("Water"),
            "sensor_count": len(registered_building_sensors),
            "online_sensors": sum(
                1 for item in building_sensors if item.get("status") == "Online"
            ),
            "updated_at": max(
                (item.get("updated_at", "") for item in building_sensors),
                default=None,
            ),
            "data_source": sources[0] if sources else "Unavailable Data",
        })
    summary["buildings"] = buildings
    summary["data_source_status"] = summary["metrics"]["data_source_status"]
    return summary


def admin_campus_twin_data(campus_id):
    """Administrator preview of registered facts; public twin filters stay unchanged."""
    if not _admin_management_campus(campus_id):
        return None
    demo = _demo_campus()
    if demo and demo.get("id") == campus_id and demo.get("demo_seed_key") == DEMO_CAMPUS_SEED_KEY:
        return campus_twin_data(campus_id)

    inventory = _admin_registered_infrastructure(campus_id)
    campus = inventory["campus"]
    if not campus:
        return None
    verified_snapshot = campus_twin_data(campus_id) or {}
    verified_by_id = {
        item["id"]: item for item in verified_snapshot.get("buildings", [])
    }
    floors_by_building = {}
    rooms_by_building = {}
    equipment_by_building = {}
    for floor in inventory["floors"]:
        floors_by_building.setdefault(floor["building_id"], []).append(floor)
    for room in inventory["rooms"]:
        rooms_by_building.setdefault(room["building_id"], []).append(room)
    for item in inventory["equipment"]:
        equipment_by_building.setdefault(item["building_id"], []).append(item)

    buildings = []
    for index, source in enumerate(inventory["buildings"]):
        building = dict(verified_by_id.get(source["id"], source))
        floors = floors_by_building.get(source["id"], [])
        rooms = rooms_by_building.get(source["id"], [])
        equipment = equipment_by_building.get(source["id"], [])
        building.update({
            "campus_id": campus_id,
            "verification_status": source.get("verification_status", "Admin Registered"),
            "data_classification": source.get("data_classification", "admin_registered"),
            "registration_status": _infrastructure_registration_status(
                source, floors, rooms, equipment,
            ),
            "floor_records": floors,
            "floor_names": [
                floor.get("name") or "Information Pending" for floor in floors
            ],
            "floors": len(floors),
            "room_count": len(rooms),
            "equipment_count": len(equipment),
            "rooms_status": "Registered" if rooms else "Not Registered",
            "equipment_status": "Registered" if equipment else "Not Registered",
            "rooms": rooms,
            "equipment": equipment,
        })
        # Grid positions are only a layout aid where no source-backed map position exists.
        building.setdefault("map_x", 18 + (index % 5) * 16)
        building.setdefault("map_y", 28 + (index // 5) * 38)
        if source.get("verification_status") != "Verified":
            building.update({
                "status": "Unknown",
                "health_score": None,
                "occupancy": None,
                "temperature": None,
                "humidity": None,
                "electricity": None,
                "water": None,
                "air_quality": None,
                "online_sensors": 0,
                "sensor_count": 0,
                "data_source": "LIVE DATA SOURCE NOT CONNECTED",
                "classrooms": None,
                "classroom_details": [],
            })
        buildings.append(building)
    return {
        "campus": campus,
        "buildings": buildings,
        "metrics": {
            "buildings": len(buildings),
            "floors": len(inventory["floors"]),
            "rooms": len(inventory["rooms"]),
            "equipment": len(inventory["equipment"]),
            "sensors": verified_snapshot.get("metrics", {}).get("sensors", 0),
            "alerts": verified_snapshot.get("metrics", {}).get("alerts", 0),
            "occupancy": verified_snapshot.get("metrics", {}).get("occupancy"),
            "energy": verified_snapshot.get("metrics", {}).get("energy"),
            "water": verified_snapshot.get("metrics", {}).get("water"),
            "data_source_status": verified_snapshot.get(
                "metrics", {},
            ).get("data_source_status", "LIVE DATA SOURCE NOT CONNECTED"),
        },
        "data_source_status": verified_snapshot.get(
            "data_source_status", "LIVE DATA SOURCE NOT CONNECTED",
        ),
        "registration_view": True,
        "layout_note": "Building positions are illustrative because verified map coordinates are unavailable.",
    }


def _alerts_with_details(alerts):
    building_ids = {item["building_id"] for item in alerts if item.get("building_id") is not None}
    room_ids = {item["room_id"] for item in alerts if item.get("room_id") is not None}
    sensor_ids = {item["sensor_id"] for item in alerts if item.get("sensor_id") is not None}
    buildings = {
        item["id"]: item["name"]
        for item in database.find("buildings", {"id": {"$in": list(building_ids)}})
    }
    sensors = {
        item["id"]: item["sensor_type"]
        for item in database.find("sensors", {"id": {"$in": list(sensor_ids)}})
    }
    rooms = {
        item["id"]: item["name"]
        for item in database.find("rooms", {"id": {"$in": list(room_ids)}})
    }
    for alert in alerts:
        alert["building_name"] = buildings.get(alert.get("building_id"), "Campus-wide")
        alert["room_name"] = alert.get("room_name") or rooms.get(alert.get("room_id"))
        if alert.get("sensor_id") is not None:
            alert["sensor_type"] = sensors.get(alert["sensor_id"])
    return alerts


@app.route("/")
def index():
    return redirect(url_for("dashboard"))


@app.route("/login", methods=["GET", "POST"])
def login():
    error = None
    if request.method == "POST":
        submitted_username = (request.form.get("username") or "").strip()
        user = database.find_one("users", {"username": submitted_username})
        if not user:
            user = database.find_one(
                "users",
                {"username": {"$regex": f"^{re.escape(submitted_username)}$", "$options": "i"}},
            )
        if (
            user
            and user.get("status", "Active") == "Active"
            and user.get("role") != "Student"
            and user.get("password_hash")
            and check_password_hash(user["password_hash"], request.form.get("password", ""))
        ):
            role = user.get("role") or "Administrator"
            session["user"] = user["username"]
            session["role"] = role
            session["display_name"] = (
                user.get("display_name")
                or ("Campus Administrator" if role == "Administrator" else user.get("name") or user["username"])
            )
            return redirect(url_for("dashboard"))
        error = "Invalid username or password."
    return render_template("login.html", error=error)


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


@app.route("/dashboard")
@login_required
def dashboard():
    role = session.get("role")
    if role == "Student":
        abort(403, description="Student accounts and dashboard access are disabled.")
    if role == "Faculty":
        academic_dashboard = academic_service.faculty_dashboard(session["user"])
        if not academic_dashboard:
            abort(403, description="A faculty profile has not been linked to this account.")
        return render_template(
            "faculty_dashboard.html",
            page="Faculty Dashboard",
            greeting=_dashboard_greeting(
                role,
                user_name=academic_dashboard["profile"]["name"],
            ),
            academic_dashboard=academic_dashboard,
            notifications=_visible_alerts(session["user"], role, 8),
        )

    requested_campus_id = request.args.get("campus_id", type=int)
    if requested_campus_id is not None:
        selected_campus = database.find_one(
            "campuses",
            {"$and": [
                {"id": requested_campus_id},
                _bengaluru_college_query(),
            ]},
            {"id": 1},
        )
        if not selected_campus:
            abort(404)
        session["campus_id"] = requested_campus_id
    campus_id = _default_bengaluru_campus_id()
    if campus_id is not None:
        session["campus_id"] = campus_id
    data = dashboard_data(campus_id)
    summary = campus_summary(campus_id) if campus_id is not None else None
    dashboard_statistics = campus_dashboard_metrics(campus_id) if campus_id is not None else None
    if summary:
        data["metrics"].update({
            "buildings": dashboard_statistics["metrics"]["buildings"],
            "floors": dashboard_statistics["metrics"]["floors"],
            "rooms": dashboard_statistics["metrics"]["rooms"],
            "equipment": dashboard_statistics["metrics"]["equipment"],
            "active_devices": dashboard_statistics["metrics"]["connected_devices"],
            "pending_maintenance": dashboard_statistics["metrics"]["pending_maintenance"],
            "completed_maintenance": dashboard_statistics["metrics"]["completed_maintenance"],
            "alerts": dashboard_statistics["metrics"]["active_alerts"],
        })
    campuses = _bengaluru_colleges()
    data["metrics"]["colleges"] = database.count(
        "college_directory", _bengaluru_directory_query(),
    )
    visible_query = _visible_alert_query(session["user"], session.get("role"))
    data["notifications"] = _visible_alerts(session["user"], session.get("role"), 8)
    if session.get("role") == "Faculty":
        data["faculty_issues"] = database.find(
            "maintenance_requests",
            {"assigned_to": session["user"]},
            sort=[("created_at", -1)],
            limit=10,
        )
        data["metrics"]["pending_maintenance"] = len(database.find("maintenance_requests", {
                "assigned_to": session["user"],
                "status": {"$nin": ["Closed", "Completed"]},
            }))
        for issue in data["faculty_issues"]:
            issue["category"] = issue.get("category") or issue.get("title") or "Maintenance"
    else:
        data["faculty_issues"] = database.find(
            "facility_issues",
            sort=[("created_at", -1)],
            limit=10,
        )
    building_names = {
        building["id"]: building["name"]
        for building in database.find("buildings")
    }
    for issue in data["faculty_issues"]:
        issue["building_name"] = building_names.get(issue.get("building_id"), "Campus")
        issue["room_name"] = (
            database.find_one("rooms", {"id": issue.get("room_id")}, {"name": 1}) or {}
        ).get("name", "—")
    registered_ids = dashboard_statistics["registered_building_ids"] if dashboard_statistics else []
    campus_alert_query = {
        "building_id": {"$in": registered_ids},
        "data_source": "Real",
    }
    data["metrics"]["alerts"] = dashboard_statistics["metrics"]["active_alerts"] if dashboard_statistics else 0
    data["metrics"]["critical_alerts"] = database.count(
        "alerts", {"$and": [visible_query, {"status": {"$in": ["Open", "In Progress"]}, "severity": "Critical"}, campus_alert_query]},
    )
    data["metrics"]["total_alerts"] = database.count(
        "alerts", {"$and": [visible_query, campus_alert_query]},
    )
    data["metrics"]["active_problems"] = database.count(
        "alerts",
        {"$and": [visible_query, {"status": {"$in": ["Open", "In Progress"]}, "rule_code": {"$exists": True}}, campus_alert_query]},
    )
    return render_template(
        "dashboard.html",
        page="Dashboard",
        greeting=_dashboard_greeting(
            session.get("role"),
            user_name=session.get("display_name") or session.get("user"),
        ),
        campus_id=campus_id,
        campuses=campuses,
        dashboard_statistics=dashboard_statistics,
        **data,
    )


def _dashboard_greeting(role, hour=None, user_name=None):
    hour = datetime.now().hour if hour is None else hour
    if 5 <= hour < 12:
        time_greeting = "Good Morning"
    elif 12 <= hour < 17:
        time_greeting = "Good Afternoon"
    elif 17 <= hour < 21:
        time_greeting = "Good Evening"
    else:
        time_greeting = "Good Night"

    role_name = {
        "Administrator": "Admin",
        "Faculty": "Faculty",
        "Maintenance Staff": "Maintenance",
        "Security Staff": "Security",
    }.get(role, "Campus User")
    name = (user_name or "").strip()
    return f"{time_greeting}, {name} ({role_name})!" if name else f"{time_greeting}, {role_name}!"


@app.route("/campus-map")
@app.route("/buildings")
@login_required
def campus_map():
    campuses = database.find("campuses", sort=[("name", 1)])
    selected_id = session.get("campus_id", _default_bengaluru_campus_id())
    selected = None
    if selected_id:
        selected = (
            admin_campus_twin_data(selected_id)
            if session.get("role") == "Administrator" else None
        ) or campus_twin_data(selected_id)
    return render_template("campus_map.html", page="Campus map", campuses=campuses, selected=selected, **dashboard_data())


@app.get("/admin/campus-model")
@admin_required
def admin_campus_model():
    campus = _demo_campus()
    if not campus:
        abort(503, description="The isolated demo campus has not been seeded.")
    campuses = database.find("campuses", sort=[("name", 1)])
    selected = campus_twin_data(campus["id"])
    return render_template(
        "campus_map.html",
        page="Campus 3D Model",
        campuses=campuses,
        selected=selected,
        **dashboard_data(),
    )


@app.get("/colleges")
@login_required
def explore_colleges():
    return render_template(
        "bengaluru_colleges.html",
        page="Bengaluru Colleges",
        is_admin=session.get("role") == "Administrator",
    )


@app.get("/api/colleges/search")
@login_required
def college_search_api():
    query = (request.args.get("q") or "").strip()
    if len(query) > 160:
        return jsonify({"error": "Search must be 160 characters or fewer."}), 400
    try:
        colleges = search_colleges(query)
    except CollegeDirectoryError as error:
        return jsonify({"error": str(error)}), 503
    return jsonify({
        "results": colleges,
        "source": "Wikidata secondary directory; institution details are not independently verified.",
    })


@app.get("/colleges/entity/<entity_id>")
@login_required
def college_detail(entity_id):
    try:
        college = get_college(entity_id)
    except CollegeDirectoryError as error:
        return render_template(
            "college_detail.html",
            page="College details",
            college={"name": "College directory unavailable", "entity_id": entity_id},
            directory_error=str(error),
            verified_buildings=[],
            live_sensor_count=0,
        ), 503
    if not college:
        abort(404)
    # A directory match is not evidence that the infrastructure belongs to this institution.
    # Until an explicitly verified college integration exists, do not attach the demo twin.
    return render_template(
        "college_detail.html",
        page="College details",
        college=college,
        directory_error=None,
        verified_buildings=[],
        live_sensor_count=0,
    )


@app.route("/building/<int:building_id>")
@login_required
def building_detail(building_id):
    building = database.find_one("buildings", {"id": building_id})
    if not building:
        abort(404)
    campus = database.find_one("campuses", {"id": building.get("campus_id")})
    verified = bool(
        campus
        and campus.get("college_entity_id")
        and building.get("verification_status") == "Verified"
        and verified_location(building_id, campus["college_entity_id"])
    )
    admin_registered = bool(
        session.get("role") == "Administrator"
        and building.get("data_classification") != "simulated_demo"
        and building.get("verification_status") != "Verified"
        and _admin_management_campus(building.get("campus_id"))
    )
    registered_inventory = (
        _admin_registered_infrastructure(building["campus_id"])
        if admin_registered else None
    )
    if admin_registered and not any(
        item["id"] == building_id for item in registered_inventory["buildings"]
    ):
        abort(404)
    sensors = [
        sensor for sensor in database.find(
            "sensors", {"building_id": building_id}, sort=[("sensor_type", 1)],
        )
        if (
            sensor.get("source") == "Real"
            and is_authorized_sensor(sensor)
            and is_fresh_sensor(sensor)
        )
    ] if verified else []
    floors = [
        item for item in (registered_inventory["floors"] if admin_registered else database.find(
            "floors", {"building_id": building_id}, sort=[("floor_number", 1)],
        ))
        if item.get("building_id") == building_id
        and (
            admin_registered
            or (verified and item.get("verification_status") == "Verified")
        )
    ]
    rooms = [
        room for room in (
            registered_inventory["rooms"] if admin_registered
            else database.find("rooms", {"building_id": building_id})
        )
        if (
            room.get("building_id") == building_id
            and (
                admin_registered
                or (
                    verified
                    and room.get("verification_status") == "Verified"
                    and verified_location(building_id, campus["college_entity_id"], room["id"])
                )
            )
        )
    ]
    equipment = [
        item for item in (
            registered_inventory["equipment"] if admin_registered
            else database.find("equipment", {"building_id": building_id})
        )
        if item.get("building_id") == building_id
        and (
            admin_registered
            or (verified and item.get("verification_status") == "Verified")
        )
    ]
    for room in rooms:
        room_sensors = [
            sensor for sensor in database.find("sensors", {
                "building_id": building_id,
                "room_id": room["id"],
                "source": "Real",
            })
            if is_authorized_sensor(sensor) and is_fresh_sensor(sensor)
        ] if verified else []
        readings = {sensor["sensor_type"]: sensor for sensor in room_sensors}
        room["sensor_count"] = len(room_sensors)
        room["data_source_status"] = (
            "Connected" if room_sensors else "LIVE DATA SOURCE NOT CONNECTED"
        )
        room["occupancy"] = (
            round(float(readings["Occupancy"]["last_value"]))
            if "Occupancy" in readings else None
        )
        room["device_states"] = {
            label: (
                "ON" if float(readings[sensor_type]["last_value"]) >= 0.5 else "OFF"
            ) if sensor_type in readings else "Unknown"
            for label, sensor_type in (
                ("Lights", "Light Status"),
                ("Fan", "Fan Status"),
                ("Projector", "Projector Status"),
                ("AC", "AC Status"),
            )
        }
    building["registration_status"] = _infrastructure_registration_status(
        building, floors, rooms, equipment,
    )
    building["status"] = "Connected" if sensors else "LIVE DATA SOURCE NOT CONNECTED"
    return render_template(
        "building.html",
        page=building["name"],
        building=building,
        campus=campus,
        floors=floors,
        sensors=sensors,
        rooms=rooms,
        equipment=equipment,
        verified=verified,
        admin_registered=admin_registered,
        data_source_status=(
            "Connected" if sensors else "LIVE DATA SOURCE NOT CONNECTED"
        ),
    )


@app.route("/classrooms")
@login_required
def classrooms():
    buildings = {
        building["id"]: building
        for building in database.find("buildings", sort=[("name", 1)])
    }
    campuses = {
        campus["id"]: campus
        for campus in database.find("campuses", projection={
            "id": 1, "college_entity_id": 1,
        })
    }
    verified_rooms = []
    for room in database.find("rooms", sort=[("name", 1)]):
        building = buildings.get(room.get("building_id"))
        campus = campuses.get(building.get("campus_id")) if building else None
        if not (
            room.get("verification_status") == "Verified"
            and building
            and campus
            and campus.get("college_entity_id")
            and verified_location(
                building["id"], campus["college_entity_id"], room["id"],
            )
        ):
            continue
        sensors = [
            sensor for sensor in database.find("sensors", {
                "room_id": room["id"], "source": "Real",
            })
            if is_authorized_sensor(sensor) and is_fresh_sensor(sensor)
        ]
        readings = {sensor.get("sensor_type"): sensor for sensor in sensors}
        occupancy_sensor = readings.get("Occupancy")
        occupancy = (
            round(float(occupancy_sensor["last_value"]))
            if occupancy_sensor else None
        )
        capacity = room.get("capacity")
        room.update({
            "building_name": building["name"],
            "occupancy": occupancy,
            "capacity": capacity,
            "occupancy_percent": (
                round(occupancy * 100 / capacity)
                if occupancy is not None and capacity else None
            ),
            "lights_on": (
                bool(readings["Light Status"]["last_value"] >= 0.5)
                if "Light Status" in readings else None
            ),
            "fans_on": (
                bool(readings["Fan Status"]["last_value"] >= 0.5)
                if "Fan Status" in readings else None
            ),
            "projector_on": (
                bool(readings["Projector Status"]["last_value"] >= 0.5)
                if "Projector Status" in readings else None
            ),
            "ac_on": (
                bool(readings["AC Status"]["last_value"] >= 0.5)
                if "AC Status" in readings else None
            ),
            "availability": (
                "Unknown" if occupancy is None or not capacity
                else "Full" if occupancy >= capacity
                else "Available"
            ),
            "data_source_status": "Connected" if sensors else "LIVE DATA SOURCE NOT CONNECTED",
        })
        verified_rooms.append(room)
    return render_template(
        "classrooms.html",
        page="Smart classrooms",
        rooms=verified_rooms,
        data_source_status=(
            "Connected" if any(room["data_source_status"] == "Connected" for room in verified_rooms)
            else "LIVE DATA SOURCE NOT CONNECTED"
        ),
    )


MAINTENANCE_STATUSES = {"New", "Pending", "Assigned", "In Progress", "Resolved", "Closed"}
MAINTENANCE_PRIORITIES = {"Low", "Medium", "High", "Critical"}
MAINTENANCE_EVIDENCE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".pdf"}


def _record_maintenance_event(maintenance_request, event_type, actor, old_value=None, new_value=None, note=None):
    database.insert("maintenance_events", {
        "maintenance_request_id": maintenance_request["id"],
        "campus_id": maintenance_request.get("campus_id"),
        "building_id": maintenance_request.get("building_id"),
        "room_id": maintenance_request.get("room_id"),
        "event_type": event_type,
        "old_value": old_value,
        "new_value": new_value,
        "actor": actor,
        "note": note,
        "created_at": datetime.now(timezone.utc).isoformat(),
    })


def _maintenance_requests_for_user():
    role = session.get("role")
    if role == "Administrator":
        query = {}
    elif role == "Faculty":
        query = {"$or": [
            {"assigned_to": session["user"]},
            {"reported_by": session["user"]},
        ]}
    else:
        query = {"reported_by": session["user"]}
    return database.find("maintenance_requests", query, sort=[("created_at", -1)])


def _apply_maintenance_update(maintenance_request, payload, username, role):
    now = datetime.utcnow().isoformat()
    updates = {"updated_at": now}
    events = []
    note = str(payload.get("remarks") or payload.get("verification_note") or "").strip()
    if len(note) > 1000:
        return None, ("Remarks must be 1000 characters or fewer.", 400)
    if role == "Administrator":
        assigned_to = payload.get("assigned_to")
        if assigned_to is not None and str(assigned_to).strip():
            assigned_to = str(assigned_to).strip()
            assignee = database.find_one("users", {"username": assigned_to})
            if not assignee or assignee.get("role") != "Faculty":
                return None, ("Choose a valid Faculty account.", 400)
            if maintenance_request.get("assigned_to") != assigned_to:
                updates.update({
                    "assigned_to": assigned_to,
                    "assigned_role": "Faculty",
                    "assigned_by": username,
                    "assigned_at": now,
                })
                events.append(("assigned", maintenance_request.get("assigned_to"), assigned_to))
        priority = payload.get("priority")
        if priority is not None:
            if not isinstance(priority, str) or priority not in MAINTENANCE_PRIORITIES:
                return None, ("Choose a valid priority.", 400)
            if maintenance_request.get("priority") != priority:
                updates["priority"] = priority
                events.append(("priority_changed", maintenance_request.get("priority"), priority))
    elif role != "Faculty" or maintenance_request.get("assigned_to") != username:
        return None, ("Only the assigned Faculty member or an administrator can update this request.", 403)

    next_status = payload.get("status")
    if next_status is None and any(event[0] == "assigned" for event in events):
        next_status = "Assigned"
    if next_status is not None:
        if not isinstance(next_status, str) or next_status not in MAINTENANCE_STATUSES:
            return None, ("Choose a valid maintenance status.", 400)
        if role == "Faculty" and next_status not in {"In Progress", "Resolved"}:
            return None, ("Faculty can move an assigned request to In Progress or request resolution.", 403)
        if next_status == "Assigned" and not updates.get("assigned_to", maintenance_request.get("assigned_to")):
            return None, ("Assign the request to a Faculty member before setting it to Assigned.", 400)
        if role == "Faculty" and next_status == "Resolved" and not note:
            return None, ("Add repair remarks before requesting completion verification.", 400)
        if next_status == "Closed":
            if role != "Administrator":
                return None, ("Only an administrator can verify and close a repair.", 403)
            if maintenance_request.get("status") != "Resolved":
                return None, ("A request must be resolved by Faculty before it can be closed.", 409)
            if not note:
                return None, ("Add a verification note before closing the request.", 400)
            updates.update({
                "completion_verified_at": now,
                "verified_by": username,
                "verification_note": note,
            })
        if next_status != maintenance_request.get("status"):
            updates["status"] = next_status
            if next_status == "Resolved":
                updates.update({
                    "completion_requested_at": now,
                    "completion_requested_by": username,
                    "resolution_note": note or None,
                })
            events.append(("status_changed", maintenance_request.get("status"), next_status))

    if note and (next_status is None or next_status == maintenance_request.get("status")):
        events.append(("remarks_added", None, None))
    if len(updates) == 1 and not events:
        return maintenance_request, None
    database.update_one("maintenance_requests", {"id": maintenance_request["id"]}, {"$set": updates})
    for event_type, old_value, new_value in events:
        _record_maintenance_event(
            maintenance_request, event_type, username, old_value, new_value, note or None,
        )
    updated = database.find_one("maintenance_requests", {"id": maintenance_request["id"]})
    return updated, None


@app.get("/api/maintenance/requests")
@login_required
def maintenance_requests_api():
    requests = _maintenance_requests_for_user()
    building_names = {
        item["id"]: item["name"] for item in database.find("buildings", projection={"id": 1, "name": 1})
    }
    room_names = {
        item["id"]: item["name"] for item in database.find("rooms", projection={"id": 1, "name": 1})
    }
    for item in requests:
        item["building_name"] = building_names.get(item.get("building_id"), "Unknown building")
        item["room_name"] = room_names.get(item.get("room_id"), "—")
    return jsonify({"requests": requests})


@app.post("/api/maintenance/requests")
@login_required
def create_maintenance_request_api():
    payload = request.get_json(silent=True) or {}
    if not isinstance(payload, dict):
        return jsonify({"error": "A JSON object is required."}), 400
    building_id = payload.get("building_id")
    title = str(payload.get("title") or "").strip()
    description = str(payload.get("description") or "").strip()
    if isinstance(building_id, bool) or not isinstance(building_id, int) or not title or len(title) > 120 or not description or len(description) > 1000:
        return jsonify({"error": "A verified building, issue title and description are required."}), 400
    building = database.find_one("buildings", {"id": building_id})
    campus = database.find_one("campuses", {"id": building.get("campus_id")}) if building else None
    if not (
        building and campus and campus.get("college_entity_id")
        and building.get("verification_status") == "Verified"
        and verified_location(building_id, campus["college_entity_id"])
    ):
        return jsonify({"error": "Choose a verified building in a registered college."}), 404
    room_id = payload.get("room_id")
    if room_id is not None:
        room = database.find_one("rooms", {"id": room_id, "building_id": building_id})
        if not (
            room and room.get("verification_status") == "Verified"
            and verified_location(building_id, campus["college_entity_id"], room_id)
        ):
            return jsonify({"error": "Choose a verified room in the selected building."}), 400
    now = datetime.utcnow().isoformat()
    record = {
        "campus_id": campus["id"],
        "college_id": campus.get("college_id"),
        "building_id": building_id,
        "room_id": room_id,
        "title": title,
        "category": str(payload.get("category") or "Other"),
        "description": description,
        "priority": "Medium",
        "status": "New",
        "reported_by": session["user"],
        "created_at": now,
        "updated_at": now,
        "data_source": "User-submitted maintenance report",
    }
    request_id = database.insert("maintenance_requests", record)
    record["id"] = request_id
    _record_maintenance_event(record, "created", session["user"], None, "New")
    for admin in database.find("users", {"role": "Administrator"}, {"username": 1}):
        socketio.emit("maintenance_update", {
            "request_id": request_id,
            "message": f"New maintenance request: {title}",
        }, room=f"user:{admin['username']}")
    return jsonify(database.find_one("maintenance_requests", {"id": request_id})), 201


@app.patch("/api/maintenance/requests/<int:request_id>")
@login_required
def update_maintenance_request_api(request_id):
    maintenance_request = database.find_one("maintenance_requests", {"id": request_id})
    if not maintenance_request:
        return jsonify({"error": "Maintenance request not found."}), 404
    payload = request.get_json(silent=True) or {}
    if not isinstance(payload, dict):
        return jsonify({"error": "A JSON object is required."}), 400
    updated, error = _apply_maintenance_update(
        maintenance_request, payload, session["user"], session.get("role"),
    )
    if error:
        return jsonify({"error": error[0]}), error[1]
    if updated != maintenance_request:
        socketio.emit("maintenance_update", {
            "request_id": request_id,
            "status": updated.get("status"),
        }, room=f"campus:{maintenance_request.get('campus_id')}")
        if updated.get("assigned_to") and updated.get("assigned_to") != maintenance_request.get("assigned_to"):
            socketio.emit("maintenance_update", {
                "request_id": request_id,
                "message": f"Maintenance request assigned: {maintenance_request.get('title')}",
            }, room=f"user:{updated['assigned_to']}")
    return jsonify(updated)


@app.post("/maintenance/requests/<int:request_id>/updates")
@login_required
def update_maintenance_request_form(request_id):
    maintenance_request = database.find_one("maintenance_requests", {"id": request_id})
    if not maintenance_request:
        abort(404)
    evidence = request.files.get("evidence")
    evidence_extension = ""
    original_name = ""
    if evidence and evidence.filename:
        evidence_extension = Path(evidence.filename).suffix.casefold()
        original_name = secure_filename(evidence.filename)
        if evidence_extension not in MAINTENANCE_EVIDENCE_EXTENSIONS or not original_name:
            flash("Evidence must be a PNG, JPEG, WebP or PDF file.", "error")
            return redirect(url_for("issues"))
    payload = request.form.to_dict()
    _, error = _apply_maintenance_update(
        maintenance_request, payload, session["user"], session.get("role"),
    )
    if error:
        flash(error[0], "error")
        return redirect(url_for("issues"))
    if evidence and evidence.filename:
        MAINTENANCE_EVIDENCE_DIRECTORY.mkdir(parents=True, exist_ok=True)
        evidence_id = uuid4().hex
        stored_name = f"{evidence_id}{evidence_extension}"
        evidence.save(MAINTENANCE_EVIDENCE_DIRECTORY / stored_name)
        evidence_item = {
            "id": evidence_id,
            "filename": stored_name,
            "original_name": original_name,
            "uploaded_by": session["user"],
            "uploaded_at": datetime.utcnow().isoformat(),
        }
        database.update_one(
            "maintenance_requests", {"id": request_id},
            {"$push": {"evidence_files": evidence_item}},
        )
        _record_maintenance_event(maintenance_request, "evidence_uploaded", session["user"], note=original_name)
    flash("Maintenance request updated.", "success")
    return redirect(url_for("issues"))


@app.get("/maintenance/evidence/<evidence_id>")
@login_required
def download_maintenance_evidence(evidence_id):
    requests = database.find("maintenance_requests", {"evidence_files.id": evidence_id})
    maintenance_request = next((
        item for item in requests
        if session.get("role") == "Administrator"
        or item.get("assigned_to") == session["user"]
        or item.get("reported_by") == session["user"]
    ), None)
    if not maintenance_request:
        abort(404)
    evidence = next((
        item for item in maintenance_request.get("evidence_files", [])
        if item.get("id") == evidence_id
    ), None)
    if not evidence:
        abort(404)
    return send_from_directory(
        MAINTENANCE_EVIDENCE_DIRECTORY,
        evidence["filename"],
        as_attachment=True,
        download_name=evidence.get("original_name") or evidence["filename"],
    )


@app.route("/issues", methods=["GET", "POST"])
@login_required
def issues():
    categories = ("Classroom", "Building", "Equipment", "Electricity", "Water", "Network", "Safety", "Other")
    if request.method == "POST":
        building_id = request.form.get("building_id", type=int)
        category = request.form.get("category", "")
        description = request.form.get("description", "").strip()
        building = database.find_one("buildings", {"id": building_id}) if building_id else None
        campus = database.find_one("campuses", {"id": building.get("campus_id")}) if building else None
        verified = bool(
            campus
            and campus.get("college_entity_id")
            and verified_location(building_id, campus["college_entity_id"])
        )
        if not verified:
            flash("Choose a valid campus building.", "error")
        elif category not in categories:
            flash("Choose a valid issue category.", "error")
        elif not description or len(description) > 1000:
            flash("Describe the issue in 1 to 1000 characters.", "error")
        else:
            now = datetime.utcnow().isoformat()
            maintenance_request = {
                "campus_id": campus["id"],
                "college_id": campus.get("college_id"),
                "building_id": building_id,
                "room_id": None,
                "title": category,
                "category": category,
                "description": description,
                "priority": "Medium",
                "status": "New",
                "reported_by": session["user"],
                "data_source": "User-submitted maintenance report",
                "created_at": now,
                "updated_at": now,
            }
            request_id = database.insert("maintenance_requests", maintenance_request)
            maintenance_request["id"] = request_id
            _record_maintenance_event(maintenance_request, "created", session["user"], None, "New")
            for admin in database.find("users", {"role": "Administrator"}, {"username": 1}):
                socketio.emit("maintenance_update", {
                    "request_id": request_id,
                    "message": f"New maintenance request: {category}",
                }, room=f"user:{admin['username']}")
            flash("Your issue was submitted to the campus team.", "success")
            return redirect(url_for("issues"))

    buildings = []
    for building in database.find("buildings", sort=[("name", 1)]):
        campus = database.find_one("campuses", {"id": building.get("campus_id")})
        if (
            campus
            and campus.get("college_entity_id")
            and verified_location(building["id"], campus["college_entity_id"])
        ):
            buildings.append({"id": building["id"], "name": building["name"]})
    buildings_by_id = {building["id"]: building["name"] for building in buildings}
    if session.get("role") == "Administrator":
        legacy_query = {}
    else:
        legacy_query = {"reporter_username": session["user"]}
    reported_issues = _maintenance_requests_for_user()
    for issue in reported_issues:
        issue["maintenance_request"] = True
        issue["reporter_username"] = issue.get("reported_by")
        issue["category"] = issue.get("category") or issue.get("title") or "Maintenance"
    legacy_issues = database.find(
        "facility_issues", legacy_query, sort=[("created_at", -1)], limit=100,
    )
    for issue in legacy_issues:
        issue["maintenance_request"] = False
    reported_issues.extend(legacy_issues)
    reported_issues.sort(key=lambda item: item.get("created_at", ""), reverse=True)
    for issue in reported_issues:
        issue["building_name"] = buildings_by_id.get(issue.get("building_id"), "Unknown building")
        issue["room_name"] = issue.get("room_name") or (
            database.find_one("rooms", {"id": issue.get("room_id")}, {"name": 1}) or {}
        ).get("name", "—")
    faculty_members = database.find(
        "users", {"role": "Faculty"},
        projection={"username": 1, "display_name": 1, "name": 1},
        sort=[("username", 1)],
    )
    return render_template(
        "issues.html",
        page="Maintenance",
        buildings=buildings,
        categories=categories,
        issues=reported_issues,
        faculty_members=faculty_members,
    )


@app.post("/issues/<int:issue_id>/status")
@admin_required
def update_issue_status(issue_id):
    status = request.form.get("status")
    if status not in {"Open", "In Progress", "Resolved"}:
        abort(400)
    if not database.find_one("facility_issues", {"id": issue_id}, {"id": 1}):
        abort(404)
    database.update_one("facility_issues", {"id": issue_id}, {"$set": {"status": status}})
    flash("Issue status updated.", "success")
    return redirect(url_for("issues"))


@app.route("/<section>")
@login_required
def section_page(section):
    sections = {"energy": "Energy management", "water": "Water management", "environment": "Environment", "occupancy": "Occupancy analytics", "monitoring": "IoT live monitoring", "maintenance": "Predictive maintenance", "alerts": "Alerts", "analytics": "AI predictions & analytics", "reports": "Reports", "settings": "Data integration"}
    if section not in sections:
        return redirect(url_for("dashboard"))
    if section == "settings":
        if session.get("role") != "Administrator":
            abort(403)
        return render_template(
            "integrations.html",
            page=sections[section],
            integration_status=integration_status(),
        )
    data = dashboard_data()
    if section == "monitoring":
        campuses = database.find("campuses", sort=[("name", 1)])
        campus_id = session.get("campus_id")
        if campus_id is None and campuses:
            campus_id = campuses[0]["id"]
        selected_campus = campus_summary(campus_id) if campus_id is not None else None
        data["buildings"] = selected_campus["buildings"] if selected_campus else []
        return render_template(
            "monitoring.html",
            page=sections[section],
            integration_status=integration_status(),
            **data,
        )
    if section == "analytics":
        data["buildings"] = database.find("buildings", sort=[("name", 1)])
        return render_template(
            "analytics.html",
            page=sections[section],
            **data,
        )
    if section == "alerts":
        data["alerts"] = _visible_alerts(session["user"], session.get("role"), 200)
    if section == "maintenance":
        data["predictions"] = refresh_predictions()
    return render_template("data_page.html", page=sections[section], section=section, **data)


@app.get("/admin/<section>")
@admin_required
def admin_management_page(section):
    titles = {
        "buildings": "Buildings & Floors",
        "rooms": "Rooms & Classrooms",
        "equipment": "Equipment & Devices",
        "alerts": "Alerts & Notifications",
        "security": "Security Monitoring",
        "faculty": "Faculty Management",
        "users": "User Management",
    }
    if section not in titles:
        abort(404)
    campus_id = session.get("campus_id") or _default_bengaluru_campus_id()
    campus = _admin_management_campus(campus_id) if campus_id else None
    if not campus:
        campus = _demo_campus()
    return render_template(
        "admin_management.html",
        page=titles[section],
        section=section,
        campus=campus,
        campuses=_admin_management_campuses(),
    )


@app.get("/admin/infrastructure-import")
@admin_required
def admin_infrastructure_import_page():
    return render_template(
        "admin_infrastructure_import.html",
        page="Automated Infrastructure Import",
    )


def _infrastructure_import_college_inventory():
    """Read a fresh directory snapshot and campus-scoped record counts only."""
    snapshot = capture_snapshot(MongoSnapshotReader(database.db))
    rows = []
    for entry in snapshot.entries:
        directory = database.find_one("college_directory", {"id": entry.directory_id}) or {}
        campus_id = entry.campus_id
        buildings = database.find("buildings", {"campus_id": campus_id}) if campus_id is not None else []
        registered_buildings = [
            item for item in buildings
            if item.get("data_classification") != "simulated_demo"
        ]
        demo_buildings = [
            item for item in buildings
            if item.get("data_classification") == "simulated_demo"
        ]
        building_ids = [item["id"] for item in registered_buildings if item.get("id") is not None]
        demo_building_ids = [item["id"] for item in demo_buildings if item.get("id") is not None]

        def linked_count(collection, ids, *, demo=False):
            if not ids:
                return 0
            records = database.find(collection, {"building_id": {"$in": ids}})
            return sum(
                1 for item in records
                if item.get("building_id") in ids
                and (item.get("data_classification") == "simulated_demo") is demo
                and item.get("campus_id", campus_id) == campus_id
            )

        rows.append({
            "directory_id": entry.directory_id,
            "campus_id": campus_id,
            "name": entry.institution_name,
            "category": entry.category,
            "campus_name": entry.campus_name,
            "campus_identity_status": entry.campus_identity_status,
            "campus_identity_classification": entry.campus_identity_classification,
            "mapping_status": entry.mapping_status,
            "issues": list(entry.issues),
            "official_source_url": (
                database.find_one("campuses", {"id": campus_id}, {"official_source_url": 1}) or {}
            ).get("official_source_url") if campus_id is not None else None,
            "existing": {
                "buildings": len(registered_buildings),
                "floors": linked_count("floors", building_ids),
                "rooms": linked_count("rooms", building_ids),
                "equipment": linked_count("equipment", building_ids),
                "demo_buildings": len(demo_buildings),
                "demo_floors": linked_count("floors", demo_building_ids, demo=True),
                "demo_rooms": linked_count("rooms", demo_building_ids, demo=True),
                "demo_equipment": linked_count("equipment", demo_building_ids, demo=True),
            },
            "directory_source_url": directory.get("official_source_url") or directory.get("website"),
        })
    return {
        "snapshot": {
            "generated_at": snapshot.generated_at,
            "sha256": snapshot.sha256,
            "expected_count": snapshot.expected_directory_count,
            "observed_count": snapshot.observed_directory_count,
            "issues": [issue.__dict__ for issue in snapshot.issues],
        },
        "colleges": rows,
        "batches": list_infrastructure_batches(),
        "data_sources_count": database.count("data_sources"),
    }


def _persist_infrastructure_source_record(batch, directory_id, source, *, collection_status):
    """Track an attempted public source collection without treating it as verified."""
    campus_id = batch.college(directory_id).get("campus_id")
    if isinstance(campus_id, bool) or not isinstance(campus_id, int) or campus_id <= 0:
        raise WorkflowFileError("A source cannot be linked to MongoDB until its college has a campus ID.")
    source_url = source.get("source_url")
    if not isinstance(source_url, str) or not source_url.startswith("https://"):
        raise WorkflowFileError("Only a registered HTTPS source can be tracked in MongoDB.")
    content_sha = source.get("content_sha256")
    domain_review = infrastructure_source_domain_review_map(batch, directory_id).get(source.get("source_id"))
    is_official = bool(domain_review and domain_review.get("decision") == "verified_official")
    source_key = __import__("hashlib").sha256(
        f"{campus_id}\0{source.get('canonical_url') or source_url}\0{content_sha or ''}".encode("utf-8"),
    ).hexdigest()
    collected_at = source.get("last_checked_at") or datetime.now(timezone.utc).isoformat()
    document = {
        "id": database.next_id("data_sources"),
        "source_key": source_key,
        "campus_id": campus_id,
        "college_directory_id": directory_id,
        "source_registry_id": source.get("source_id"),
        "source_url": source_url,
        "final_url": source.get("last_final_url"),
        "source_domain": source.get("source_domain"),
        "source_type_claim": source.get("source_type_claim"),
        "domain_relationship_claim": "institution_controlled_claim" if is_official else source.get("domain_relationship_claim"),
        "domain_review_status": "verified_official" if is_official else "unreviewed",
        "domain_reviewed_by": domain_review.get("reviewer_identity") if is_official else None,
        "domain_reviewed_at": domain_review.get("reviewed_at") if is_official else None,
        "domain_review_evidence": domain_review.get("evidence_checked") if is_official else [],
        "collection_date": collected_at,
        "content_type": source.get("content_type"),
        "content_sha256": content_sha,
        "status": collection_status,
        "verification_status": "Pending Review",
        "data_completeness_status": "Collection Failed" if collection_status == "Collection Failed" else "Pending Review",
        "data_classification": "research_candidate",
        "research_batch_id": batch.batch_id,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    database.upsert_one(
        "data_sources", {"source_key": source_key}, {"$setOnInsert": document},
    )
    return document


def _infrastructure_extraction_warnings(artifact):
    extraction = artifact.get("extraction") if isinstance(artifact, dict) else None
    if not isinstance(extraction, dict):
        return []
    warnings = list(extraction.get("warnings") or [])
    for page in extraction.get("pages", []):
        if isinstance(page, dict):
            warnings.extend({"page_number": page.get("page_number"), **warning}
                            for warning in page.get("warnings", []) if isinstance(warning, dict))
    return warnings


@app.get("/api/admin/infrastructure-import/colleges")
@admin_required
def admin_infrastructure_import_colleges_api():
    try:
        return jsonify(_infrastructure_import_college_inventory())
    except Exception as error:
        logger.exception("Could not load infrastructure import inventory.")
        return jsonify({"error": f"College inventory could not be loaded: {error}"}), 503


@app.post("/api/admin/infrastructure-import/batches")
@admin_required
def admin_create_infrastructure_batch_api():
    try:
        snapshot = capture_snapshot(MongoSnapshotReader(database.db))
        batch = create_college_research_batch(snapshot, INFRASTRUCTURE_BATCH_ROOT)
    except Exception as error:
        logger.exception("Could not create infrastructure research batch.")
        return jsonify({"error": f"Could not create a batch from the current MongoDB snapshot: {error}"}), 503
    manifest = batch.manifest
    return jsonify({
        "batch_id": batch.batch_id,
        "batch_state": manifest["batch_state"],
        "snapshot_hash": manifest["snapshot_hash"],
        "college_count": len(manifest["colleges"]),
        "created_at": manifest["created_at"],
    }), 201


@app.get("/api/admin/infrastructure-import/batches/<batch_id>")
@admin_required
def admin_infrastructure_batch_api(batch_id):
    try:
        batch = load_infrastructure_batch(batch_id)
        manifest = batch.manifest
        colleges = []
        registry = SourceRegistry(batch)
        for entry in manifest["colleges"]:
            directory_id = entry["directory_id"]
            workspace = infrastructure_workspace_for(batch, directory_id)
            sources = []
            if (workspace / "source_registry.json").is_file():
                domain_reviews = infrastructure_source_domain_review_map(batch, directory_id)
                sources = [
                    {**source, "domain_review": domain_reviews.get(source["source_id"])}
                    for source in registry.list_sources(directory_id)
                ]
            discovery = latest_infrastructure_discovery(batch, directory_id)
            candidates = infrastructure_candidate_documents(batch, directory_id)
            colleges.append({
                "directory_id": directory_id,
                "campus_id": entry.get("campus_id"),
                "institution_name": entry.get("institution_name"),
                "state": entry.get("state"),
                "identity_resolution": entry.get("identity_resolution"),
                "sources": sources,
                "source_discovery": discovery,
                "candidate_count": len(candidates),
                "candidate_status_counts": {
                    status: sum(1 for row in candidates if row.get("review_status") == status)
                    for status in ("Needs Review", "Parent Relationship Unconfirmed", "Source Conflict", "Candidate for Import")
                },
                "error_count": len(entry.get("errors", [])),
            })
        return jsonify({
            "batch_id": manifest["batch_id"],
            "batch_state": manifest["batch_state"],
            "created_at": manifest["created_at"],
            "updated_at": manifest["updated_at"],
            "snapshot_hash": manifest["snapshot_hash"],
            "colleges": colleges,
        })
    except WorkflowFileError as error:
        return jsonify({"error": str(error)}), 404
    except Exception as error:
        logger.exception("Could not load infrastructure research batch.")
        return jsonify({"error": f"Batch could not be loaded: {error}"}), 500


@app.post("/api/admin/infrastructure-import/batches/<batch_id>/colleges/<int:directory_id>/discover")
@admin_required
def admin_discover_college_sources_api(batch_id, directory_id):
    try:
        batch = load_infrastructure_batch(batch_id)
        college = batch.college(directory_id)
        suggestions = search_colleges(college["institution_name"], limit=10)
        payload = save_discovery_suggestions(
            batch,
            directory_id,
            results=suggestions,
            status="completed",
            reason="Wikidata returned secondary discovery leads; an Administrator must confirm the exact institution and domain.",
        )
        return jsonify(payload)
    except CollegeDirectoryError as error:
        try:
            batch = load_infrastructure_batch(batch_id)
            save_discovery_suggestions(
                batch, directory_id, results=[], status="failed", reason=str(error),
            )
        except Exception:
            logger.exception("Could not persist source-discovery failure for directory ID %s.", directory_id)
        return jsonify({"error": str(error), "collection_status": "Collection Failed"}), 503
    except WorkflowFileError as error:
        return jsonify({"error": str(error)}), 404
    except Exception as error:
        logger.exception("Official-site discovery failed for directory ID %s.", directory_id)
        return jsonify({"error": f"Official-site discovery failed: {error}", "collection_status": "Collection Failed"}), 500


@app.post("/api/admin/infrastructure-import/batches/<batch_id>/colleges/<int:directory_id>/identity-review")
@admin_required
def admin_infrastructure_identity_review_api(batch_id, directory_id):
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"error": "A JSON review body is required."}), 400
    try:
        batch = load_infrastructure_batch(batch_id)
        college = batch.college(directory_id)
        if college.get("state") in {"pending", "identity_blocked"}:
            batch.transition_college(
                directory_id,
                "identity_review",
                actor=session["user"],
                reason="Administrator opened campus identity review.",
            )
        elif college.get("state") != "identity_review":
            return jsonify({
                "error": f"Identity review cannot be changed while this college is in state {college.get('state')}."
            }), 409
        reviewed = batch.record_identity_resolution(
            directory_id,
            decision=payload.get("decision", "confirmed_for_research"),
            reviewer_identity=session["user"],
            reviewer_role="Administrator",
            reviewed_at=datetime.now(timezone.utc).isoformat(),
            evidence_checked=payload.get("evidence_checked"),
            notes=payload.get("notes"),
        )
        return jsonify({
            "directory_id": directory_id,
            "identity_resolution": reviewed.get("identity_resolution"),
            "state": reviewed.get("state"),
            "notice": "This confirms a research association only; it does not verify the campus or its infrastructure.",
        })
    except WorkflowFileError as error:
        return jsonify({"error": str(error)}), 404
    except Exception as error:
        return jsonify({"error": str(error)}), 400


@app.post("/api/admin/infrastructure-import/batches/<batch_id>/colleges/<int:directory_id>/sources/<source_id>/review")
@admin_required
def admin_review_infrastructure_source_domain_api(batch_id, directory_id, source_id):
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"error": "A JSON source-domain review body is required."}), 400
    try:
        batch = load_infrastructure_batch(batch_id)
        review = save_source_domain_review(
            batch,
            directory_id,
            source_id,
            decision=payload.get("decision"),
            reviewer_identity=session["user"],
            reviewer_role="Administrator",
            evidence_checked=payload.get("evidence_checked"),
            review_note=payload.get("review_note"),
            domain_control_attested=payload.get("domain_control_attested") is True,
            reviewed_at=datetime.now(timezone.utc).isoformat(),
        )
        if review["decision"] == "verified_official":
            source = SourceRegistry(batch).require_active_source(directory_id, source_id)
            source_key = __import__("hashlib").sha256(
                f"{review['campus_id']}\0{source.get('canonical_url') or review['source_url']}\0{source.get('content_sha256') or ''}".encode("utf-8"),
            ).hexdigest()
            database.update_one(
                "data_sources",
                {"source_key": source_key},
                {"$set": {
                    "domain_relationship_claim": "institution_controlled_claim",
                    "domain_review_status": "verified_official",
                    "domain_reviewed_by": review["reviewer_identity"],
                    "domain_reviewed_at": review["reviewed_at"],
                    "domain_review_evidence": review["evidence_checked"],
                }},
            )
        return jsonify({"review": review})
    except WorkflowFileError as error:
        return jsonify({"error": str(error)}), 400
    except Exception as error:
        logger.exception("Source-domain review failed for %s / %s.", directory_id, source_id)
        return jsonify({"error": str(error)}), 400


@app.post("/api/admin/infrastructure-import/batches/<batch_id>/colleges/<int:directory_id>/sources")
@admin_required
def admin_register_infrastructure_source_api(batch_id, directory_id):
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"error": "A JSON source body is required."}), 400
    source_url = payload.get("source_url")
    source_type = payload.get("source_type_claim", "website")
    if not isinstance(source_url, str) or not source_url.strip():
        return jsonify({"error": "A source URL is required."}), 400
    try:
        batch = load_infrastructure_batch(batch_id)
        registry = SourceRegistry(batch)
        registry.initialize()
        parsed_source = urlparse(source_url.strip())
        if parsed_source.scheme != "https" or not parsed_source.hostname:
            return jsonify({"error": "Only absolute HTTPS source URLs can be collected."}), 400
        source = registry.register_source(
            directory_id,
            source_url,
            source_type_claim=source_type,
            discovery_method="administrator_selected_discovery_lead",
            domain_relationship_claim="unreviewed",
            classification_evidence="Selected by an authenticated Administrator from a secondary discovery lead; official-domain relationship remains unverified.",
        )
        return jsonify({
            "source": source,
            "notice": "Source is recorded as an unverified claim. Collection does not verify the website or infrastructure facts.",
        }), 201
    except WorkflowFileError as error:
        return jsonify({"error": str(error)}), 404
    except Exception as error:
        return jsonify({"error": str(error)}), 400


@app.post("/api/admin/infrastructure-import/batches/<batch_id>/colleges/<int:directory_id>/sources/<source_id>/collect")
@admin_required
def admin_collect_infrastructure_source_api(batch_id, directory_id, source_id):
    try:
        batch = load_infrastructure_batch(batch_id)
        registry = SourceRegistry(batch)
        source = registry.get_source(directory_id, source_id)
        try:
            require_verified_official_source(batch, directory_id, source_id)
        except WorkflowFileError as error:
            return jsonify({"error": str(error), "collection_status": "Pending Review"}), 409
        fetcher = SafeFetcher(FetchPolicy(allowed_domains=frozenset({source["source_domain"]})))
        fetched = fetcher.fetch_source(registry, directory_id, source_id)
        artifact, reused = BatchContentExtractor(batch, registry).extract_source(directory_id, source_id)
        collected_source = registry.get_source(directory_id, source_id)
        _persist_infrastructure_source_record(
            batch, directory_id, collected_source,
            collection_status="Source Collected" if fetched.content_sha256 else "Collection Failed",
        )
        return jsonify({
            "source_id": source_id,
            "collection_status": "Source Collected" if fetched.content_sha256 else "Collection Failed",
            "retrieval_status": collected_source.get("retrieval_status"),
            "content_type": fetched.content_type,
            "content_sha256": fetched.content_sha256,
            "collection_date": collected_source.get("last_checked_at"),
            "status": collected_source.get("retrieval_status"),
            "final_url": fetched.final_url,
            "redirects": list(fetched.redirects),
            "extraction_status": artifact.get("status"),
            "artifact_path": artifact.get("artifact_path"),
            "reused": reused,
            "errors": artifact.get("errors", []),
            "warnings": _infrastructure_extraction_warnings(artifact),
        })
    except WorkflowFileError as error:
        return jsonify({"error": str(error)}), 404
    except Exception as error:
        logger.exception("Source collection failed for %s / %s.", directory_id, source_id)
        try:
            if "registry" in locals():
                failed_source = registry.get_source(directory_id, source_id)
                _persist_infrastructure_source_record(
                    batch, directory_id, failed_source, collection_status="Collection Failed",
                )
        except Exception:
            logger.exception("Could not persist source collection failure for %s / %s.", directory_id, source_id)
        return jsonify({"error": str(error), "collection_status": "Collection Failed"}), 400


@app.post("/api/admin/infrastructure-import/batches/<batch_id>/normalize")
@admin_required
def admin_normalize_infrastructure_candidates_api(batch_id):
    try:
        batch = load_infrastructure_batch(batch_id)
        report = InfrastructureCandidateNormalizer(batch).run_batch()
        return jsonify(report)
    except WorkflowFileError as error:
        return jsonify({"error": str(error)}), 404
    except Exception as error:
        logger.exception("Infrastructure candidate normalization failed for batch %s.", batch_id)
        return jsonify({"error": str(error)}), 400


@app.get("/api/admin/infrastructure-import/batches/<batch_id>/colleges/<int:directory_id>/candidates")
@admin_required
def admin_infrastructure_candidates_api(batch_id, directory_id):
    try:
        batch = load_infrastructure_batch(batch_id)
        return jsonify({
            "batch_id": batch_id,
            "directory_id": directory_id,
            "candidates": infrastructure_candidate_documents(batch, directory_id),
            "reviews": infrastructure_candidate_review_map(batch, directory_id),
        })
    except WorkflowFileError as error:
        return jsonify({"error": str(error)}), 404


@app.post("/api/admin/infrastructure-import/batches/<batch_id>/colleges/<int:directory_id>/candidates/<path:candidate_ref>/review")
@admin_required
def admin_review_infrastructure_candidate_api(batch_id, directory_id, candidate_ref):
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"error": "A JSON review body is required."}), 400
    try:
        batch = load_infrastructure_batch(batch_id)
        review = save_candidate_review(
            batch,
            directory_id,
            candidate_ref,
            decision=payload.get("decision"),
            reviewer_identity=session["user"],
            reviewer_role="Administrator",
            review_note=payload.get("review_note"),
            approved_record=payload.get("approved_record"),
            verification_method=payload.get("verification_method"),
            reviewer_independent=payload.get("reviewer_independent") is True,
            reviewed_at=datetime.now(timezone.utc).isoformat(),
        )
        return jsonify({"review": review})
    except WorkflowFileError as error:
        return jsonify({"error": str(error)}), 400


def _infrastructure_review_package(batch, directory_id):
    package = build_approved_infrastructure_package(batch, directory_id)
    return {
        "college_id": package["college_id"],
        "records": package["records"],
        "review_manifest": package["review_manifest"],
        "package_sha256": package["package_sha256"],
        "source_records": package["source_records"],
    }


@app.post("/api/admin/infrastructure-import/batches/<batch_id>/colleges/<int:directory_id>/dry-run")
@admin_required
def admin_infrastructure_import_dry_run_api(batch_id, directory_id):
    try:
        batch = load_infrastructure_batch(batch_id)
        package = _infrastructure_review_package(batch, directory_id)
        report = InfrastructureImporter(database).run(
            package["records"],
            dry_run=True,
            college_id=package["college_id"],
            review_manifest=package["review_manifest"],
        )
        report["package_sha256"] = package["package_sha256"]
        report["index_readiness"] = import_indexes_ready(database)
        suffix = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        from services.infrastructure_import_workflow import save_versioned_json

        save_versioned_json(
            infrastructure_workspace_for(batch, directory_id) / f"infrastructure_import_dry_run_{suffix}.json",
            report,
        )
        return jsonify(report)
    except WorkflowFileError as error:
        return jsonify({"error": str(error)}), 400
    except Exception as error:
        logger.exception("Infrastructure importer dry-run failed for batch %s, directory %s.", batch_id, directory_id)
        return jsonify({"error": f"Import dry-run failed: {error}"}), 400


@app.post("/api/admin/infrastructure-import/batches/<batch_id>/colleges/<int:directory_id>/apply")
@admin_required
def admin_apply_infrastructure_import_api(batch_id, directory_id):
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"error": "A campus-scoped confirmation body is required."}), 400
    try:
        batch = load_infrastructure_batch(batch_id)
        package = _infrastructure_review_package(batch, directory_id)
        if payload.get("package_sha256") != package["package_sha256"]:
            return jsonify({"error": "The approved import package changed after its dry-run. Run a new dry-run."}), 409
        dry_runs = sorted(
            infrastructure_workspace_for(batch, directory_id).glob("infrastructure_import_dry_run_*.json"),
            key=lambda path: path.name,
        )
        if not dry_runs:
            return jsonify({"error": "A successful dry-run is required before saving records to MongoDB."}), 409
        import json

        try:
            with dry_runs[-1].open("r", encoding="utf-8") as stream:
                prior_dry_run = json.load(stream)
        except (OSError, json.JSONDecodeError):
            return jsonify({"error": "The latest dry-run report is unreadable; run a new dry-run."}), 409
        if (
            prior_dry_run.get("package_sha256") != package["package_sha256"]
            or prior_dry_run.get("summary", {}).get("failed", 1) != 0
            or prior_dry_run.get("summary", {}).get("would_insert", 0) < 1
        ):
            return jsonify({"error": "The latest dry-run did not pass for this exact package. Run and review a successful dry-run."}), 409
        if payload.get("confirmation") != f"IMPORT {package['college_id']}":
            return jsonify({"error": f"Type IMPORT {package['college_id']} to confirm this single-campus import."}), 400
        indexes_ready = import_indexes_ready(database)
        source_index = database.db.data_sources.index_information().get("infrastructure_source_key_unique")
        source_index_ready = bool(
            source_index
            and source_index.get("key") == [("source_key", 1)]
            and source_index.get("unique") is True
            and source_index.get("partialFilterExpression", {}).get("source_key") == {"$type": "string"}
        )
        if not indexes_ready or not source_index_ready:
            return jsonify({
                "error": "Required duplicate-protection indexes are not ready. Restart Flask after the schema change, then run a fresh dry-run.",
                "infrastructure_indexes_ready": indexes_ready,
                "source_index_ready": source_index_ready,
            }), 503
        approved_at = datetime.now(timezone.utc).isoformat()
        approval = {
            "role": "Administrator",
            "actor": session["user"],
            "campus_id": package["college_id"],
            "confirmation": payload["confirmation"],
            "approved_at": approved_at,
            "package_sha256": package["package_sha256"],
        }
        report = InfrastructureImporter(database).run_admin_approved(
            package["records"],
            college_id=package["college_id"],
            review_manifest=package["review_manifest"],
            approval=approval,
        )
        source_write_errors = []
        if report.get("apply_state") in {"complete", "partial_or_ambiguous_failure"} and (
            report.get("summary", {}).get("inserted", 0)
            or report.get("summary", {}).get("skipped", 0)
        ):
            for source_id, source in package["source_records"].items():
                source_url = source.get("canonical_url")
                source_sha = source.get("content_sha256")
                source_key = __import__("hashlib").sha256(
                    f"{package['college_id']}\0{source_url}\0{source_sha}".encode("utf-8"),
                ).hexdigest()
                source_document = {
                    "id": database.next_id("data_sources"),
                    "source_key": source_key,
                    "campus_id": package["college_id"],
                    "college_directory_id": directory_id,
                    "source_registry_id": source_id,
                    "source_url": source.get("source_url"),
                    "final_url": source.get("last_final_url"),
                    "source_domain": source.get("source_domain"),
                    "source_type_claim": source.get("source_type_claim"),
                    "domain_relationship_claim": source.get("domain_relationship_claim"),
                    "collection_date": source.get("last_checked_at"),
                    "content_type": source.get("content_type"),
                    "content_sha256": source_sha,
                    "status": "Source Collected",
                    "verification_status": "Pending Review",
                    "data_classification": "research_candidate",
                    "research_batch_id": batch_id,
                    "created_at": approved_at,
                }
                try:
                    database.upsert_one(
                        "data_sources",
                        {"source_key": source_key},
                        {"$setOnInsert": source_document},
                    )
                except Exception as error:
                    source_write_errors.append(f"{source_id}: {type(error).__name__}: {error}")
        report["approved_by"] = session["user"]
        report["approved_at"] = approved_at
        report["package_sha256"] = package["package_sha256"]
        report["data_source_write_errors"] = source_write_errors
        suffix = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        from services.infrastructure_import_workflow import save_versioned_json

        save_versioned_json(
            infrastructure_workspace_for(batch, directory_id) / f"infrastructure_import_apply_{suffix}.json",
            report,
        )
        return jsonify(report), 200 if report.get("apply_state") == "complete" else 207
    except WorkflowFileError as error:
        return jsonify({"error": str(error)}), 400
    except Exception as error:
        logger.exception("Infrastructure import apply failed for batch %s, directory %s.", batch_id, directory_id)
        return jsonify({"error": f"Import apply failed: {error}"}), 500


@app.get("/api/admin/management/<section>")
@admin_required
def admin_management_api(section):
    supported_sections = {
        "buildings", "rooms", "equipment", "alerts", "security",
        "faculty", "users",
    }
    if section not in supported_sections:
        return jsonify({"error": "Unknown campus management section."}), 404
    if section in {"buildings", "rooms", "equipment"}:
        campus_id = request.args.get("campus_id", type=int) or _default_bengaluru_campus_id()
        if campus_id is None:
            demo = _demo_campus()
            campus_id = demo["id"] if demo else None
        campus = _admin_management_campus(campus_id) if campus_id is not None else None
        if not campus:
            return jsonify({"error": "The selected campus is not available for management."}), 404
        if campus.get("demo_seed_key") == DEMO_CAMPUS_SEED_KEY:
            inventory_query = {"campus_id": campus_id, "data_classification": "simulated_demo"}
            buildings = database.find("buildings", inventory_query, sort=[("name", 1)])
            building_ids = [item["id"] for item in buildings]
            floors = database.find("floors", _admin_management_entity_query({"building_id": {"$in": building_ids}}), sort=[("building_id", 1), ("floor_number", 1)]) if building_ids else []
            rooms = database.find("rooms", _admin_management_entity_query({"building_id": {"$in": building_ids}}), sort=[("building_id", 1), ("name", 1)]) if building_ids else []
            equipment = database.find("equipment", _admin_management_entity_query({"building_id": {"$in": building_ids}}), sort=[("building_id", 1), ("name", 1)]) if building_ids else []
        else:
            inventory = _admin_registered_infrastructure(campus_id)
            buildings, floors, rooms, equipment = (
                inventory["buildings"], inventory["floors"],
                inventory["rooms"], inventory["equipment"],
            )
            floors_by_building = {}
            rooms_by_building = {}
            equipment_by_building = {}
            for item in floors:
                floors_by_building.setdefault(item["building_id"], []).append(item)
            for item in rooms:
                rooms_by_building.setdefault(item["building_id"], []).append(item)
            for item in equipment:
                equipment_by_building.setdefault(item["building_id"], []).append(item)
            for item in buildings:
                item["registration_status"] = _infrastructure_registration_status(
                    item, floors_by_building.get(item["id"], []),
                    rooms_by_building.get(item["id"], []),
                    equipment_by_building.get(item["id"], []),
                )
        return jsonify({
            "campus": {"id": campus_id, "name": campus["name"], "data_source": campus.get("data_source")},
            "buildings": buildings,
            "floors": floors,
            "rooms": rooms,
            "equipment": equipment,
        })
    if section == "security":
        campus = database.find_one(
            "campuses", {"demo_seed_key": "smart-campus-demo-v1"},
        )
        if not campus:
            return jsonify({"error": "The isolated demo campus has not been seeded."}), 503
        campus_id = campus["id"]
        return jsonify({
            "campus": {"id": campus_id, "name": campus["name"]},
            "data_source": "DEMO / SIMULATED",
            "devices": database.find(
                "security_devices", {"campus_id": campus_id},
                sort=[("device_type", 1), ("name", 1)],
            ),
            "events": database.find(
                "security_events", {"campus_id": campus_id},
                sort=[("occurred_at", -1)], limit=100,
            ),
            "incidents": database.find(
                "security_incidents", {"campus_id": campus_id},
                sort=[("created_at", -1)], limit=100,
            ),
        })
    if section == "faculty":
        campus = database.find_one(
            "campuses", {"demo_seed_key": "smart-campus-demo-v1"},
        )
        if not campus:
            return jsonify({"error": "The isolated demo campus has not been seeded."}), 503
        collection = "faculty"
        return jsonify({
            "data_source": "DEMO / SIMULATED",
            "records": database.find(
                collection,
                {"campus_id": campus["id"]},
                sort=[("name", 1)],
            ),
            "classes": database.find(
                "academic_classes",
                {"campus_id": campus["id"]},
                sort=[("course_code", 1)],
            ),
        })
    if section == "users":
        users = database.find(
            "users",
            sort=[("username", 1)],
        )
        public_users = [{
            "username": item["username"],
            "display_name": item.get("display_name") or item.get("name") or item["username"],
            "role": item.get("role", "Campus User"),
            "status": item.get("status", "Active"),
            "email": item.get("email"),
        } for item in users]
        return jsonify({"users": public_users})
    alerts = database.find(
        "alerts",
        {"$or": [
            {"data_source": "Real"},
            {"data_source": "DEMO / SIMULATED"},
            {"alert_type": "Announcement"},
        ]},
        sort=[("created_at", -1)],
        limit=200,
    )
    return jsonify({"alerts": _alerts_with_details(alerts)})


def integration_status():
    registered_sensors = [
        sensor for sensor in database.find("sensors", {"source": "Real"})
        if is_authorized_sensor(sensor)
    ]
    fresh_sensors = [
        sensor for sensor in registered_sensors if is_fresh_sensor(sensor)
    ]
    mqtt_enabled = os.getenv("MQTT_ENABLED", "false").lower() == "true"
    mqtt_host = bool(os.getenv("MQTT_HOST"))
    smtp_configured = bool(os.getenv("SMTP_HOST"))
    return {
        "sensor_status": (
            "Connected" if fresh_sensors else "LIVE DATA SOURCE NOT CONNECTED"
        ),
        "authorized_sensors": len(registered_sensors),
        "fresh_sensors": len(fresh_sensors),
        "stale_sensors": len(registered_sensors) - len(fresh_sensors),
        "stale_after_seconds": SENSOR_STALE_AFTER_SECONDS,
        "ingestion_enabled": bool(os.getenv("SENSOR_INGEST_TOKEN")),
        "mqtt": {
            "enabled": mqtt_enabled,
            "host_configured": mqtt_host,
            "status": _mqtt_status,
        },
        "email": {
            "configured": smtp_configured,
            "status": "Configured" if smtp_configured else "Not configured",
        },
        "college_directory": (
            "Wikidata secondary discovery only; results are not infrastructure verification."
        ),
    }


@app.get("/api/integrations/status")
@admin_required
def integrations_status_api():
    return jsonify(integration_status())


@app.post("/api/simulation/tick")
@admin_required
def simulation_tick():
    try:
        result = simulate_demo_tick()
    except RuntimeError as error:
        return jsonify({"error": str(error)}), 503
    socketio.emit(
        "demo_campus_updated",
        {"campus_id": result["campus_id"], "generated_at": result["generated_at"]},
        room=f"user:{session['user']}",
    )
    return jsonify(result)


@app.post("/api/sensors/ingest")
def sensor_ingest_api():
    expected_token = os.getenv("SENSOR_INGEST_TOKEN")
    if not expected_token:
        return jsonify({"error": "Hardware ingestion is disabled; configure SENSOR_INGEST_TOKEN."}), 503
    authorization = request.headers.get("Authorization", "")
    supplied_token = authorization.removeprefix("Bearer ").strip()
    if not hmac.compare_digest(supplied_token, expected_token):
        return jsonify({"error": "Invalid sensor authentication token."}), 401
    payload = request.get_json(silent=True)
    if payload is None:
        return jsonify({"error": "A JSON sensor reading is required."}), 400
    try:
        result = _process_hardware_reading(payload)
    except ValueError as error:
        return jsonify({"error": str(error)}), 400
    return jsonify(result), 202


@app.post("/api/sensors/register")
@admin_required
def sensor_register_api():
    payload = request.get_json(silent=True) or {}
    payload["status"] = "Offline"
    try:
        result = ingest_reading(payload, source="Real", allow_registration=True)
    except ValueError as error:
        return jsonify({"error": str(error)}), 400
    return jsonify(result), 201


@app.get("/api/sensors")
@admin_required
def sensors_api():
    source = (request.args.get("source") or "").strip()
    query = {"source": source} if source in {"Real", "Simulated"} else {}
    return jsonify(database.find(
        "sensors", query,
        sort=[("building_id", 1), ("room_id", 1), ("sensor_type", 1)],
    ))


@app.route("/api/admin/users", methods=["GET", "POST"])
@admin_required
def admin_users_api():
    if request.method == "GET":
        users = database.find("users", sort=[("username", 1)])
        return jsonify({"users": [{
            "username": item["username"],
            "display_name": item.get("display_name") or item.get("name") or item["username"],
            "role": item.get("role", "Campus User"),
            "status": item.get("status", "Active"),
            "email": item.get("email"),
        } for item in users]})

    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"error": "A JSON request body is required."}), 400
    username = payload.get("username")
    display_name = payload.get("display_name")
    role = payload.get("role")
    password = payload.get("password")
    allowed_roles = {
        "Administrator", "Faculty", "Maintenance Staff", "Security Staff",
    }
    if not isinstance(username, str) or not re.fullmatch(r"[A-Za-z0-9._-]{3,40}", username):
        return jsonify({"error": "username must contain 3 to 40 letters, numbers, dots, underscores or hyphens."}), 400
    if not isinstance(display_name, str) or not display_name.strip() or len(display_name.strip()) > 100:
        return jsonify({"error": "display_name is required and must be 100 characters or fewer."}), 400
    if role not in allowed_roles:
        return jsonify({"error": "role is not an allowed campus role."}), 400
    if not isinstance(password, str) or len(password) < 12:
        return jsonify({"error": "password must contain at least 12 characters."}), 400
    email = str(payload.get("email") or "").strip()
    if email and (
        len(email) > 254
        or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email)
    ):
        return jsonify({"error": "email must be a valid email address."}), 400

    existing_user = database.find_one(
        "users",
        {"username": {"$regex": f"^{re.escape(username)}$", "$options": "i"}},
        {"id": 1},
    )
    if existing_user:
        return jsonify({"error": "A user with this username already exists."}), 409

    profile_collection = None
    profile = None
    campus = database.find_one("campuses", {"demo_seed_key": "smart-campus-demo-v1"})
    department = database.find_one(
        "departments", {"demo_seed_key": "department:computing"},
    )
    if role == "Faculty":
        department_name = payload.get("department")
        if not isinstance(department_name, str) or not department_name.strip() or len(department_name.strip()) > 120:
            return jsonify({"error": "A department is required for Faculty accounts."}), 400
        if not campus or not department:
            return jsonify({"error": "The demo academic directory is unavailable."}), 503
        profile_collection = "faculty"
        profile = {
            "username": username,
            "name": display_name.strip(),
            "department_id": department["id"],
            "department": department_name.strip(),
            "title": "Faculty",
            "campus_id": campus["id"],
            "created_at": datetime.now(timezone.utc).isoformat(),
            "data_classification": "simulated_demo",
            "data_source": "DEMO / SIMULATED",
            "verification_status": "Demo only",
        }

    profile_id = None
    try:
        if profile_collection:
            profile_id = database.insert(profile_collection, profile)
        user_id = database.insert("users", {
            "username": username,
            "display_name": display_name.strip(),
            "email": email or None,
            "role": role,
            "status": "Active",
            "password_hash": generate_password_hash(password),
            "created_at": datetime.now(timezone.utc).isoformat(),
        })
    except DuplicateKeyError:
        if profile_collection and profile_id is not None:
            database.db[profile_collection].delete_one({"_id": profile_id})
        return jsonify({"error": "A user or academic profile with this username already exists."}), 409
    except PyMongoError:
        if profile_collection and profile_id is not None:
            database.db[profile_collection].delete_one({"_id": profile_id})
        logger.exception("MongoDB failed while creating a campus account.")
        return jsonify({"error": "The user account could not be saved to MongoDB."}), 503

    return jsonify({
        "username": username,
        "display_name": display_name.strip(),
        "role": role,
        "status": "Active",
        "profile_id": profile_id,
        "user_id": user_id,
    }), 201


@app.patch("/api/admin/users/<username>")
@admin_required
def admin_update_user_api(username):
    user = database.find_one("users", {"username": username})
    if not user:
        return jsonify({"error": "User not found."}), 404
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"error": "A JSON request body is required."}), 400
    updates = {}
    if "display_name" in payload:
        name = payload["display_name"]
        if not isinstance(name, str) or not name.strip() or len(name.strip()) > 100:
            return jsonify({"error": "display_name must be a non-empty string of at most 100 characters."}), 400
        updates["display_name"] = name.strip()
    if "email" in payload:
        email = payload["email"]
        if not isinstance(email, str):
            return jsonify({"error": "email must be a string."}), 400
        email = email.strip()
        if email and (
            len(email) > 254
            or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email)
        ):
            return jsonify({"error": "email must be a valid email address or an empty string."}), 400
        updates["email"] = email or None
    if "role" in payload:
        allowed_roles = {
            "Administrator", "Faculty", "Maintenance Staff", "Security Staff",
        }
        role = payload["role"]
        if role not in allowed_roles:
            return jsonify({"error": "role is not an allowed campus role."}), 400
        if (
            user.get("role") == "Administrator"
            and role != "Administrator"
            and database.count("users", {
                "role": "Administrator",
                "status": {"$ne": "Inactive"},
            }) <= 1
        ):
            return jsonify({"error": "The last active Administrator cannot be removed."}), 409
        if username == session["user"] and role != "Administrator":
            return jsonify({"error": "You cannot change your own Administrator role."}), 409
        profile_collection = {"Faculty": "faculty"}.get(role)
        if profile_collection and not database.find_one(
            profile_collection, {"username": username}, {"id": 1},
        ):
            return jsonify({"error": "Create a linked academic profile before assigning this role."}), 409
        updates["role"] = role
    if "status" in payload:
        status = payload["status"]
        if status not in {"Active", "Inactive"}:
            return jsonify({"error": "status must be Active or Inactive."}), 400
        if (
            status == "Inactive"
            and user.get("role") == "Administrator"
            and user.get("status", "Active") != "Inactive"
            and database.count("users", {
                "role": "Administrator",
                "status": {"$ne": "Inactive"},
            }) <= 1
        ):
            return jsonify({"error": "The last active Administrator cannot be deactivated."}), 409
        if status == "Inactive" and username == session["user"]:
            return jsonify({"error": "You cannot deactivate your own account."}), 409
        updates["status"] = status
    if "password" in payload:
        password = payload["password"]
        if not isinstance(password, str) or len(password) < 12:
            return jsonify({"error": "password must contain at least 12 characters."}), 400
        updates["password_hash"] = generate_password_hash(password)
    if not updates:
        return jsonify({"error": "Provide a display name, email, role, status, or password to update."}), 400
    updates["updated_at"] = datetime.now(timezone.utc).isoformat()
    database.update_one("users", {"username": username}, {"$set": updates})
    if "display_name" in updates:
        profile_collection = {"Faculty": "faculty"}.get(
            updates.get("role", user.get("role")),
        )
        if profile_collection:
            database.update_one(
                profile_collection,
                {"username": username},
                {"$set": {"name": updates["display_name"]}},
            )
    return jsonify({
        "username": username,
        "display_name": updates.get("display_name", user.get("display_name") or user.get("name") or username),
        "role": updates.get("role", user.get("role")),
        "status": updates.get("status", user.get("status", "Active")),
    })


@app.put("/api/admin/students/<int:student_id>")
@admin_required
def admin_update_student_api(student_id):
    return jsonify({"error": "Student management and accounts are disabled."}), 404


@app.put("/api/admin/faculty/<int:faculty_id>")
@admin_required
def admin_update_faculty_api(faculty_id):
    faculty_member = database.find_one("faculty", {"id": faculty_id})
    if not faculty_member:
        return jsonify({"error": "Faculty profile not found."}), 404
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"error": "A JSON request body is required."}), 400
    updates = {}
    for field in ("name", "department", "title"):
        if field in payload:
            value = payload[field]
            if not isinstance(value, str) or not value.strip() or len(value.strip()) > 120:
                return jsonify({"error": f"{field} must be a non-empty string of at most 120 characters."}), 400
            updates[field] = value.strip()
    if not updates:
        return jsonify({"error": "Provide a name, department, or title to update."}), 400
    database.update_one("faculty", {"id": faculty_id}, {"$set": updates})
    if "name" in updates and faculty_member.get("username"):
        database.update_one("users", {"username": faculty_member["username"]}, {"$set": {
            "display_name": updates["name"],
        }})
    return jsonify({"faculty": database.find_one("faculty", {"id": faculty_id})})


@app.post("/api/admin/classes/<int:class_id>/faculty")
@admin_required
def admin_assign_faculty_api(class_id):
    class_record = database.find_one("academic_classes", {"id": class_id})
    if not class_record:
        return jsonify({"error": "Class not found."}), 404
    payload = request.get_json(silent=True)
    username = payload.get("username") if isinstance(payload, dict) else None
    faculty_member = database.find_one("faculty", {"username": username}) if username else None
    if not faculty_member:
        return jsonify({"error": "Choose a Faculty account with a linked profile."}), 400
    database.update_one("academic_classes", {"id": class_id}, {"$set": {
        "faculty_id": faculty_member["id"],
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "updated_by": session["user"],
    }})
    return jsonify({"class_id": class_id, "faculty_id": faculty_member["id"]})


@app.post("/api/admin/students/<int:student_id>/classes")
@admin_required
def admin_enroll_student_api(student_id):
    return jsonify({"error": "Student management and enrollment are disabled."}), 404


@app.post("/api/admin/security/incidents")
@admin_required
def admin_create_security_incident_api():
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"error": "A JSON request body is required."}), 400
    title = payload.get("title")
    description = payload.get("description")
    severity = payload.get("severity", "Low")
    if not isinstance(title, str) or not title.strip() or len(title.strip()) > 120:
        return jsonify({"error": "title is required and must be 120 characters or fewer."}), 400
    if not isinstance(description, str) or not description.strip() or len(description.strip()) > 1000:
        return jsonify({"error": "description is required and must be 1000 characters or fewer."}), 400
    if severity not in {"Low", "Medium", "High", "Critical"}:
        return jsonify({"error": "severity must be Low, Medium, High, or Critical."}), 400
    campus = database.find_one(
        "campuses", {"demo_seed_key": "smart-campus-demo-v1"},
    )
    if not campus:
        return jsonify({"error": "The isolated demo campus has not been seeded."}), 503
    incident_id = database.insert("security_incidents", {
        "campus_id": campus["id"],
        "title": title.strip(),
        "description": description.strip(),
        "severity": severity,
        "status": "Open",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "created_by": session["user"],
        "data_classification": "simulated_demo",
        "data_source": "DEMO / SIMULATED",
        "verification_status": "Demo only",
    })
    return jsonify(database.find_one("security_incidents", {"id": incident_id})), 201


@app.patch("/api/admin/security/incidents/<int:incident_id>")
@admin_required
def admin_update_security_incident_api(incident_id):
    campus = database.find_one(
        "campuses", {"demo_seed_key": "smart-campus-demo-v1"}, {"id": 1},
    )
    incident = database.find_one("security_incidents", {
        "id": incident_id,
        "campus_id": campus["id"] if campus else None,
    })
    if not incident:
        return jsonify({"error": "Demo security incident not found."}), 404
    payload = request.get_json(silent=True)
    status = payload.get("status") if isinstance(payload, dict) else None
    if status not in {"Open", "In Progress", "Resolved"}:
        return jsonify({"error": "status must be Open, In Progress, or Resolved."}), 400
    updates = {
        "status": status,
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "updated_by": session["user"],
    }
    if status == "Resolved":
        updates["resolved_at"] = updates["updated_at"]
    database.update_one("security_incidents", {"id": incident_id}, {"$set": updates})
    return jsonify(database.find_one("security_incidents", {"id": incident_id}))


@app.put("/api/users/<username>/notification-email")
@admin_required
def user_notification_email_api(username):
    payload = request.get_json(silent=True) or {}
    email = (payload.get("email") or "").strip()
    if email and (
        len(email) > 254
        or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email)
    ):
        return jsonify({"error": "email must be a valid email address or an empty string."}), 400
    result = database.update_one(
        "users", {"username": username}, {"$set": {"email": email or None}},
    )
    if not result.matched_count:
        return jsonify({"error": "User not found."}), 404
    return jsonify({"ok": True, "username": username, "email": email or None})


@app.post("/api/alerts/<int:alert_id>/workflow")
@operations_staff_required
def alert_workflow_api(alert_id):
    alert = database.find_one("alerts", {"id": alert_id})
    if not alert:
        return jsonify({"error": "Alert not found."}), 404
    payload = request.get_json(silent=True) or {}
    action = payload.get("action")
    role = session.get("role")
    now = datetime.utcnow().isoformat()
    updates = {"updated_at": now}

    if action == "assign":
        if role != "Administrator":
            return jsonify({"error": "Only administrators can assign alerts."}), 403
        assigned_to = (payload.get("assigned_to") or "").strip()
        assignee = database.find_one("users", {"username": assigned_to})
        if not assignee or assignee.get("role") not in {"Faculty", "Maintenance Staff", "Security Staff"}:
            return jsonify({"error": "Choose a Faculty, maintenance or security staff account."}), 400
        updates.update({
            "assigned_to": assigned_to,
            "assigned_role": assignee["role"],
            "assigned_by": session["user"],
            "assigned_at": now,
        })
    elif action == "acknowledge":
        if role == "Faculty" and alert.get("assigned_to") != session["user"]:
            return jsonify({"error": "Faculty can only acknowledge alerts assigned to them."}), 403
        updates.update({
            "status": "In Progress",
            "acknowledged_by": session["user"],
            "acknowledged_at": now,
        })
    elif action == "resolve":
        if role not in {"Administrator", "Maintenance Staff", "Faculty"}:
            return jsonify({"error": "Only assigned operations staff can resolve problems."}), 403
        if role == "Faculty" and alert.get("assigned_to") != session["user"]:
            return jsonify({"error": "Faculty can only resolve alerts assigned to them."}), 403
        note = (payload.get("resolution_note") or "").strip()
        if not note or len(note) > 1000:
            return jsonify({"error": "Provide a resolution note of 1 to 1000 characters."}), 400
        updates.update({
            "status": "Resolved",
            "resolved_by": session["user"],
            "resolved_at": now,
            "resolution_note": note,
            "manual_suppressed_until_clear": bool(alert.get("rule_code")),
        })
    elif action == "reopen":
        if role != "Administrator":
            return jsonify({"error": "Only administrators can reopen alerts."}), 403
        updates.update({
            "status": "Open",
            "resolved_at": None,
            "resolution_note": None,
            "manual_suppressed_until_clear": False,
        })
    else:
        return jsonify({"error": "action must be assign, acknowledge, resolve or reopen."}), 400

    database.update_one("alerts", {"id": alert_id}, {"$set": updates})
    event = {
        "alert_id": alert_id,
        "building_id": alert.get("building_id"),
        "room_id": alert.get("room_id"),
        "action": action,
        "actor": session["user"],
        "assigned_to": updates.get("assigned_to", alert.get("assigned_to")),
        "note": updates.get("resolution_note"),
        "created_at": now,
    }
    database.insert("maintenance_events", event)
    updated_alert = database.find_one("alerts", {"id": alert_id})
    if action == "assign" and updates["assigned_to"]:
        socketio.emit("campus_notification", {
            **updated_alert,
            "message": f"{alert.get('problem_name', alert.get('alert_type', 'Campus issue'))} assigned to you.",
        }, room=f"user:{updates['assigned_to']}")
    return jsonify({"ok": True, "alert": updated_alert})


@app.post("/api/rooms/<int:room_id>/control")
@admin_required
def control_room(room_id):
    if not database.find_one("rooms", {"id": room_id}, {"id": 1}):
        return jsonify({"error": "Room not found"}), 404
    return jsonify({
        "error": "Actuator control is unavailable because no authorized control integration is configured.",
    }), 503


@app.get("/api/dashboard")
@login_required
def dashboard_api():
    campus_id = _default_bengaluru_campus_id()
    data = dashboard_data(campus_id)
    statistics = campus_dashboard_metrics(campus_id) if campus_id is not None else None
    if statistics:
        data["metrics"].update(statistics["metrics"])
        data["campus_id"] = campus_id
        data["campus_name"] = statistics["campus_name"]
    visible_query = _visible_alert_query(session["user"], session.get("role"))
    data["notifications"] = _visible_alerts(session["user"], session.get("role"), 8)
    registered_ids = statistics["registered_building_ids"] if statistics else []
    dashboard_alert_filter = {
        "building_id": {"$in": registered_ids},
        "data_source": "Real",
    }
    data["metrics"]["alerts"] = statistics["metrics"]["active_alerts"] if statistics else 0
    data["metrics"]["critical_alerts"] = database.count(
        "alerts",
        {"$and": [
            visible_query, dashboard_alert_filter,
            {"status": {"$in": ["Open", "New", "Pending", "Assigned", "In Progress", "Unresolved"]}, "severity": "Critical"},
        ]},
    )
    data["metrics"]["total_alerts"] = database.count("alerts", {"$and": [visible_query, dashboard_alert_filter]})
    data["metrics"]["active_problems"] = database.count(
        "alerts",
        {"$and": [
            visible_query, dashboard_alert_filter,
            {"status": {"$in": ["Open", "New", "Pending", "Assigned", "In Progress", "Unresolved"]}, "rule_code": {"$exists": True}},
        ]},
    )
    return jsonify(data)


@app.get("/api/admin/overview")
@admin_required
def admin_overview_api():
    raw_campus_id = request.args.get("campus_id")
    campus_id = request.args.get("campus_id", type=int)
    if raw_campus_id and campus_id is None:
        return jsonify({"error": "campus_id must be an integer."}), 400
    try:
        campus_id = campus_id or _default_bengaluru_campus_id()
        if campus_id is not None and not database.find_one(
            "campuses",
            {"$and": [{"id": campus_id}, _bengaluru_college_query()]},
            {"id": 1},
        ):
            return jsonify({"error": "The selected college is not available in the directory."}), 404
        campus_statistics = (
            campus_dashboard_metrics(campus_id) if campus_id is not None else None
        )
        demo_campus = database.find_one(
            "campuses", {"demo_seed_key": "smart-campus-demo-v1"},
        )
        if not demo_campus:
            return jsonify({"error": "The isolated demo campus has not been seeded."}), 503
        demo_campus_id = demo_campus["id"]
        buildings = database.find("buildings", {"campus_id": demo_campus_id})
        floors = database.find("floors", {"campus_id": demo_campus_id})
        rooms = database.find("rooms", {"campus_id": demo_campus_id})
        sensors = database.find("sensors", {
            "campus_id": demo_campus_id,
            "source": "Simulated",
            "data_classification": "simulated_demo",
        })
        connected_sensors = [item for item in sensors if is_fresh_sensor(item)]
        occupancy = [
            room for room in rooms
            if (
                isinstance(room.get("occupancy"), (int, float))
                and room.get("capacity", 0) > 0
                and room.get("occupancy_source") == "DEMO / SIMULATED"
            )
        ]
        total_capacity = sum(room["capacity"] for room in occupancy)
        occupancy_percent = (
            round(sum(room["occupancy"] for room in occupancy) * 100 / total_capacity, 1)
            if total_capacity else None
        )
        maintenance = database.find(
            "maintenance_requests",
            {"campus_id": demo_campus_id},
        )
        active_statuses = {
            "new", "pending", "assigned", "in progress",
        }
        completed_statuses = {"completed", "closed", "resolved"}
        demo_metrics = {
            "buildings": len(buildings),
            "floors": len(floors),
            "rooms": len(rooms),
            "students": database.count("students", {"campus_id": demo_campus_id}),
            "faculty": database.count("faculty", {"campus_id": demo_campus_id}),
            "connected_devices": len({
                item.get("device_id") or item["id"] for item in connected_sensors
            }),
            "active_alerts": database.count("alerts", {
                "campus_id": demo_campus_id,
                "data_source": "DEMO / SIMULATED",
                "status": "Open",
            }),
            "pending_maintenance": sum(
                1 for item in maintenance
                if str(item.get("status", "")).casefold() in active_statuses
            ),
            "completed_maintenance": sum(
                1 for item in maintenance
                if (
                    str(item.get("status", "")).casefold() in completed_statuses
                    and item.get("completion_verified_at")
                    and item.get("verified_by")
                )
            ),
            "occupancy": occupancy_percent,
        }
        return jsonify({
            "campus_id": campus_id,
            "campus_name": campus_statistics["campus_name"] if campus_statistics else None,
            "metrics": campus_statistics["metrics"] if campus_statistics else {},
            "demo_campus": {
                "id": demo_campus_id,
                "name": demo_campus["name"],
                "data_source": "DEMO / SIMULATED",
                "metrics": demo_metrics,
                "security_devices": database.count(
                    "security_devices", {"campus_id": demo_campus_id},
                ),
                "security_incidents": database.count(
                    "security_incidents", {"campus_id": demo_campus_id},
                ),
            },
            "calculated_at": datetime.now(timezone.utc).isoformat(),
        })
    except PyMongoError:
        logger.exception("MongoDB failed while loading the administrator overview.")
        return jsonify({"error": "MongoDB is unavailable; campus metrics could not be loaded."}), 503


@app.get("/api/academic/student/dashboard")
@login_required
def student_academic_dashboard_api():
    return jsonify({"error": "Student accounts and dashboard access are disabled."}), 404


@app.get("/api/academic/faculty/dashboard")
@login_required
def faculty_academic_dashboard_api():
    if session.get("role") != "Faculty":
        return jsonify({"error": "Faculty access required."}), 403
    result = academic_service.faculty_dashboard(session["user"])
    if not result:
        return jsonify({"error": "A faculty profile has not been linked to this account."}), 404
    return jsonify(result)


@app.post("/api/academic/faculty/classes/<int:class_id>/attendance")
@login_required
def faculty_mark_attendance_api(class_id):
    if session.get("role") != "Faculty":
        return jsonify({"error": "Faculty access required."}), 403
    payload = request.get_json(silent=True) or {}
    result, error = academic_service.mark_attendance(
        session["user"], class_id, payload.get("records"),
    )
    if error:
        return jsonify({"error": error[0]}), error[1]
    return jsonify(result)


@app.route(
    "/api/academic/faculty/classes/<int:class_id>/assignments",
    methods=["GET", "POST"],
)
@login_required
def faculty_assignments_api(class_id):
    if session.get("role") != "Faculty":
        return jsonify({"error": "Faculty access required."}), 403
    faculty_member = database.find_one("faculty", {"username": session["user"]})
    if not faculty_member:
        return jsonify({"error": "A faculty profile has not been linked to this account."}), 404
    class_record = database.find_one(
        "academic_classes",
        {"id": class_id, "faculty_id": faculty_member["id"]},
    )
    if not class_record:
        return jsonify({"error": "You are not assigned to this class."}), 403
    if request.method == "GET":
        return jsonify(database.find(
            "assignments",
            {"class_id": class_id, "faculty_id": faculty_member["id"]},
            sort=[("due_at", 1)],
        ))
    assignment, error = academic_service.create_assignment(
        session["user"], class_id, request.get_json(silent=True),
    )
    if error:
        return jsonify({"error": error[0]}), error[1]
    socketio.emit("academic_data_updated", {"class_id": class_id})
    return jsonify(assignment), 201


@app.post("/api/academic/faculty/students/<int:student_id>/suggestions")
@login_required
def faculty_student_suggestion_api(student_id):
    if session.get("role") != "Faculty":
        return jsonify({"error": "Faculty access required."}), 403
    suggestion, error = academic_service.add_student_suggestion(
        session["user"], student_id, request.get_json(silent=True),
    )
    if error:
        return jsonify({"error": error[0]}), error[1]
    student = database.find_one("students", {"id": student_id}, {"username": 1})
    if student and student.get("username"):
        socketio.emit(
            "academic_data_updated",
            {"type": "suggestion"},
            room=f"user:{student['username']}",
        )
    return jsonify(suggestion), 201


@app.post("/api/academic/faculty/announcements")
@login_required
def faculty_announcement_api():
    if session.get("role") != "Faculty":
        return jsonify({"error": "Faculty access required."}), 403
    faculty_member = database.find_one("faculty", {"username": session["user"]})
    if not faculty_member:
        return jsonify({"error": "A faculty profile has not been linked to this account."}), 404
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"error": "A JSON request body is required."}), 400
    message = payload.get("message")
    if not isinstance(message, str) or not message.strip() or len(message.strip()) > 1000:
        return jsonify({"error": "message is required and must be 1000 characters or fewer."}), 400
    announcement = {
        "alert_type": "Announcement",
        "problem_name": "Faculty announcement",
        "message": message.strip(),
        "severity": "Info",
        "status": "Open",
        "audience_roles": ["Faculty"],
        "created_by": session["user"],
        "data_source": "Faculty announcement",
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    announcement["id"] = database.insert("alerts", announcement)
    _publish_alert_notification(announcement)
    return jsonify(announcement), 201


@app.get("/api/dashboard/metrics")
@login_required
def dashboard_metrics_api():
    raw_campus_id = request.args.get("campus_id")
    campus_id = request.args.get("campus_id", type=int)
    if raw_campus_id and campus_id is None:
        return jsonify({"error": "campus_id must be an integer."}), 400
    try:
        campus_id = campus_id or _default_bengaluru_campus_id()
        if campus_id is None:
            return jsonify({"error": "No Bengaluru college is registered in the database."}), 503
        if not database.find_one(
            "campuses",
            {"$and": [{"id": campus_id}, _bengaluru_college_query()]},
            {"id": 1},
        ):
            return jsonify({"error": "The selected college is not available in the Bengaluru directory."}), 404
        result = campus_dashboard_metrics(campus_id)
    except PyMongoError:
        logger.exception("MongoDB failed while loading dashboard metrics for campus %s.", campus_id)
        return jsonify({"error": "MongoDB is unavailable; dashboard statistics could not be loaded."}), 503
    if not result:
        return jsonify({"error": "The selected college is not available."}), 404
    return jsonify(result)


@app.get("/api/notifications")
@login_required
def notifications_api():
    query = _visible_alert_query(session["user"], session.get("role"))
    notifications = _visible_alerts(session["user"], session.get("role"), 50)
    campus_id = _default_bengaluru_campus_id()
    statistics = campus_dashboard_metrics(campus_id) if campus_id is not None else None
    registered_ids = statistics["registered_building_ids"] if statistics else []
    campus_alert_query = {
        "building_id": {"$in": registered_ids},
        "data_source": "Real",
    }
    if session.get("role") == "Faculty":
        pending_maintenance = database.count("maintenance_requests", {
            "assigned_to": session["user"],
            "status": {"$nin": ["Closed", "Completed"]},
        })
    else:
        pending_maintenance = statistics["metrics"]["pending_maintenance"] if statistics else 0
    metrics = {
        **(statistics["metrics"] if statistics else {}),
        "active_devices": statistics["metrics"]["connected_devices"] if statistics else 0,
        "inactive_devices": statistics["metrics"]["inactive_devices"] if statistics else 0,
        "pending_maintenance": pending_maintenance,
        "completed_maintenance": statistics["metrics"]["completed_maintenance"] if statistics else 0,
        "total_alerts": database.count(
            "alerts", {"$and": [query, campus_alert_query]},
        ),
        "critical_alerts": database.count(
            "alerts", {"$and": [
                query,
                {"status": {"$in": ["Open", "New", "Pending", "Assigned", "In Progress", "Unresolved"]}, "severity": "Critical"},
                campus_alert_query,
            ]},
        ),
        "open_alerts": database.count(
            "alerts", {"$and": [
                query,
                {"status": {"$in": ["Open", "New", "Pending", "Assigned", "In Progress", "Unresolved"]}},
                campus_alert_query,
            ]},
        ),
    }
    return jsonify({"notifications": notifications, "metrics": metrics})


@app.post("/api/notifications/<int:alert_id>/read")
@login_required
def mark_notification_read(alert_id):
    alert = database.find_one("alerts", {
        "$and": [{"id": alert_id}, _visible_alert_query(session["user"], session.get("role"))],
    }, {"id": 1})
    if not alert:
        return jsonify({"error": "Notification not found"}), 404
    database.update_one(
        "alerts", {"id": alert_id},
        {"$addToSet": {"read_by": session["user"]}},
    )
    return jsonify({"ok": True})


@app.post("/api/announcements")
@admin_required
def create_announcement():
    payload = request.get_json(silent=True) or {}
    message = (payload.get("message") or "").strip()
    roles = payload.get("audience_roles", ["Faculty"])
    allowed_roles = {"Administrator", "Faculty"}
    if not message or len(message) > 500:
        return jsonify({"error": "message must contain 1 to 500 characters"}), 400
    if not isinstance(roles, list) or not roles or any(role not in allowed_roles for role in roles):
        return jsonify({"error": "audience_roles must contain valid campus roles"}), 400
    campus_id = session.get("campus_id")
    building_id = payload.get("building_id")
    if building_id is not None:
        if not isinstance(building_id, int) or not database.find_one(
            "buildings", {"id": building_id}, {"id": 1}
        ):
            return jsonify({"error": "Building not found"}), 404
    elif campus_id is not None:
        campus_buildings = database.find(
            "buildings", {"campus_id": campus_id}, {"id": 1}, limit=1,
        )
        building_id = campus_buildings[0]["id"] if campus_buildings else None
    event = {
        "building_id": building_id,
        "alert_type": "Announcement",
        "message": message,
        "severity": "Info",
        "status": "Event",
        "audience_roles": roles,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "data_source": "Administrator announcement",
    }
    event["id"] = database.insert("alerts", event)
    _publish_alert_notification(event)
    return jsonify({"ok": True, "announcement": event}), 201


@app.get("/api/campuses")
@login_required
def campuses_api():
    return jsonify(database.find("campuses", sort=[("name", 1)]))


@app.get("/api/campuses/search")
@login_required
def campuses_search_api():
    query = (request.args.get("q") or "").strip()
    if not query:
        return jsonify([])
    pattern = {"$regex": re.escape(query), "$options": "i"}
    campuses = database.find("campuses", {"$or": [
        {"name": pattern}, {"university": pattern}, {"address": pattern},
        {"city": pattern}, {"state": pattern}, {"country": pattern},
    ]})
    campuses.sort(key=lambda campus: (
        0 if campus.get("state", "").lower() == query.lower()
        else 1 if campus.get("city", "").lower() == query.lower()
        else 2 if campus.get("name", "").lower().startswith(query.lower())
        else 3,
        campus.get("name", ""),
    ))
    return jsonify(campuses)


@app.get("/api/directory/bengaluru-colleges")
@login_required
def bengaluru_colleges_search_api():
    query = (request.args.get("q") or "").strip()
    if len(query) > 100:
        return jsonify({"error": "Search must be 100 characters or fewer."}), 400
    category = (request.args.get("category") or "").strip()
    if category and category not in COLLEGE_CATEGORIES:
        return jsonify({"error": "Choose a supported college category."}), 400
    details = request.args.get("details") == "1"
    colleges = _bengaluru_colleges(
        query or None,
        include_metrics=details,
        category=category or None,
    )
    directory_query = _bengaluru_directory_query(query or None, category or None)
    return jsonify({
        "results": colleges,
        "total": database.count("college_directory", directory_query),
        "categories": list(COLLEGE_CATEGORIES),
        "attribution": "Directory information is user- or administrator-provided; verify institution details against official sources.",
    })


def _is_https_url(value):
    if not isinstance(value, str):
        return False
    try:
        parsed = urlparse(value or "")
        return parsed.scheme == "https" and bool(parsed.netloc)
    except ValueError:
        return False


@app.route("/api/directory/bengaluru-colleges", methods=["POST"])
@login_required
def create_directory_college():
    if session.get("role") != "Administrator":
        return jsonify({"error": "Administrator access is required."}), 403
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"error": "A JSON request body is required."}), 400
    name = str(payload.get("name") or "").strip()
    category = str(payload.get("category") or "").strip()
    if not name or len(name) > 180:
        return jsonify({"error": "College name is required and must be 180 characters or fewer."}), 400
    if category not in COLLEGE_CATEGORIES:
        return jsonify({"error": "Choose Engineering, University/Degree, or PU College."}), 400
    address = str(payload.get("address") or payload.get("location") or "Bengaluru, Karnataka").strip()
    if len(address) > 500:
        return jsonify({"error": "Location must be 500 characters or fewer."}), 400
    location_source_url = str(payload.get("location_source_url") or "").strip()
    if location_source_url and not _is_https_url(location_source_url):
        return jsonify({"error": "Location source URL must use HTTPS."}), 400
    latitude = longitude = None
    has_latitude = payload.get("latitude") not in (None, "")
    has_longitude = payload.get("longitude") not in (None, "")
    if has_latitude != has_longitude:
        return jsonify({"error": "Both coordinates are required when adding a map location."}), 400
    if has_latitude:
        try:
            latitude = float(payload["latitude"])
            longitude = float(payload["longitude"])
        except (TypeError, ValueError):
            return jsonify({"error": "Latitude and longitude must be valid numbers."}), 400
        if not 12.6 <= latitude <= 13.3 or not 77.3 <= longitude <= 78.1:
            return jsonify({"error": "Coordinates must be within the Bengaluru region."}), 400
        if not location_source_url:
            return jsonify({"error": "A source URL is required when adding map coordinates."}), 400
    college_key = database.make_college_key(name, "Bengaluru", "Karnataka")
    if database.find_one("college_directory", {"college_key": college_key}, {"id": 1}):
        return jsonify({"error": "A college with this name is already registered in Bengaluru."}), 409
    website = str(payload.get("website") or "").strip()
    if website and not _is_https_url(website):
        return jsonify({"error": "Website URL must use HTTPS."}), 400
    try:
        campus = database.find_one("campuses", {"college_key": college_key})
        if campus is None:
            campus = next((
                item for item in database.find(
                    "campuses",
                    {"city": {"$regex": "^Bengaluru$", "$options": "i"}},
                    sort=[("id", 1)],
                )
                if database.make_college_key(
                    item.get("name", ""), "Bengaluru", "Karnataka",
                ) == college_key
            ), None)
        if campus is None:
            campus_id = database.insert("campuses", {
                "name": name,
                "address": address,
                "city": "Bengaluru",
                "state": "Karnataka",
                "country": "India",
                "college_key": college_key,
                "source": "Administrator-provided source" if location_source_url else "Administrator-managed directory",
                "data_source": "Administrator-provided directory information; not independently verified",
                "data_classification": "unverified_directory",
                "verification_status": "Unverified",
                "is_active": True,
                "latitude": latitude,
                "longitude": longitude,
                "location_source_url": location_source_url or None,
                "website": website or None,
                "created_at": datetime.utcnow().isoformat(),
            })
        else:
            campus_id = campus["id"]
        record = {
            "campus_id": campus_id,
            "college_id": f"campus-{campus_id}",
            "name": name,
            "category": category,
            "address": address,
            "city": "Bengaluru",
            "state": "Karnataka",
            "country": "India",
            "college_key": college_key,
            "directory_source": "Administrator-managed directory",
            "source": "Administrator-provided source" if location_source_url else "Administrator-managed directory",
            "data_classification": "unverified_directory",
            "verification_status": "Unverified",
            "is_active": True,
            "location_source_url": location_source_url or None,
            "latitude": latitude,
            "longitude": longitude,
            "website": website or None,
            "contact_phone": str(payload.get("contact_phone") or "").strip() or None,
            "contact_email": str(payload.get("contact_email") or "").strip() or None,
            "created_at": datetime.utcnow().isoformat(),
        }
        record["id"] = database.insert("college_directory", record)
    except DuplicateKeyError:
        return jsonify({"error": "A college with this name or source ID is already registered."}), 409
    campus_updates = {
        "name": name,
        "address": address,
        "city": "Bengaluru",
        "state": "Karnataka",
        "country": "India",
        "college_id": f"campus-{campus_id}",
        "college_key": college_key,
        "category": category,
        "is_active": True,
    }
    if location_source_url:
        campus_updates["location_source_url"] = location_source_url
    if latitude is not None:
        campus_updates.update({"latitude": latitude, "longitude": longitude})
    if website:
        campus_updates["website"] = website
    database.update_one("campuses", {"id": campus_id}, {"$set": campus_updates})
    return jsonify({**record, "id": campus_id}), 201


@app.put("/api/directory/bengaluru-colleges/<int:campus_id>")
@login_required
def update_directory_college(campus_id):
    if session.get("role") != "Administrator":
        return jsonify({"error": "Administrator access is required."}), 403
    directory_record = database.find_one("college_directory", {"campus_id": campus_id})
    campus = database.find_one("campuses", {"id": campus_id})
    if not directory_record or not campus:
        return jsonify({"error": "College not found."}), 404
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"error": "A JSON request body is required."}), 400
    updates = {}
    for field in ("name", "address", "contact_phone", "contact_email", "website", "location_source_url"):
        if field in payload:
            updates[field] = str(payload[field]).strip()
    if "category" in payload:
        category = str(payload["category"] or "").strip()
        if category not in COLLEGE_CATEGORIES:
            return jsonify({"error": "Choose Engineering, University/Degree, or PU College."}), 400
        updates["category"] = category
    if "name" in updates:
        if not updates["name"]:
            return jsonify({"error": "College name cannot be empty."}), 400
        key = database.make_college_key(
            updates["name"],
            campus.get("city") or "Bengaluru",
            campus.get("state") or "Karnataka",
        )
        duplicate = database.find_one(
            "college_directory",
            {"college_key": key, "campus_id": {"$ne": campus_id}},
            {"id": 1},
        )
        if duplicate:
            return jsonify({"error": "A college with this name is already registered in Bengaluru."}), 409
        campus_duplicate = database.find_one("campuses", {
            "college_key": key,
            "id": {"$ne": campus_id},
        }, {"id": 1})
        if campus_duplicate:
            return jsonify({"error": "A campus with this name is already registered in Bengaluru."}), 409
        updates["college_key"] = key
    if "website" in updates and updates["website"] and not _is_https_url(updates["website"]):
        return jsonify({"error": "Website URL must use HTTPS."}), 400
    if "location_source_url" in updates and updates["location_source_url"] and not _is_https_url(updates["location_source_url"]):
        return jsonify({"error": "Location source URL must use HTTPS."}), 400
    coordinate_updates = {}
    coordinate_fields = ("latitude", "longitude")
    supplied_coordinates = any(
        field in payload and payload[field] not in (None, "")
        for field in coordinate_fields
    )
    if supplied_coordinates:
        if any(payload.get(field) in (None, "") for field in coordinate_fields):
            return jsonify({"error": "Both coordinates are required when adding a map location."}), 400
        for field, lower, upper in (("latitude", 12.6, 13.3), ("longitude", 77.3, 78.1)):
            try:
                coordinate_updates[field] = float(payload[field])
            except (TypeError, ValueError):
                return jsonify({"error": f"{field} must be a valid number."}), 400
            if not lower <= coordinate_updates[field] <= upper:
                return jsonify({"error": f"{field} must be within the Bengaluru region."}), 400
        source_url = updates.get("location_source_url") or campus.get("location_source_url")
        if not source_url:
            return jsonify({"error": "A source URL is required when adding map coordinates."}), 400
        updates.update(coordinate_updates)
    elif all(field in payload for field in coordinate_fields):
        updates.update({"latitude": None, "longitude": None})
    if "address" in updates and not updates["address"]:
        updates["address"] = "Bengaluru, Karnataka"
    verification_status = payload.get("verification_status")
    if verification_status is not None:
        if verification_status not in {"Unverified", "Verified"}:
            return jsonify({"error": "verification_status must be Unverified or Verified."}), 400
        updates["verification_status"] = verification_status
        if verification_status == "Unverified":
            updates["source"] = directory_record.get("source") or "Administrator-managed directory"
        if verification_status == "Verified":
            entity_id = str(payload.get("college_entity_id") or campus.get("college_entity_id") or "")
            official_url = str(payload.get("official_source_url") or campus.get("official_source_url") or "")
            if not re.fullmatch(r"Q[0-9]+", entity_id) or not _is_https_url(official_url):
                return jsonify({
                    "error": "Verification requires a Wikidata entity ID and an HTTPS official source URL.",
                }), 400
            updates["college_entity_id"] = entity_id
            updates["official_source_url"] = official_url
            updates["source"] = "Official College Website"
    if updates:
        try:
            updates["updated_at"] = datetime.now(timezone.utc).isoformat()
            database.update_one(
                "college_directory",
                {"campus_id": campus_id},
                {"$set": updates},
            )
            database.update_one("campuses", {"id": campus_id}, {"$set": updates})
        except DuplicateKeyError:
            return jsonify({"error": "A college with this name or source ID is already registered."}), 409
    return jsonify({**campus, **updates, "id": campus_id, "campus_id": campus_id})


@app.post("/api/directory/bengaluru-colleges/<int:campus_id>/archive")
@login_required
def archive_directory_college(campus_id):
    if session.get("role") != "Administrator":
        return jsonify({"error": "Administrator access is required."}), 403
    directory_record = database.find_one("college_directory", {"campus_id": campus_id}, {"id": 1})
    if not directory_record:
        return jsonify({"error": "College not found."}), 404
    payload = request.get_json(silent=True) or {}
    reason = payload.get("reason", "")
    if not isinstance(reason, str) or len(reason) > 300:
        return jsonify({"error": "Archive reason must be text no longer than 300 characters."}), 400
    updates = {
        "is_active": False,
        "status": "Archived",
        "archived_at": datetime.now(timezone.utc).isoformat(),
    }
    if reason.strip():
        updates["archive_reason"] = reason.strip()
    database.update_one(
        "college_directory", {"campus_id": campus_id},
        {"$set": updates},
    )
    database.update_one(
        "campuses", {"id": campus_id},
        {"$set": updates},
    )
    return jsonify({"ok": True})


@app.post("/api/directory/bengaluru-colleges/sync-osm")
@login_required
def sync_bengaluru_colleges_osm():
    if session.get("role") != "Administrator":
        return jsonify({"error": "Administrator access is required."}), 403
    try:
        candidates = fetch_bengaluru_colleges()
    except OpenStreetMapDirectoryError as error:
        return jsonify({"error": str(error)}), 503
    inserted = 0
    updated = 0
    skipped = 0
    for candidate in candidates:
        key = database.make_college_key(candidate["name"], "Bengaluru", "Karnataka")
        existing = database.find_one("campuses", {
            "$or": [
                {"osm_type": candidate["osm_type"], "osm_id": candidate["osm_id"]},
                {"college_key": key},
            ],
        })
        directory_entry = (
            database.find_one("college_directory", {"campus_id": existing["id"]})
            if existing else None
        ) or database.find_one("college_directory", {"college_key": key})
        if not directory_entry:
            skipped += 1
            continue
        fields = {
            "name": candidate["name"],
            "address": candidate["address"],
            "city": candidate["city"],
            "state": candidate["state"],
            "country": candidate["country"],
            "latitude": candidate["latitude"],
            "longitude": candidate["longitude"],
            "osm_type": candidate["osm_type"],
            "osm_id": candidate["osm_id"],
            "osm_display_name": candidate["address"],
            "location_source_url": candidate["location_source_url"],
            "osm_licence": candidate["licence"],
            "college_key": key,
            "data_classification": "public_directory",
            "status": "Directory listing",
            "is_active": True,
        }
        if candidate.get("website"):
            fields["website"] = candidate["website"]
        if candidate.get("contact_phone"):
            fields["contact_phone"] = candidate["contact_phone"]
        if candidate.get("contact_email"):
            fields["contact_email"] = candidate["contact_email"]
        if existing and existing.get("verification_status") == "Verified":
            fields.pop("name", None)
            fields.pop("address", None)
            fields.pop("latitude", None)
            fields.pop("longitude", None)
            fields.pop("location_source_url", None)
            fields.pop("data_classification", None)
            fields.pop("status", None)
        else:
            fields.update({
                "source": "OpenStreetMap",
                "verification_status": "Unverified",
                "data_source": "OpenStreetMap Nominatim",
            })
        if existing and existing.get("is_active") is False:
            fields.pop("is_active", None)
            fields.pop("status", None)
        try:
            if existing:
                database.update_one("campuses", {"id": existing["id"]}, {"$set": fields})
                updated += 1
            else:
                skipped += 1
        except DuplicateKeyError:
            logger.warning(
                "Skipped duplicate OpenStreetMap college %s/%s",
                candidate["osm_type"], candidate["osm_id"],
            )
    return jsonify({
        "inserted": inserted,
        "updated": updated,
        "skipped_outside_directory": skipped,
        "total": database.count("college_directory", _bengaluru_directory_query()),
        "attribution": "College location listings © OpenStreetMap contributors, ODbL 1.0.",
    })


@app.get("/bengaluru-map")
@login_required
def bengaluru_map():
    return render_template(
        "bengaluru_map.html",
        page="Bengaluru 3D Map",
        is_admin=session.get("role") == "Administrator",
    )


@app.get("/api/directory/bengaluru-colleges/map")
@login_required
def bengaluru_colleges_map_api():
    features = []
    for college in _bengaluru_colleges():
        if college.get("latitude") is None or college.get("longitude") is None:
            continue
        summary = campus_summary(college["id"])
        dashboard_statistics = campus_dashboard_metrics(college["id"])
        metrics = dashboard_statistics["metrics"] if dashboard_statistics else {}
        features.append({
            "type": "Feature",
            "geometry": {
                "type": "Point",
                "coordinates": [college["longitude"], college["latitude"]],
            },
            "properties": {
                "feature_type": "college",
                "id": college["id"],
                "college_id": college.get("college_id"),
                "name": college["name"],
                "address": college.get("address") or "",
                "verification_status": college.get("verification_status", "Unverified"),
                "source": college.get("source") or college.get("data_source") or "Unverified",
                "location_source_url": college.get("location_source_url"),
                "campus_url": url_for("campus_detail", campus_id=college["id"]),
                "metrics": metrics,
            },
        })
        if summary:
            for building in summary["buildings"]:
                if (
                    building["id"] not in summary["verified_building_ids"]
                    or building.get("latitude") is None
                    or building.get("longitude") is None
                ):
                    continue
                features.append({
                    "type": "Feature",
                    "geometry": {
                        "type": "Point",
                        "coordinates": [building["longitude"], building["latitude"]],
                    },
                    "properties": {
                        "feature_type": "building",
                        "id": building["id"],
                        "campus_id": college["id"],
                        "name": building["name"],
                        "campus_name": college["name"],
                    },
                })
    return jsonify({
        "type": "FeatureCollection",
        "features": features,
        "total_colleges": database.count("college_directory", _bengaluru_directory_query()),
        "attribution": "© OpenStreetMap contributors, ODbL 1.0.",
    })


@app.get("/api/campuses/<int:campus_id>")
@login_required
def campus_api(campus_id):
    result = campus_summary(campus_id)
    dashboard_statistics = campus_dashboard_metrics(campus_id)
    if result and dashboard_statistics:
        result["metrics"].update(dashboard_statistics["metrics"])
    return jsonify(result or {"error": "Campus not found"}), 200 if result else 404
@app.route("/campus/<int:campus_id>")
@login_required
def campus_detail(campus_id):
    campus = database.find_one("campuses", {"id": campus_id})

    if not campus:
        abort(404)
    summary = campus_summary(campus_id)
    dashboard_statistics = campus_dashboard_metrics(campus_id)
    verified_ids = set(summary["verified_building_ids"]) if summary else set()
    verified_buildings = [
        item for item in summary["buildings"] if item["id"] in verified_ids
    ] if summary else []

    return render_template(
        "college_detail.html",
        page="College details",
        college=campus,
        directory_error=None,
        verified_buildings=verified_buildings,
        live_sensor_count=summary["metrics"]["sensors"] if summary else 0,
        metrics=dashboard_statistics["metrics"] if dashboard_statistics else {},
    )

@app.get("/api/campuses/<int:campus_id>/buildings")
@login_required
def campus_buildings_api(campus_id):
    result = campus_summary(campus_id)
    verified_ids = set(result["verified_building_ids"]) if result else set()
    return jsonify([
        building for building in result["buildings"] if building["id"] in verified_ids
    ] if result else []), 200 if result else 404


@app.get("/api/admin/campuses/<int:campus_id>/infrastructure")
@admin_required
def admin_campus_infrastructure_api(campus_id):
    campus = database.find_one(
        "campuses",
        {"$and": [{"id": campus_id}, _bengaluru_college_query()]},
        {"id": 1, "name": 1},
    )
    if not campus:
        return jsonify({"error": "Bengaluru college not found."}), 404
    infrastructure = _admin_registered_infrastructure(campus_id)
    buildings = infrastructure["buildings"]
    floors = infrastructure["floors"]
    rooms = infrastructure["rooms"]
    equipment = infrastructure["equipment"]
    floors_by_building = {}
    rooms_by_building = {}
    equipment_by_building = {}
    for record in floors:
        floors_by_building.setdefault(record["building_id"], []).append(record)
    for record in rooms:
        rooms_by_building.setdefault(record["building_id"], []).append(record)
    for record in equipment:
        equipment_by_building.setdefault(record["building_id"], []).append(record)
    for building in buildings:
        building_floors = floors_by_building.get(building["id"], [])
        building_rooms = rooms_by_building.get(building["id"], [])
        building_equipment = equipment_by_building.get(building["id"], [])
        building["registration_status"] = _infrastructure_registration_status(
            building, building_floors, building_rooms, building_equipment,
        )
        building["floor_count"] = len(building_floors)
        building["room_count"] = len(building_rooms)
        building["equipment_count"] = len(building_equipment)
    campus_facilities = database.find(
        "campus_facilities",
        _registered_entity_query({"campus_id": campus_id}),
        sort=[("name", 1)],
    )
    return jsonify({
        "campus": campus,
        "buildings": buildings,
        "floors": floors,
        "rooms": rooms,
        "equipment": equipment,
        "campus_facilities": campus_facilities,
    })


@app.get("/api/admin/campuses/<int:campus_id>/twin")
@admin_required
def admin_campus_twin_api(campus_id):
    result = admin_campus_twin_data(campus_id)
    return jsonify(result or {"error": "Campus not found."}), 200 if result else 404


@app.post("/api/admin/campuses/<int:campus_id>/buildings")
@admin_required
def admin_add_building_api(campus_id):
    campus = _admin_management_campus(campus_id)
    if not campus:
        return jsonify({"error": "Bengaluru college not found."}), 404
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"error": "A JSON request body is required."}), 400
    name = payload.get("name")
    if not isinstance(name, str) or not name.strip() or len(name.strip()) > 120:
        return jsonify({"error": "Building name is required and must be 120 characters or fewer."}), 400
    name = name.strip()
    name_key = _entity_name_key(name)
    if database.find_one("buildings", {"campus_id": campus_id, "name_key": name_key}):
        return jsonify({"error": "A building with this name is already registered for this college."}), 409
    category = payload.get("category")
    if category is not None and (
        not isinstance(category, str) or len(category.strip()) > 80
    ):
        return jsonify({"error": "category must be a string of at most 80 characters."}), 400
    try:
        optional_fields = optional_fields_from_payload(payload, "building")
    except ValueError as error:
        return jsonify({"error": str(error)}), 400
    now = datetime.now(timezone.utc).isoformat()
    record = {
        "campus_id": campus_id,
        "name": name,
        "name_key": name_key,
        **_admin_management_record_metadata(campus_id),
        **optional_fields,
        "created_by": session["user"],
        "created_at": now,
        "updated_at": now,
    }
    if category and category.strip():
        record["category"] = category.strip()
    try:
        record["id"] = database.insert("buildings", record)
    except DuplicateKeyError:
        return jsonify({"error": "A building with this name is already registered for this college."}), 409
    _emit_campus_stats_updated(campus_id)
    return jsonify({"building": record}), 201


@app.post("/api/admin/campuses/<int:campus_id>/facilities")
@admin_required
def admin_add_campus_facility_api(campus_id):
    campus = _admin_management_campus(campus_id)
    if not campus or campus.get("demo_seed_key") == DEMO_CAMPUS_SEED_KEY:
        return jsonify({"error": "Bengaluru college not found."}), 404
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"error": "A JSON request body is required."}), 400
    name = payload.get("name")
    facility_type = payload.get("facility_type")
    if not isinstance(name, str) or not name.strip() or len(name.strip()) > 120:
        return jsonify({"error": "Facility name is required and must be 120 characters or fewer."}), 400
    if not isinstance(facility_type, str) or not facility_type.strip() or len(facility_type.strip()) > 80:
        return jsonify({"error": "Facility type is required and must be 80 characters or fewer."}), 400
    name = name.strip()
    name_key = _entity_name_key(name)
    if database.find_one("campus_facilities", {
        "campus_id": campus_id,
        "name_key": name_key,
    }):
        return jsonify({"error": "A facility with this name is already registered for this college."}), 409
    building_id = payload.get("building_id")
    if building_id not in (None, ""):
        try:
            building_id = int(building_id)
        except (TypeError, ValueError):
            return jsonify({"error": "Building ID must be an integer."}), 400
        building = database.find_one(
            "buildings",
            _registered_entity_query({"id": building_id, "campus_id": campus_id}),
            {"id": 1},
        )
        if not building:
            return jsonify({"error": "The selected building does not belong to this college."}), 400
    else:
        building_id = None
    now = datetime.now(timezone.utc).isoformat()
    record = {
        "campus_id": campus_id,
        "building_id": building_id,
        "room_id": None,
        "name": name,
        "name_key": name_key,
        "facility_type": facility_type.strip(),
        "status": "Registered",
        **_admin_management_record_metadata(campus_id),
        "created_by": session["user"],
        "created_at": now,
        "updated_at": now,
    }
    record["id"] = database.insert("campus_facilities", record)
    _emit_campus_stats_updated(campus_id)
    return jsonify({"campus_facility": record}), 201


@app.put("/api/admin/buildings/<int:building_id>")
@admin_required
def admin_update_building_api(building_id):
    building = database.find_one(
        "buildings", _admin_management_entity_query({"id": building_id}),
    )
    if not building:
        return jsonify({"error": "Registered building not found."}), 404
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"error": "A JSON request body is required."}), 400
    updates = {}
    if "name" in payload:
        name = payload["name"]
        if not isinstance(name, str) or not name.strip() or len(name.strip()) > 120:
            return jsonify({"error": "Building name is required and must be 120 characters or fewer."}), 400
        name = name.strip()
        name_key = _entity_name_key(name)
        duplicate = database.find_one("buildings", {
            "campus_id": building["campus_id"],
            "name_key": name_key,
            "id": {"$ne": building_id},
        }, {"id": 1})
        if duplicate:
            return jsonify({"error": "A building with this name is already registered for this college."}), 409
        updates.update({"name": name, "name_key": name_key})
    if "category" in payload:
        category = payload["category"]
        if not isinstance(category, str) or len(category.strip()) > 80:
            return jsonify({"error": "category must be a string of at most 80 characters."}), 400
        if category.strip():
            updates["category"] = category.strip()
        else:
            updates["$unset"] = {"category": ""}
    try:
        updates.update(optional_fields_from_payload(payload, "building"))
    except ValueError as error:
        return jsonify({"error": str(error)}), 400
    if not updates:
        return jsonify({"error": "Provide a building name or category to update."}), 400
    updates["updated_at"] = datetime.now(timezone.utc).isoformat()
    unset = updates.pop("$unset", None)
    update = {"$set": updates}
    if unset:
        update["$unset"] = unset
    database.update_one("buildings", {"id": building_id}, update)
    _emit_campus_stats_updated(building["campus_id"])
    return jsonify({"building": database.find_one("buildings", {"id": building_id})})


@app.delete("/api/admin/buildings/<int:building_id>")
@admin_required
def admin_delete_building_api(building_id):
    building = database.find_one(
        "buildings", _admin_management_entity_query({"id": building_id}),
    )
    if not building:
        return jsonify({"error": "Registered building not found."}), 404
    references = (
        ("floors", {"building_id": building_id}),
        ("rooms", {"building_id": building_id}),
        ("equipment", {"building_id": building_id}),
        ("sensors", {"building_id": building_id}),
        ("maintenance_requests", {"building_id": building_id}),
        ("facility_issues", {"building_id": building_id}),
    )
    if any(database.count(collection, query) for collection, query in references):
        return jsonify({"error": "Building still has linked campus records; remove or reassign them first."}), 409
    database.db.buildings.delete_one({"_id": building_id})
    _emit_campus_stats_updated(building["campus_id"])
    return jsonify({"ok": True, "deleted_id": building_id})


@app.post("/api/admin/buildings/<int:building_id>/floors")
@admin_required
def admin_add_floor_api(building_id):
    building = database.find_one(
        "buildings",
        _admin_management_entity_query({"id": building_id}),
        {"id": 1, "campus_id": 1},
    )
    if not building:
        return jsonify({"error": "Registered building not found."}), 404
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"error": "A JSON request body is required."}), 400
    try:
        floor_number = int(payload.get("floor_number"))
    except (TypeError, ValueError):
        return jsonify({"error": "Floor number must be an integer."}), 400
    floor_name = payload.get("name")
    if floor_name is not None and (
        not isinstance(floor_name, str) or len(floor_name.strip()) > 80
    ):
        return jsonify({"error": "Floor name must be a string of at most 80 characters."}), 400
    try:
        optional_fields = optional_fields_from_payload(payload, "floor")
    except ValueError as error:
        return jsonify({"error": str(error)}), 400
    now = datetime.now(timezone.utc).isoformat()
    record = {
        "campus_id": building["campus_id"],
        "building_id": building_id,
        "floor_number": floor_number,
        **_admin_management_record_metadata(building["campus_id"]),
        **optional_fields,
        "created_by": session["user"],
        "created_at": now,
        "updated_at": now,
    }
    if floor_name and floor_name.strip():
        record["name"] = floor_name.strip()
    try:
        record["id"] = database.insert("floors", record)
    except DuplicateKeyError:
        return jsonify({"error": "This floor number is already registered for the building."}), 409
    _emit_campus_stats_updated(building["campus_id"])
    return jsonify({"floor": record}), 201


@app.put("/api/admin/floors/<int:floor_id>")
@admin_required
def admin_update_floor_api(floor_id):
    floor = database.find_one(
        "floors", _admin_management_entity_query({"id": floor_id}),
    )
    if not floor:
        return jsonify({"error": "Registered floor not found."}), 404
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"error": "A JSON request body is required."}), 400
    updates = {}
    if "name" in payload:
        name = payload["name"]
        if not isinstance(name, str) or len(name.strip()) > 80:
            return jsonify({"error": "Floor name must be a string of at most 80 characters."}), 400
        if name.strip():
            updates["name"] = name.strip()
        else:
            updates["$unset"] = {"name": ""}
    if "floor_number" in payload:
        try:
            number = int(payload["floor_number"])
        except (TypeError, ValueError):
            return jsonify({"error": "floor_number must be an integer."}), 400
        duplicate = database.find_one("floors", {
            "building_id": floor["building_id"],
            "floor_number": number,
            "id": {"$ne": floor_id},
        }, {"id": 1})
        if duplicate:
            return jsonify({"error": "This floor number is already registered for the building."}), 409
        updates["floor_number"] = number
    try:
        updates.update(optional_fields_from_payload(payload, "floor"))
    except ValueError as error:
        return jsonify({"error": str(error)}), 400
    if not updates:
        return jsonify({"error": "Provide a floor name or floor_number to update."}), 400
    updates["updated_at"] = datetime.now(timezone.utc).isoformat()
    unset = updates.pop("$unset", None)
    update = {"$set": updates}
    if unset:
        update["$unset"] = unset
    database.update_one("floors", {"id": floor_id}, update)
    _emit_campus_stats_updated(floor["campus_id"])
    return jsonify({"floor": database.find_one("floors", {"id": floor_id})})


@app.delete("/api/admin/floors/<int:floor_id>")
@admin_required
def admin_delete_floor_api(floor_id):
    floor = database.find_one(
        "floors", _admin_management_entity_query({"id": floor_id}),
    )
    if not floor:
        return jsonify({"error": "Registered floor not found."}), 404
    if any(database.count(collection, {"floor_id": floor_id}) for collection in ("rooms", "equipment", "sensors")):
        return jsonify({"error": "Floor still has linked rooms or devices; reassign them first."}), 409
    database.db.floors.delete_one({"_id": floor_id})
    _emit_campus_stats_updated(floor["campus_id"])
    return jsonify({"ok": True, "deleted_id": floor_id})


@app.post("/api/admin/buildings/<int:building_id>/rooms")
@admin_required
def admin_add_room_api(building_id):
    building = database.find_one(
        "buildings",
        _admin_management_entity_query({"id": building_id}),
        {"id": 1, "campus_id": 1},
    )
    if not building:
        return jsonify({"error": "Registered building not found."}), 404
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"error": "A JSON request body is required."}), 400
    name = payload.get("name")
    if not isinstance(name, str) or not name.strip() or len(name.strip()) > 100:
        return jsonify({"error": "Room name is required and must be 100 characters or fewer."}), 400
    name = name.strip()
    name_key = _entity_name_key(name)
    if database.find_one("rooms", {"building_id": building_id, "name_key": name_key}):
        return jsonify({"error": "A room with this name is already registered for the building."}), 409
    floor_id = payload.get("floor_id")
    if floor_id not in (None, ""):
        try:
            floor_id = int(floor_id)
        except (TypeError, ValueError):
            return jsonify({"error": "Floor ID must be an integer."}), 400
        floor = database.find_one(
            "floors",
            _admin_management_entity_query({"id": floor_id, "building_id": building_id}),
            {"id": 1},
        )
        if not floor:
            return jsonify({"error": "The selected floor does not belong to this building."}), 400
    else:
        floor_id = None
    capacity = payload.get("capacity")
    if capacity not in (None, ""):
        try:
            capacity = int(capacity)
        except (TypeError, ValueError):
            return jsonify({"error": "Room capacity must be a positive integer."}), 400
        if capacity <= 0:
            return jsonify({"error": "Room capacity must be a positive integer."}), 400
    else:
        capacity = None
    try:
        optional_fields = optional_fields_from_payload(payload, "room")
    except ValueError as error:
        return jsonify({"error": str(error)}), 400
    now = datetime.now(timezone.utc).isoformat()
    record = {
        "campus_id": building["campus_id"],
        "building_id": building_id,
        "floor_id": floor_id,
        "name": name,
        "name_key": name_key,
        "room_type": str(payload.get("room_type") or "Unspecified").strip()[:80],
        "capacity": capacity,
        **_admin_management_record_metadata(building["campus_id"]),
        **optional_fields,
        "created_by": session["user"],
        "created_at": now,
        "updated_at": now,
    }
    try:
        record["id"] = database.insert("rooms", record)
    except DuplicateKeyError:
        return jsonify({"error": "A room with this name is already registered for the building."}), 409
    _emit_campus_stats_updated(building["campus_id"])
    return jsonify({"room": record}), 201


@app.put("/api/admin/rooms/<int:room_id>")
@admin_required
def admin_update_room_api(room_id):
    room = database.find_one("rooms", _admin_management_entity_query({"id": room_id}))
    if not room:
        return jsonify({"error": "Registered room not found."}), 404
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"error": "A JSON request body is required."}), 400
    updates = {}
    if "name" in payload:
        name = payload["name"]
        if not isinstance(name, str) or not name.strip() or len(name.strip()) > 100:
            return jsonify({"error": "Room name is required and must be 100 characters or fewer."}), 400
        name = name.strip()
        name_key = _entity_name_key(name)
        duplicate = database.find_one("rooms", {
            "building_id": room["building_id"],
            "name_key": name_key,
            "id": {"$ne": room_id},
        }, {"id": 1})
        if duplicate:
            return jsonify({"error": "A room with this name is already registered for the building."}), 409
        updates.update({"name": name, "name_key": name_key})
    if "room_type" in payload:
        room_type = payload["room_type"]
        if not isinstance(room_type, str) or not room_type.strip() or len(room_type.strip()) > 80:
            return jsonify({"error": "room_type must be a non-empty string of at most 80 characters."}), 400
        updates["room_type"] = room_type.strip()
    if "capacity" in payload:
        try:
            capacity = int(payload["capacity"])
        except (TypeError, ValueError):
            return jsonify({"error": "Room capacity must be a positive integer."}), 400
        if capacity <= 0:
            return jsonify({"error": "Room capacity must be a positive integer."}), 400
        updates["capacity"] = capacity
    if "floor_id" in payload:
        try:
            floor_id = int(payload["floor_id"])
        except (TypeError, ValueError):
            return jsonify({"error": "floor_id must identify a floor in this building."}), 400
        floor = database.find_one("floors", {
            "$and": [
                {"id": floor_id, "building_id": room["building_id"]},
                _admin_management_entity_query(),
            ],
        }, {"id": 1})
        if not floor:
            return jsonify({"error": "The selected floor does not belong to this building."}), 400
        updates["floor_id"] = floor_id
    try:
        updates.update(optional_fields_from_payload(payload, "room"))
    except ValueError as error:
        return jsonify({"error": str(error)}), 400
    if not updates:
        return jsonify({"error": "Provide a room name, type, capacity, or floor to update."}), 400
    updates["updated_at"] = datetime.now(timezone.utc).isoformat()
    database.update_one("rooms", {"id": room_id}, {"$set": updates})
    _emit_campus_stats_updated(room["campus_id"])
    return jsonify({"room": database.find_one("rooms", {"id": room_id})})


@app.delete("/api/admin/rooms/<int:room_id>")
@admin_required
def admin_delete_room_api(room_id):
    room = database.find_one("rooms", _admin_management_entity_query({"id": room_id}))
    if not room:
        return jsonify({"error": "Registered room not found."}), 404
    references = (
        ("equipment", {"room_id": room_id}),
        ("sensors", {"room_id": room_id}),
        ("maintenance_requests", {"room_id": room_id}),
        ("facility_issues", {"room_id": room_id}),
    )
    if any(database.count(collection, query) for collection, query in references):
        return jsonify({"error": "Room still has linked devices or campus records; reassign them first."}), 409
    database.db.rooms.delete_one({"_id": room_id})
    _emit_campus_stats_updated(room["campus_id"])
    return jsonify({"ok": True, "deleted_id": room_id})


@app.post("/api/admin/buildings/<int:building_id>/equipment")
@admin_required
def admin_add_equipment_api(building_id):
    building = database.find_one(
        "buildings",
        _admin_management_entity_query({"id": building_id}),
        {"id": 1, "campus_id": 1},
    )
    if not building:
        return jsonify({"error": "Registered building not found."}), 404
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"error": "A JSON request body is required."}), 400
    name = payload.get("name")
    equipment_type = payload.get("equipment_type")
    if not isinstance(name, str) or not name.strip() or len(name.strip()) > 120:
        return jsonify({"error": "Equipment name is required and must be 120 characters or fewer."}), 400
    if not isinstance(equipment_type, str) or not equipment_type.strip() or len(equipment_type.strip()) > 80:
        return jsonify({"error": "Equipment type is required and must be 80 characters or fewer."}), 400
    room_id = payload.get("room_id")
    if room_id not in (None, ""):
        try:
            room_id = int(room_id)
        except (TypeError, ValueError):
            return jsonify({"error": "Room ID must be an integer."}), 400
        room = database.find_one(
            "rooms",
            _admin_management_entity_query({"id": room_id, "building_id": building_id}),
            {"id": 1, "floor_id": 1},
        )
        if not room:
            return jsonify({"error": "The selected room does not belong to this building."}), 400
    else:
        room_id = None
    try:
        optional_fields = optional_fields_from_payload(payload, "equipment")
    except ValueError as error:
        return jsonify({"error": str(error)}), 400
    now = datetime.now(timezone.utc).isoformat()
    record = {
        "campus_id": building["campus_id"],
        "building_id": building_id,
        "room_id": room_id,
        "floor_id": room.get("floor_id") if room_id is not None else None,
        "name": name.strip(),
        "equipment_type": equipment_type.strip(),
        **optional_fields,
        "device_id": f"REG-{uuid4().hex[:16].upper()}",
        "status": "Unknown",
        "status_data_source": "No authorized live equipment source recorded",
        "maintenance_status": "Not assessed",
        **_admin_management_record_metadata(building["campus_id"]),
        "created_by": session["user"],
        "created_at": now,
        "updated_at": now,
    }
    record["id"] = database.insert("equipment", record)
    _emit_campus_stats_updated(building["campus_id"])
    return jsonify({"equipment": record}), 201


@app.put("/api/admin/equipment/<int:equipment_id>")
@admin_required
def admin_update_equipment_api(equipment_id):
    equipment = database.find_one("equipment", _admin_management_entity_query({"id": equipment_id}))
    if not equipment:
        return jsonify({"error": "Registered equipment not found."}), 404
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"error": "A JSON request body is required."}), 400
    updates = {}
    for field, limit in (("name", 120), ("equipment_type", 80)):
        if field in payload:
            value = payload[field]
            if not isinstance(value, str) or not value.strip() or len(value.strip()) > limit:
                return jsonify({"error": f"{field} must be a non-empty string of at most {limit} characters."}), 400
            updates[field] = value.strip()
    if "room_id" in payload:
        try:
            room_id = int(payload["room_id"])
        except (TypeError, ValueError):
            return jsonify({"error": "room_id must identify a room in this building."}), 400
        room = database.find_one("rooms", {
            "$and": [
                {"id": room_id, "building_id": equipment["building_id"]},
                _admin_management_entity_query(),
            ],
        }, {"id": 1, "floor_id": 1})
        if not room:
            return jsonify({"error": "The selected room does not belong to this building."}), 400
        updates["room_id"] = room_id
        updates["floor_id"] = room.get("floor_id")
    try:
        updates.update(optional_fields_from_payload(payload, "equipment"))
    except ValueError as error:
        return jsonify({"error": str(error)}), 400
    if not updates:
        return jsonify({"error": "Provide an equipment name, type, or room to update."}), 400
    updates["updated_at"] = datetime.now(timezone.utc).isoformat()
    database.update_one("equipment", {"id": equipment_id}, {"$set": updates})
    _emit_campus_stats_updated(equipment["campus_id"])
    return jsonify({"equipment": database.find_one("equipment", {"id": equipment_id})})


@app.delete("/api/admin/equipment/<int:equipment_id>")
@admin_required
def admin_delete_equipment_api(equipment_id):
    equipment = database.find_one("equipment", _admin_management_entity_query({"id": equipment_id}))
    if not equipment:
        return jsonify({"error": "Registered equipment not found."}), 404
    if database.count("sensors", {"equipment_id": equipment_id}):
        return jsonify({"error": "Equipment still has linked sensors; unlink them before deleting."}), 409
    database.db.equipment.delete_one({"_id": equipment_id})
    _emit_campus_stats_updated(equipment["campus_id"])
    return jsonify({"ok": True, "deleted_id": equipment_id})


@app.get("/api/campuses/<int:campus_id>/sensors")
@login_required
def campus_sensors_api(campus_id):
    summary = campus_summary(campus_id)
    if not summary:
        return jsonify({"error": "Campus not found."}), 404
    building_ids = summary["verified_building_ids"]
    if summary["campus"].get("demo_seed_key") == DEMO_CAMPUS_SEED_KEY:
        building_ids = [
            item["id"] for item in database.find(
                "buildings", {"campus_id": campus_id}, {"id": 1},
            )
        ]
    sensors = database.find("sensors", {"building_id": {"$in": building_ids}}, sort=[("sensor_type", 1)])
    return jsonify([
        sensor for sensor in sensors
        if (
            sensor.get("source") == "Real"
            and is_authorized_sensor(sensor)
            and is_fresh_sensor(sensor)
        )
    ])


@app.get("/api/campuses/<int:campus_id>/twin")
@login_required
def campus_twin_api(campus_id):
    result = campus_twin_data(campus_id)
    return jsonify(result or {"error": "Campus not found"}), 200 if result else 404


@app.get("/api/monitoring/readings")
@login_required
def monitoring_readings_api():
    building_id = request.args.get("building_id", type=int)
    campus_id = request.args.get("campus_id", type=int)
    sensor_type = (request.args.get("sensor_type") or "").strip()
    data_source = (request.args.get("source") or "").strip()
    if data_source and data_source not in {"Real", "Simulated"}:
        return jsonify({"error": "source must be Real or Simulated."}), 400
    start = (request.args.get("start") or "").strip()
    end = (request.args.get("end") or "").strip()
    try:
        if start:
            parsed_start = datetime.fromisoformat(start)
            if len(start) == 10:
                start = parsed_start.isoformat(timespec="seconds")
        if end:
            parsed_end = datetime.fromisoformat(end)
            if len(end) == 10:
                end = parsed_end.replace(hour=23, minute=59, second=59).isoformat(timespec="seconds")
    except ValueError:
        return jsonify({"error": "start and end must be ISO date or datetime values"}), 400
    if start and end and start > end:
        return jsonify({"error": "start must be earlier than end"}), 400

    campuses = database.find("campuses", sort=[("name", 1)])
    if campus_id is None:
        campus_id = session.get("campus_id")
    if campus_id is None and campuses:
        campus_id = campuses[0]["id"]
    campus = campus_summary(campus_id) if campus_id is not None else None
    if campus_id is not None and not campus:
        return jsonify({"error": "Campus not found"}), 404

    campus_building_ids = campus["verified_building_ids"] if campus else []
    sensor_query = {}
    if building_id is not None:
        if building_id not in campus_building_ids:
            return jsonify({"error": "Building is not part of the selected campus."}), 404
        sensor_query["building_id"] = building_id
    else:
        sensor_query["building_id"] = {"$in": campus_building_ids}
    if sensor_type:
        sensor_query["sensor_type"] = sensor_type
    if data_source:
        sensor_query["source"] = data_source
    sensors = database.find("sensors", sensor_query, projection={
        "id": 1, "building_id": 1, "room_id": 1, "sensor_type": 1, "unit": 1,
        "source": 1, "status": 1, "last_seen_at": 1, "external_key": 1,
        "college_entity_id": 1,
    })
    sensors = [
        sensor for sensor in sensors
        if sensor.get("source") != "Real" or is_authorized_sensor(sensor)
    ]
    sensor_by_id = {item["id"]: item for item in sensors}
    reading_query = {"sensor_id": {"$in": list(sensor_by_id)}}
    time_bounds = {}
    if start:
        time_bounds["$gte"] = start
    if end:
        time_bounds["$lte"] = end
    if time_bounds:
        reading_query["recorded_at"] = time_bounds
    limit = min(max(request.args.get("limit", 500, type=int), 1), 1000)
    readings = database.find(
        "sensor_readings", reading_query,
        sort=[("recorded_at", -1)], limit=limit,
    )
    for reading in readings:
        sensor = sensor_by_id.get(reading["sensor_id"], {})
        reading.update({
            "sensor_type": sensor.get("sensor_type"),
            "unit": sensor.get("unit"),
            "building_id": sensor.get("building_id"),
            "room_id": sensor.get("room_id"),
            "source": sensor.get("source", "Simulated"),
            "sensor_status": sensor.get("status", "Unknown"),
            "last_seen_at": sensor.get("last_seen_at"),
            "sensor_key": sensor.get("external_key"),
            "college_entity_id": sensor.get("college_entity_id"),
        })
    return jsonify({
        "readings": readings,
        "source": data_source or "Real and simulated sensor history",
    })


@app.get("/api/analytics/predictions")
@login_required
def analytics_predictions_api():
    building_id = request.args.get("building_id", type=int)
    if building_id is not None:
        building = database.find_one("buildings", {"id": building_id}, {"id": 1, "name": 1})
        if not building:
            return jsonify({"error": "Building not found"}), 404
        buildings = [building]
    else:
        buildings = database.find("buildings", sort=[("name", 1)])

    since = (datetime.utcnow().replace(microsecond=0) - timedelta(days=7)).isoformat()
    forecasts = []
    for building in buildings:
        sensors = database.find("sensors", {"building_id": building["id"]})
        selected = [
            item for item in sensors
            if item.get("sensor_type") in {"Electricity", "Water", "Occupancy"}
        ]
        sensor_by_id = {item["id"]: item for item in selected}
        history = database.find(
            "sensor_readings",
            {"sensor_id": {"$in": list(sensor_by_id)}, "recorded_at": {"$gte": since}},
            sort=[("recorded_at", -1)], limit=5000,
        )
        values_by_type = {}
        for reading in history:
            sensor = sensor_by_id.get(reading["sensor_id"])
            if sensor:
                values_by_type.setdefault(sensor["sensor_type"], []).append(reading["value"])
        for sensor_type in ("Electricity", "Water", "Occupancy"):
            values = values_by_type.get(sensor_type, [])
            if not values:
                continue
            baseline = round(statistics.mean(values), 2)
            spread = statistics.stdev(values) if len(values) > 1 else 0
            enough_history = len(values) >= 24
            forecasts.append({
                "building_id": building["id"],
                "building_name": building["name"],
                "sensor_type": sensor_type,
                "observations": len(values),
                "forecast_next_hour": baseline,
                "range_low": round(max(0, baseline - 1.96 * spread), 2),
                "range_high": round(baseline + 1.96 * spread, 2),
                "model_status": "historical_baseline" if enough_history else "insufficient_history",
                "model_label": (
                    "Historical mean baseline; not a trained ML model"
                    if enough_history else
                    "Demonstration only: insufficient historical readings for a validated ML model"
                ),
            })

    maintenance = refresh_predictions() if session.get("role") == "Administrator" else []
    return jsonify({
        "forecast_period": "Next hour",
        "forecasts": forecasts,
        "maintenance": maintenance,
        "source": "Historical baseline, not a trained forecasting model",
    })


@app.get("/api/campuses/<int:campus_id>/alerts")
@login_required
def campus_alerts_api(campus_id):
    summary = campus_summary(campus_id)
    if not summary:
        return jsonify({"error": "Campus not found."}), 404
    building_ids = summary["verified_building_ids"]
    visible_query = _visible_alert_query(session["user"], session.get("role"))
    if summary["campus"].get("demo_seed_key") == DEMO_CAMPUS_SEED_KEY:
        building_ids = [
            item["id"] for item in database.find(
                "buildings", {"campus_id": campus_id}, {"id": 1},
            )
        ]
        visible_query = {"$or": [
            {"data_source": DEMO_DATA_SOURCE},
            visible_query,
        ]}
    return jsonify(_alerts_with_details(database.find(
        "alerts",
        {"$and": [
            {"building_id": {"$in": building_ids}},
            visible_query,
        ]},
        sort=[("created_at", -1)],
    )))


@app.get("/api/campuses/<int:campus_id>/analytics")
@login_required
def campus_analytics_api(campus_id):
    result = campus_summary(campus_id)
    if not result:
        return jsonify({"error": "Campus not found"}), 404
    verified_ids = set(result["verified_building_ids"])
    return jsonify({
        "metrics": result["metrics"],
        "buildings": [
            {"name": item["name"], "status": item["status"], "health_score": item["health_score"]}
            for item in result["buildings"] if item["id"] in verified_ids
        ],
    })


@app.post("/api/campuses")
@admin_required
def create_campus_api():
    payload = request.get_json(silent=True) or request.form
    required = ["name", "city", "state", "country"]
    if any(not payload.get(field) for field in required):
        return jsonify({"error": "name, city, state and country are required"}), 400
    latitude = longitude = None
    if payload.get("latitude") not in (None, "") or payload.get("longitude") not in (None, ""):
        try:
            latitude = float(payload.get("latitude"))
            longitude = float(payload.get("longitude"))
        except (TypeError, ValueError):
            return jsonify({"error": "latitude and longitude must both be valid numbers"}), 400
        if not -90 <= latitude <= 90 or not -180 <= longitude <= 180:
            return jsonify({"error": "latitude or longitude is outside its valid range"}), 400
    name = str(payload.get("name")).strip()
    city = str(payload.get("city")).strip()
    state = str(payload.get("state")).strip()
    college_key = database.make_college_key(name, city, state)
    if database.find_one("campuses", {"college_key": college_key}, {"id": 1}):
        return jsonify({"error": "A campus with this name and location is already registered."}), 409
    try:
        campus_id = database.insert("campuses", {
            "name": name,
            "university": payload.get("university"),
            "address": payload.get("address"),
            "city": city,
            "state": state,
            "country": payload.get("country"),
            "latitude": latitude,
            "longitude": longitude,
            "college_key": college_key,
            "status": "Online",
            "data_classification": "unverified_user_submitted",
            "verification_status": "Unverified",
            "data_source": "User-submitted campus details; not independently verified",
            "created_at": datetime.utcnow().isoformat(),
        })
    except DuplicateKeyError:
        return jsonify({"error": "A campus with this name and location is already registered."}), 409
    database.update_one(
        "campuses", {"id": campus_id},
        {"$set": {"college_id": f"campus-{campus_id}"}},
    )
    return jsonify(database.find_one("campuses", {"id": campus_id})), 201


@app.post("/api/campuses/<int:campus_id>/select")
@login_required
def select_campus(campus_id):
    if not database.find_one("campuses", {"id": campus_id}, {"id": 1}):
        return jsonify({"error": "Campus not found"}), 404
    session["campus_id"] = campus_id
    return jsonify(campus_twin_data(campus_id))


@app.get("/reports/csv")
@login_required
def report_csv():
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["Verified building", "Category", "Live status", "Live health score", "Capacity"])
    verified_buildings = []
    for campus in database.find("campuses", projection={"id": 1}):
        summary = campus_summary(campus["id"])
        if summary:
            verified_ids = set(summary["verified_building_ids"])
            verified_buildings.extend(
                building for building in summary["buildings"]
                if building["id"] in verified_ids
            )
    for building in verified_buildings:
        writer.writerow([
            building["name"],
            building.get("category") or "Information Not Available",
            building.get("status") or "Unknown",
            building.get("health_score") if building.get("health_score") is not None else "Data Not Available",
            building.get("capacity") if building.get("capacity") is not None else "Information Not Available",
        ])
    if not verified_buildings:
        writer.writerow(["Information Not Available", "", "", "", ""])
    return Response(output.getvalue(), mimetype="text/csv", headers={"Content-Disposition": "attachment; filename=smart-campus-report.csv"})


@app.get("/reports/pdf")
@login_required
def report_pdf():
    report = dashboard_data()
    lines = [
        "Digital Twin Smart Campus Report",
        "",
        f"Generated: {datetime.now().astimezone().strftime('%Y-%m-%d %H:%M %Z')}",
        f"Buildings: {report['metrics']['buildings']}",
        f"Active sensors: {report['metrics']['sensors']}",
        f"Energy load: {report['metrics']['energy'] if report['metrics']['energy'] is not None else 'Data Not Available'} kWh",
        f"Water flow: {report['metrics']['water'] if report['metrics']['water'] is not None else 'Data Not Available'} L",
        f"Average temperature: {report['metrics']['temperature'] if report['metrics']['temperature'] is not None else 'Data Not Available'} C",
        f"Open alerts: {report['metrics']['alerts']}",
    ]
    commands = ["BT", "/F1 14 Tf", "50 760 Td"]
    for index, line in enumerate(lines):
        if index:
            commands.append("0 -22 Td")
        escaped = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        commands.append(f"({escaped}) Tj")
    commands.append("ET")
    stream = "\n".join(commands).encode("latin-1", "replace")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
    ]
    pdf = b"%PDF-1.4\n"
    offsets = []
    for index, obj in enumerate(objects, 1):
        offsets.append(len(pdf))
        pdf += f"{index} 0 obj\n".encode() + obj + b"\nendobj\n"
    xref = len(pdf)
    pdf += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    pdf += b"".join(f"{offset:010d} 00000 n \n".encode() for offset in offsets)
    pdf += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF".encode()
    return Response(pdf, mimetype="application/pdf", headers={"Content-Disposition": "attachment; filename=smart-campus-report.pdf"})


@app.get("/health")
def health():
    integrations = integration_status()
    return jsonify({
        "status": "ok",
        "service": "digital-twin-smart-campus",
        "mqtt": _mqtt_status,
        "sensor_data_status": integrations["sensor_status"],
        "authorized_sensors": integrations["authorized_sensors"],
        "fresh_sensors": integrations["fresh_sensors"],
        "sensor_sources": {
            "real": database.count("sensors", {"source": "Real"}),
            "simulated": database.count("sensors", {"source": "Simulated"}),
        },
    })


@socketio.on("subscribe_campus")
def subscribe_campus(payload):
    if not session.get("user"):
        disconnect()
        return
    try:
        campus_id = int((payload or {}).get("campus_id"))
    except (TypeError, ValueError):
        return
    if not database.find_one("campuses", {"id": campus_id}, {"id": 1}):
        return
    join_room(f"campus:{campus_id}")
    snapshot = campus_twin_data(campus_id)
    if snapshot:
        socketio.emit("campus_twin_snapshot", snapshot, to=request.sid)


@socketio.on("connect")
def authenticated_socket_connect(auth=None):
    username = session.get("user")
    if not username:
        return False
    join_room(f"user:{username}")


def _set_mqtt_status(status):
    global _mqtt_status
    _mqtt_status = status


if os.getenv("MQTT_ENABLED", "false").lower() == "true":
    _mqtt_status = "connecting"
    try:
        start_mqtt_consumer(_process_hardware_reading, _set_mqtt_status)
    except (OSError, RuntimeError, ValueError):
        _mqtt_status = "error"
        logger.exception("MQTT is enabled but the consumer could not start.")


if __name__ == "__main__":
    socketio.run(
        app, host="0.0.0.0", port=int(os.getenv("PORT", 5000)),
        debug=os.getenv("FLASK_ENV") != "production", allow_unsafe_werkzeug=True,
    )
