import os
import re
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

from pymongo import MongoClient, ReturnDocument, UpdateOne
from werkzeug.security import generate_password_hash

BASE_DIR = Path(__file__).resolve().parent
SQLITE_PATH = Path(os.getenv("CAMPUS_DB", BASE_DIR / "database" / "campus.db"))
MONGODB_URI = os.getenv("MONGODB_URI", "mongodb://127.0.0.1:27017")
MONGODB_DB = os.getenv("MONGODB_DB", "smart_campus")

_client = MongoClient(MONGODB_URI)
db = _client[MONGODB_DB]

BUILDINGS = [
    ("Main Building", "Academic", 4, 420, 18.52, 42.18),
    ("Innovation Labs", "Academic", 3, 260, 34.80, 32.20),
    ("Central Library", "Learning", 3, 380, 12.35, 47.70),
    ("Auditorium", "Events", 2, 900, 22.40, 62.50),
    ("Canteen", "Services", 1, 240, 28.85, 70.20),
    ("North Parking", "Mobility", 1, 180, 8.40, 78.70),
    ("Sports Ground", "Recreation", 1, 500, 10.20, 18.60),
    ("Admin Block", "Administration", 3, 180, 40.65, 70.00),
    ("Student Hostel", "Residential", 5, 720, 35.20, 12.50),
    ("Smart Energy Center", "Infrastructure", 2, 100, 68.50, 44.20),
]

SENSOR_TYPES = [
    ("Temperature", "C", 18, 32), ("Humidity", "%", 35, 78),
    ("Air Quality", "AQI", 20, 120), ("CO2", "ppm", 420, 1250),
    ("Electricity", "kWh", 4, 65), ("Water", "L", 10, 240),
    ("Occupancy", "people", 0, 160), ("Light Level", "lux", 120, 720),
    ("Noise", "dB", 28, 82), ("Solar Generation", "kWh", 0, 48),
]

DEFAULT_CAMPUS_DATA = [
    ("Smart Campus Development Demo", "Development demo", "Not applicable", "Development environment", "Not applicable", "Simulation", None, None),
]

COLLECTIONS = (
    "users", "campuses", "buildings", "rooms", "sensors", "sensor_readings",
    "energy_consumption", "water_consumption", "alerts", "equipment",
    "maintenance_predictions", "facility_issues", "maintenance_events",
    "floors", "data_sources", "maintenance_requests", "project_info",
    "college_directory", "departments", "students", "faculty", "academic_classes",
    "class_enrollments", "attendance", "assignments", "assignment_submissions",
    "exam_results", "timetables", "academic_suggestions", "campus_facilities",
    "security_devices", "security_events", "security_incidents",
)


