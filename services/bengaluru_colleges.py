import re
from datetime import datetime, timezone

from pymongo.errors import DuplicateKeyError

import database

COLLEGE_CATEGORIES = ("Engineering", "University/Degree", "PU College")
DIRECTORY_MIGRATION_KEY = "bengaluru-college-directory-v2"

BENGALURU_COLLEGE_CATALOG = (
    ("Sir M. Visvesvaraya Institute of Technology (Sir MVIT)", "Engineering", ("Sir M. Visvesvaraya Institute of Technology",)),
    ("R.V. College of Engineering", "Engineering", ("RV College of Engineering",)),
    ("B.M.S. College of Engineering", "Engineering", ("BMS College of Engineering",)),
    ("Ramaiah Institute of Technology", "Engineering", ()),
    ("PES University", "Engineering", ()),
    ("Bangalore Institute of Technology", "Engineering", ()),
    ("Dayananda Sagar College of Engineering", "Engineering", ()),
    ("Nitte Meenakshi Institute of Technology", "Engineering", ()),
    ("Cambridge Institute of Technology", "Engineering", ()),
    ("MVJ College of Engineering", "Engineering", ()),
    ("New Horizon College of Engineering", "Engineering", ()),
    ("CMR Institute of Technology", "Engineering", ()),
    ("Dr. Ambedkar Institute of Technology", "Engineering", ()),
    ("IIIT Bangalore", "Engineering", ()),
    ("Christ University", "University/Degree", ()),
    ("Jain University", "University/Degree", ()),
    ("Bangalore University", "University/Degree", ()),
    ("St. Joseph's University", "University/Degree", ()),
    ("Mount Carmel College", "University/Degree", ()),
    ("NMKRV College for Women", "University/Degree", ()),
    ("Vijaya College", "University/Degree", ()),
    ("National College", "University/Degree", ()),
    ("MES College", "University/Degree", ()),
    ("Seshadripuram College", "University/Degree", ("Sheshadripuram College",)),
)


def _name_key(name):
    return re.sub(r"[^a-z0-9]", "", str(name).casefold())


def _find_campus(name, aliases=()):
    candidates = {_name_key(name), *(_name_key(alias) for alias in aliases)}
    for campus in database.find(
        "campuses",
        {"city": {"$regex": "^Bengaluru$", "$options": "i"}},
        sort=[("id", 1)],
    ):
        if _name_key(campus.get("name", "")) in candidates:
            return campus
    return None


def _archive_unlisted_colleges(expected_keys, timestamp):
    for record in database.find(
        "college_directory",
        {"college_key": {"$nin": expected_keys}},
    ):
        updates = {
            "is_active": False,
            "status": "Archived",
            "archive_reason": "Not included in the requested Bengaluru college directory.",
            "archived_at": timestamp,
        }
        database.update_one(
            "college_directory",
            {"id": record["id"]},
            {"$set": updates},
        )
        campus_id = record.get("campus_id")
        if campus_id is not None:
            database.update_one(
                "campuses",
                {"id": campus_id},
                {"$set": updates},
            )


def ensure_bengaluru_college_directory():
    timestamp = datetime.now(timezone.utc).isoformat()
    expected_keys = []

    for name, category, aliases in BENGALURU_COLLEGE_CATALOG:
        key = database.make_college_key(name, "Bengaluru", "Karnataka")
        expected_keys.append(key)
        directory_record = database.find_one("college_directory", {"college_key": key})
        campus = _find_campus(name, aliases)
        if campus is None:
            try:
                campus_id = database.insert("campuses", {
                    "name": name,
                    "address": "Bengaluru, Karnataka",
                    "city": "Bengaluru",
                    "state": "Karnataka",
                    "country": "India",
                    "college_key": key,
                    "source": "User-provided college list",
                    "data_source": "User-provided college list; not independently verified",
                    "data_classification": "unverified_directory",
                    "verification_status": "Unverified",
                    "is_active": True,
                    "created_at": timestamp,
                })
            except DuplicateKeyError:
                campus = database.find_one("campuses", {"college_key": key})
                if not campus:
                    raise
            else:
                campus = {"id": campus_id, "name": name}
                database.update_one(
                    "campuses",
                    {"id": campus_id},
                    {"$set": {"college_id": f"campus-{campus_id}"}},
                )

        campus_id = campus["id"]
        if not campus.get("college_key"):
            database.update_one("campuses", {"id": campus_id}, {"$set": {"college_key": key}})

        verified = (
            campus.get("verification_status") == "Verified"
            and isinstance(campus.get("official_source_url"), str)
            and campus["official_source_url"].startswith("https://")
        )
        directory_id = (
            directory_record.get("id")
            if directory_record and directory_record.get("id") is not None
            else database.next_id("college_directory")
        )
        defaults = {
            "id": directory_id,
            "campus_id": campus_id,
            "name": name,
            "category": category,
            "city": "Bengaluru",
            "state": "Karnataka",
            "country": "India",
            "college_key": key,
            "directory_source": "User-provided college list",
            "source": campus.get("source") if verified else "User-provided college list",
            "verification_status": "Verified" if verified else "Unverified",
            "data_classification": "verified_external" if verified else "unverified_directory",
            "address": campus.get("address") or "Bengaluru, Karnataka",
            "created_at": timestamp,
        }
        if directory_record is None:
            try:
                database.insert("college_directory", defaults)
            except DuplicateKeyError:
                directory_record = database.find_one("college_directory", {"college_key": key})
                if not directory_record:
                    raise
        if directory_record is not None:
            missing = {
                field: value
                for field, value in defaults.items()
                if directory_record.get(field) is None
            }
            if not directory_record.get("category") in COLLEGE_CATEGORIES:
                missing["category"] = category
            if missing:
                database.update_one(
                    "college_directory",
                    {"college_key": key},
                    {"$set": missing},
                )

    migration = database.db.migrations.find_one({"_id": DIRECTORY_MIGRATION_KEY})
    if migration is None:
        _archive_unlisted_colleges(expected_keys, timestamp)
        for name, _, _ in BENGALURU_COLLEGE_CATALOG:
            key = database.make_college_key(name, "Bengaluru", "Karnataka")
            simulated_entry = database.db.college_directory.find_one(
                {"college_key": key, "source": "Simulated"},
                {"campus_id": 1},
            )
            if not simulated_entry:
                continue
            database.db.college_directory.update_one(
                {"college_key": key},
                {
                    "$set": {
                        "source": "User-provided college list",
                        "address": "Bengaluru, Karnataka",
                        "verification_status": "Unverified",
                    },
                    "$unset": {
                        "latitude": "",
                        "longitude": "",
                        "location_source_url": "",
                    },
                },
            )
            database.db.campuses.update_one(
                {"id": simulated_entry["campus_id"]},
                {
                    "$set": {
                        "address": "Bengaluru, Karnataka",
                        "source": "User-provided college list",
                        "data_source": "User-provided college list; not independently verified",
                        "data_classification": "unverified_directory",
                        "verification_status": "Unverified",
                    },
                    "$unset": {
                        "latitude": "",
                        "longitude": "",
                        "location_source_url": "",
                    },
                },
            )
        try:
            database.db.migrations.insert_one({
                "_id": DIRECTORY_MIGRATION_KEY,
                "completed_at": datetime.now(timezone.utc).isoformat(),
            })
        except DuplicateKeyError:
            pass