def _indexes():
    db.users.create_index("username", unique=True)
    db.campuses.create_index([("name", 1)])
    db.campuses.create_index([("state", 1), ("city", 1)])
    db.campuses.create_index("college_id", unique=True, sparse=True)
    db.campuses.create_index("college_key", unique=True, sparse=True)
    existing_osm_index = db.campuses.index_information().get("osm_college_identity_unique")
    if (
        existing_osm_index
        and existing_osm_index.get("key") == [("osm_type", 1), ("osm_id", 1)]
        and existing_osm_index.get("partialFilterExpression", {}).get("osm_id") == {"$type": "long"}
    ):
        db.campuses.drop_index("osm_college_identity_unique")
    db.campuses.create_index(
        [("osm_type", 1), ("osm_id", 1)],
        name="osm_college_identity_unique",
        unique=True,
        partialFilterExpression={
            "osm_type": {"$type": "string"},
            "osm_id": {"$exists": True},
        },
    )
    db.buildings.create_index([("campus_id", 1), ("name", 1)])
    db.buildings.create_index(
        [("campus_id", 1), ("name_key", 1)],
        name="registered_building_name_unique",
        unique=True,
        partialFilterExpression={"name_key": {"$type": "string"}},
    )
    db.floors.create_index([("building_id", 1), ("floor_number", 1)], unique=True)
    db.rooms.create_index([("building_id", 1), ("name", 1)])
    db.rooms.create_index(
        [("building_id", 1), ("name_key", 1)],
        name="registered_room_name_unique",
        unique=True,
        partialFilterExpression={"name_key": {"$type": "string"}},
    )
    db.rooms.create_index(
        [("building_id", 1), ("room_number_key", 1)],
        name="infrastructure_import_room_number_key_unique",
        unique=True,
        partialFilterExpression={"room_number_key": {"$type": "string"}},
    )
    db.rooms.create_index([("floor_id", 1)])
    db.data_sources.create_index([("campus_id", 1), ("status", 1)])
    db.data_sources.create_index(
        "source_key",
        name="infrastructure_source_key_unique",
        unique=True,
        partialFilterExpression={"source_key": {"$type": "string"}},
    )
    db.sensors.create_index([("building_id", 1), ("sensor_type", 1)])
    db.sensors.create_index([("status", 1), ("sensor_type", 1)])
    legacy_sensor_key_index = db.sensors.index_information().get("source_1_external_key_1")
    if legacy_sensor_key_index and legacy_sensor_key_index.get("sparse"):
        db.sensors.drop_index("source_1_external_key_1")
    db.sensors.create_index(
        [("source", 1), ("external_key", 1)],
        name="real_sensor_external_key_unique",
        unique=True,
        partialFilterExpression={
            "source": "Real",
            "external_key": {"$type": "string"},
        },
    )
    db.sensor_readings.create_index([("sensor_type", 1), ("recorded_at", 1)])
    db.sensor_readings.create_index([("sensor_id", 1), ("recorded_at", 1)])
    db.sensor_readings.create_index([("data_source", 1), ("recorded_at", 1)])
    db.alerts.create_index([("status", 1), ("created_at", -1)])
    db.alerts.create_index([("sensor_id", 1), ("status", 1)])
    db.equipment.create_index([("building_id", 1)])
    db.equipment.create_index([("room_id", 1)])
    db.equipment.create_index(
        "import_key",
        name="infrastructure_import_identity_unique",
        unique=True,
        partialFilterExpression={"import_key": {"$type": "string"}},
    )
    db.maintenance_predictions.create_index([("equipment_id", 1), ("predicted_at", -1)])
    db.facility_issues.create_index([("reporter_username", 1), ("created_at", -1)])
    db.maintenance_requests.create_index([("status", 1), ("created_at", -1)])
    db.maintenance_requests.create_index([("campus_id", 1), ("status", 1), ("created_at", -1)])
    db.maintenance_requests.create_index([("assigned_to", 1), ("status", 1)])
    db.maintenance_events.create_index([("building_id", 1), ("created_at", -1)])
    db.maintenance_events.create_index([("maintenance_request_id", 1), ("created_at", -1)])
    db.college_directory.create_index("college_key", unique=True)
    db.college_directory.create_index([("city", 1), ("name", 1)])
    db.college_directory.create_index([("city", 1), ("category", 1), ("name", 1)])
    for collection in COLLECTIONS:
        db[collection].create_index(
            "demo_seed_key",
            name="demo_seed_key_unique",
            unique=True,
            sparse=True,
        )
    db.students.create_index("username", unique=True, sparse=True)
    db.faculty.create_index("username", unique=True, sparse=True)
    db.academic_classes.create_index([("campus_id", 1), ("faculty_id", 1)])
    db.class_enrollments.create_index(
        [("class_id", 1), ("student_id", 1)],
        unique=True,
    )
    db.attendance.create_index([("class_id", 1), ("student_id", 1), ("session_date", 1)], unique=True)
    db.assignments.create_index([("class_id", 1), ("due_at", 1)])
    db.assignment_submissions.create_index(
        [("assignment_id", 1), ("student_id", 1)],
        unique=True,
    )
    db.exam_results.create_index([("student_id", 1), ("semester", 1)])
    db.timetables.create_index([("class_id", 1), ("day_of_week", 1), ("start_time", 1)])
    db.security_devices.create_index([("campus_id", 1), ("device_type", 1)])
    db.security_events.create_index([("campus_id", 1), ("occurred_at", -1)])
    db.security_incidents.create_index([("campus_id", 1), ("status", 1)])


def init_db():
    _client.admin.command("ping")
    _indexes()
    db.project_info.update_one(
        {"project_key": "digital_twin_for_smart_campus"},
        {"$set": {
            "project_key": "digital_twin_for_smart_campus",
            "name": "Digital Twin for Smart Campus",
            "mongodb_database": MONGODB_DB,
            "status": "Connected",
            "updated_at": datetime.utcnow().isoformat(),
        }, "$unset": {"mongodb_uri": ""}},
        upsert=True,
    )
    migration_complete = db.migrations.find_one({"_id": "sqlite"})
    has_legacy_data = SQLITE_PATH.is_file() and _sqlite_has_campuses()
    if has_legacy_data and not migration_complete and db.campuses.count_documents({}) == 0:
        migrate_from_sqlite()
        db.migrations.update_one(
            {"_id": "sqlite"},
            {"$set": {"completed_at": datetime.utcnow().isoformat()}},
            upsert=True,
        )
    elif db.campuses.count_documents({}) == 0:
        pass
    known_college_keys = {
        campus["college_key"]: campus.get("id")
        for campus in db.campuses.find(
            {"college_key": {"$exists": True}},
            {"id": 1, "college_key": 1},
        )
    }
    for campus in db.campuses.find(
        {},
        {"id": 1, "name": 1, "city": 1, "state": 1, "college_id": 1, "college_key": 1, "osm_type": 1, "osm_id": 1},
    ).sort("id", 1):
        updates = {}
        if not campus.get("college_id") and campus.get("id") is not None:
            updates["college_id"] = (
                f"osm-{campus['osm_type']}-{campus['osm_id']}"
                if campus.get("osm_type") and campus.get("osm_id") is not None
                else f"campus-{campus['id']}"
            )
        if not campus.get("college_key") and campus.get("name"):
            key = make_college_key(
                campus["name"], campus.get("city", ""), campus.get("state", ""),
            )
            duplicate_id = known_college_keys.get(key)
            if duplicate_id is not None:
                updates["duplicate_of"] = duplicate_id
            else:
                updates["college_key"] = key
                known_college_keys[key] = campus.get("id")
        if updates:
            db.campuses.update_one({"_id": campus["_id"]}, {"$set": updates})
    _ensure_user_bootstrap()
    from services.demo_data import ensure_demo_data
    ensure_demo_data()
    db.sensors.update_many(
        {"data_classification": {"$exists": False}},
        {"$set": {
            "data_classification": "simulated_demo",
            "verification_status": "Unverified",
            "data_source": "Development simulator seed; not verified college infrastructure",
        }},
    )
    db.buildings.update_many(
        {"verification_status": {"$exists": False}},
        {"$set": {
            "data_classification": "simulated_demo",
            "verification_status": "Unverified",
            "data_source": "Unverified legacy/development layout",
        }},
    )
    db.rooms.update_many(
        {"verification_status": {"$exists": False}},
        {"$set": {
            "data_classification": "simulated_demo",
            "verification_status": "Unverified",
            "data_source": "Unverified legacy/development layout",
        }},
    )
    db.equipment.update_many(
        {
            "data_classification": {"$exists": False},
            "$or": [
                {"source": {"$exists": False}},
                {"source": "Simulated"},
            ],
        },
        {"$set": {
            "data_classification": "simulated_demo",
            "verification_status": "Unverified",
            "data_source": "Unverified legacy/development equipment",
        }},
    )
    db.campuses.update_many(
        {"source": {"$exists": False}},
        {"$set": {"source": "Simulated", "data_source": "Simulated"}},
    )
    db.sensor_readings.update_many(
        {"data_source": {"$exists": False}},
        {"$set": {"data_source": "Simulated"}},
    )
    
    #_ensure_monitoring_sensors()


def _sqlite_has_campuses():
    connection = sqlite3.connect(SQLITE_PATH)
    try:
        exists = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'campuses'"
        ).fetchone()
        return bool(exists and connection.execute("SELECT COUNT(*) FROM campuses").fetchone()[0])
    finally:
        connection.close()


def migrate_from_sqlite():
    """Idempotently copy the legacy SQLite dataset into an empty MongoDB database."""
    if not SQLITE_PATH.is_file():
        return
    connection = sqlite3.connect(SQLITE_PATH)
    try:
        connection.row_factory = sqlite3.Row
        tables = {row[0] for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        )}
        sensor_types = {
            row["id"]: row["sensor_type"]
            for row in connection.execute("SELECT id, sensor_type FROM sensors")
        } if "sensors" in tables else {}
        for name in COLLECTIONS:
            if name not in tables:
                continue
            cursor = connection.execute(f'SELECT * FROM "{name}"')
            batch = []
            while rows := cursor.fetchmany(1000):
                for source in rows:
                    document = dict(source)
                    if name == "sensor_readings":
                        document["sensor_type"] = sensor_types.get(document["sensor_id"])
                    if "id" in document:
                        document["_id"] = document["id"]
                    batch.append(document)
                if batch:
                    _upsert_migrated_batch(name, batch)
                    batch = []
    finally:
        connection.close()
    _sync_counters()
    _ensure_user_bootstrap()
    _indexes()


def _upsert_migrated_batch(name, documents):
    operations = [
        UpdateOne(
            {"_id": document["_id"]},
            {"$set": {key: value for key, value in document.items() if key != "_id"}},
            upsert=True,
        )
        for document in documents
    ]
    db[name].bulk_write(operations, ordered=False)


def _sync_counters():
    for name in COLLECTIONS:
        if name == "sensor_readings":
            continue
        largest = db[name].find_one(sort=[("id", -1)], projection={"id": 1})
        if largest:
            db.counters.update_one(
                {"_id": name}, {"$max": {"value": largest["id"]}}, upsert=True
            )


def _ensure_user_bootstrap():
    db.users.delete_many({"role": "Student"})
    username = os.getenv("INITIAL_ADMIN_USERNAME", "").strip()
    password = os.getenv("INITIAL_ADMIN_PASSWORD", "")
    if bool(username) != bool(password):
        raise RuntimeError(
            "Set both INITIAL_ADMIN_USERNAME and INITIAL_ADMIN_PASSWORD to bootstrap an administrator."
        )
    if username and len(password) < 12:
        raise RuntimeError("INITIAL_ADMIN_PASSWORD must contain at least 12 characters.")
    if username:
        db.users.update_one(
            {"username": username},
            {"$setOnInsert": {
                "id": next_id("users"),
                "username": username,
                "password_hash": generate_password_hash(password),
                "role": "Administrator",
            }},
            upsert=True,
        )
    faculty = db.users.find_one({"username": "faculty"}, {"assigned_room_ids": 1})
    if faculty and not faculty.get("assigned_room_ids"):
        first_campus = db.campuses.find_one(sort=[("id", 1)], projection={"id": 1})
        if first_campus:
            building_ids = [
                item["id"]
                for item in db.buildings.find(
                    {"campus_id": first_campus["id"], "category": {"$in": ["Academic", "Learning"]}},
                    {"id": 1},
                )
            ]
            room_ids = [
                item["id"]
                for item in db.rooms.find(
                    {"building_id": {"$in": building_ids}, "room_type": "Classroom"},
                    {"id": 1},
                )
            ]
            db.users.update_one(
                {"username": "faculty"},
                {"$set": {"assigned_room_ids": room_ids}},
            )


def _seed_data():
    for values in DEFAULT_CAMPUS_DATA:
        campus_id = insert("campuses", {
            "name": values[0], "university": values[1], "address": values[2],
            "city": values[3], "state": values[4], "country": values[5],
            "latitude": values[6], "longitude": values[7], "status": "Online",
            "data_classification": "simulated_demo",
            "verification_status": "Unverified",
            "data_source": "Development simulator seed; not verified college infrastructure",
            "created_at": datetime.utcnow().isoformat(),
        })
        seed_campus(campus_id)
    _ensure_user_bootstrap()


def seed_campus(campus_id):
    if count("buildings", {"campus_id": campus_id}):
        return
    for name, category, floors, capacity, map_x, map_y in BUILDINGS:
        building_id = insert("buildings", {
            "campus_id": campus_id, "name": name, "category": category,
            "floors": floors, "capacity": capacity, "map_x": map_x, "map_y": map_y,
            "data_classification": "simulated_demo",
            "verification_status": "Unverified",
            "data_source": "Synthetic development layout",
            "status": "Normal", "health_score": 92,
            "created_at": datetime.utcnow().isoformat(),
        })
        for room_number in range(1, min(floors + 2, 4)):
            room_id = insert("rooms", {
                "building_id": building_id, "name": f"{name[:3].upper()}-{room_number:02d}",
                "room_type": "Classroom" if room_number > 1 else "Control Room",
                "capacity": max(30, capacity // (floors + 2)),
                "occupancy": 0, "lights_on": 1, "fans_on": 0,
                "projector_on": 0, "ac_on": 0,
                "data_classification": "simulated_demo",
                "verification_status": "Unverified",
                "data_source": "Synthetic development layout",
            })
            for sensor_type, unit, _, _ in SENSOR_TYPES:
                insert("sensors", {
                    "building_id": building_id, "room_id": room_id,
                    "sensor_type": sensor_type, "unit": unit, "status": "Online",
                    "last_value": 0, "updated_at": datetime.utcnow().isoformat(),
                    "source": "Simulated", "data_source": "Simulated",
                })
        for equipment_name, equipment_type in (
            ("Climate system", "Air Conditioner"), ("Power backup", "Generator")
        ):
            insert("equipment", {
                "building_id": building_id, "name": equipment_name,
                "equipment_type": equipment_type, "age_years": 2 + building_id % 8,
                "operating_hours": 1200 + building_id * 230, "health_score": 90,
                "data_classification": "simulated_demo",
                "verification_status": "Unverified",
                "data_source": "Synthetic development layout",
            })


MONITORING_SIGNAL_TYPES = (
    ("Water Leak", "boolean"),
    ("Smoke", "boolean"),
    ("Fire", "boolean"),
    ("Door Open", "boolean"),
    ("Power Status", "boolean"),
    ("Light Status", "boolean"),
    ("Fan Status", "boolean"),
    ("Projector Status", "boolean"),
    ("Equipment Fault", "boolean"),
)


def _ensure_monitoring_sensors():
    now = datetime.utcnow().isoformat()
    existing = {
        (sensor.get("room_id"), sensor.get("sensor_type"))
        for sensor in find("sensors", {"source": "Simulated"}, {"room_id": 1, "sensor_type": 1})
    }
    for room in find("rooms"):
        for sensor_type, unit in MONITORING_SIGNAL_TYPES:
            key = (room["id"], sensor_type)
            if key in existing:
                continue
            insert("sensors", {
                "building_id": room["building_id"],
                "room_id": room["id"],
                "sensor_type": sensor_type,
                "unit": unit,
                "status": "Online",
                "last_value": 0,
                "updated_at": now,
                "source": "Simulated",
                "data_source": "Simulated",
            })
            existing.add(key)


def seed_history():
    raise RuntimeError("Synthetic sensor history seeding is disabled.")

def add_verified_sir_mvit():
    existing = db.campuses.find_one({
        "college_entity_id": {
            "$in": ["Q7528280", "sir-mvit"]
        }
    })

    if existing:
        db.campuses.update_one(
            {"id": existing["id"]},
            {"$set": {
                "college_entity_id": "Q7528280",
                "official_source_url": "https://www.sirmvit.edu/",
                "college_id": f"campus-{existing['id']}",
                "college_key": make_college_key(
                    existing.get("name", "Sir M. Visvesvaraya Institute of Technology"),
                    existing.get("city", "Bengaluru"),
                    existing.get("state", "Karnataka"),
                ),
            }}
        )
        return existing["id"]

    campus_id = insert("campuses", {
        "name": "Sir M. Visvesvaraya Institute of Technology",
        "university": "Visvesvaraya Technological University",
        "address": "Krishnadevaraya Nagar, Hunasamaranahalli, Off International Airport Road",
        "city": "Bengaluru",
        "state": "Karnataka",
        "country": "India",
        "latitude": 13.1525,
        "longitude": 77.6095,
        "status": "Institution Verified",
        "source": "Official College Website",
        "data_source": "Official institution information",
        "verification_status": "Verified",
        "data_classification": "institution_identity_only",
        "college_entity_id": "Q7528280",
        "established_year": 1986,
        "campus_area_acres": 133,
        "website": "https://www.sirmvit.edu/",
        "official_source_url": "https://www.sirmvit.edu/",
        "live_sensor_count": 0,
        "created_at": datetime.utcnow().isoformat(),
    })
    db.campuses.update_one(
        {"id": campus_id},
        {"$set": {
            "college_id": f"campus-{campus_id}",
            "college_key": make_college_key(
                "Sir M. Visvesvaraya Institute of Technology",
                "Bengaluru",
                "Karnataka",
            ),
        }},
    )

    return campus_id


def make_college_key(name, city, state):
    return "|".join(
        re.sub(r"[^a-z0-9]", "", str(value).casefold())
        for value in (name, city, state)
    )

def next_id(collection):
    result = db.counters.find_one_and_update(
        {"_id": collection},
        {"$inc": {"value": 1}},
        upsert=True,
        return_document=ReturnDocument.AFTER,
    )
    return result["value"]


def insert(collection, document):
    record = dict(document)
    if "id" not in record:
        record["id"] = next_id(collection)
    record["_id"] = record["id"]
    db[collection].insert_one(record)
    return record["id"]


def insert_if_absent(collection, identity_query, document):
    """Idempotently insert by natural identity without ever updating a match."""
    record = dict(document)
    if "id" not in record:
        record["id"] = next_id(collection)
    record.setdefault("_id", record["id"])
    result = db[collection].update_one(
        _storage_query(identity_query),
        {"$setOnInsert": record},
        upsert=True,
    )
    return result.upserted_id


def find(collection, query=None, projection=None, sort=None, limit=0):
    cursor = db[collection].find(_storage_query(query or {}), projection)
    if sort:
        cursor = cursor.sort(sort)
    if limit:
        cursor = cursor.limit(limit)
    return [_public_document(document) for document in cursor]


def find_one(collection, query=None, projection=None):
    document = db[collection].find_one(_storage_query(query or {}), projection)
    return _public_document(document) if document else None


def count(collection, query=None):
    return db[collection].count_documents(_storage_query(query or {}))


def update_one(collection, query, update):
    return db[collection].update_one(_storage_query(query), update)


def upsert_one(collection, query, update):
    """Apply an idempotent MongoDB upsert through the shared storage helper."""
    return db[collection].update_one(_storage_query(query), update, upsert=True)


def bulk_update(collection, operations):
    if not operations:
        return None
    return db[collection].bulk_write(
        [UpdateOne(_storage_query(query), update) for query, update in operations],
        ordered=False,
    )


def insert_many(collection, documents):
    if documents:
        return db[collection].insert_many(documents, ordered=False)
    return None


def aggregate(collection, pipeline):
    return [_public_document(document) for document in db[collection].aggregate(pipeline)]


def _storage_query(query):
    translated = {}
    for key, value in query.items():
        if key == "id":
            translated["_id"] = value
        elif key in {"$and", "$or", "$nor"}:
            translated[key] = [_storage_query(item) for item in value]
        else:
            translated[key] = value
    return translated


def _public_document(document):
    document.pop("_id", None)
    return document


def close():
    _client.close()
