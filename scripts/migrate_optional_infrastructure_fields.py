"""Add optional infrastructure fields without changing existing values.

Dry-run is the default. Apply mode adds only missing optional fields and
non-unique indexes; duplicate groups are reported and never block the migration.
"""

from __future__ import annotations

import argparse
import json
import os
from collections import Counter
from copy import deepcopy

from pymongo import ASCENDING, MongoClient


OPTIONAL_DEFAULTS = {
    "buildings": {"sources": [], "confidence": None},
    "floors": {"sources": [], "confidence": None},
    "rooms": {"type": None, "sources": [], "confidence": None},
    "equipment": {"quantity": None, "sources": [], "confidence": None},
}

NON_UNIQUE_INDEXES = {
    "rooms": ("optional_room_type_non_unique", [("type", ASCENDING)]),
    "equipment": ("optional_equipment_quantity_non_unique", [("quantity", ASCENDING)]),
}

DUPLICATE_KEYS = {
    "buildings": (("campus_id", "name"),),
    "floors": (("building_id", "floor_number"),),
    "rooms": (("building_id", "name"),),
    "equipment": (("building_id", "name", "equipment_type"),),
}


def _duplicate_groups(collection, fields):
    counts = Counter()
    for document in collection.find({}, {"_id": 0, **{field: 1 for field in fields}}):
        key = tuple(document.get(field) for field in fields)
        if all(value is not None for value in key):
            counts[key] += 1
    return [
        {"key": dict(zip(fields, key)), "count": count}
        for key, count in sorted(counts.items(), key=lambda item: repr(item[0]))
        if count > 1
    ]


def inspect_migration(db):
    """Return a read-only plan, including duplicates for human review."""
    collections = {}
    for name, defaults in OPTIONAL_DEFAULTS.items():
        collection = db[name]
        missing = {
            field: collection.count_documents({field: {"$exists": False}})
            for field in defaults
        }
        collections[name] = {
            "document_count": collection.count_documents({}),
            "missing_fields": missing,
            "would_add_fields": sum(missing.values()),
            "duplicates": {
                ",".join(fields): _duplicate_groups(collection, fields)
                for fields in DUPLICATE_KEYS[name]
            },
        }
    indexes = {}
    for collection_name, (index_name, keys) in NON_UNIQUE_INDEXES.items():
        existing = db[collection_name].index_information().get(index_name)
        indexes[index_name] = {
            "collection": collection_name,
            "keys": keys,
            "unique": False,
            "state": "present" if existing and existing.get("key") == keys and not existing.get("unique") else "would_create" if not existing else "definition_conflict",
        }
    return {"collections": collections, "indexes": indexes}


def apply_migration(db):
    """Add the missing optional fields and non-unique indexes idempotently."""
    plan = inspect_migration(db)
    if any(item["state"] == "definition_conflict" for item in plan["indexes"].values()):
        raise RuntimeError("An optional-field index name already exists with a different or unique definition.")

    created_indexes = []
    for collection_name, (index_name, keys) in NON_UNIQUE_INDEXES.items():
        if plan["indexes"][index_name]["state"] == "would_create":
            db[collection_name].create_index(keys, name=index_name, unique=False)
            created_indexes.append(index_name)

    added_fields = {}
    for collection_name, defaults in OPTIONAL_DEFAULTS.items():
        collection = db[collection_name]
        added_fields[collection_name] = {}
        for field, default in defaults.items():
            result = collection.update_many(
                {field: {"$exists": False}},
                {"$set": {field: deepcopy(default)}},
            )
            added_fields[collection_name][field] = result.modified_count
    after = inspect_migration(db)
    return {
        "mode": "apply",
        "added_fields": added_fields,
        "created_non_unique_indexes": created_indexes,
        "duplicates_for_human_review": {
            name: details["duplicates"] for name, details in plan["collections"].items()
        },
        "remaining_missing_fields": {
            name: details["missing_fields"] for name, details in after["collections"].items()
        },
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description="Add optional infrastructure fields without overwriting existing values.")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="Show planned field/index additions without writing (default).")
    mode.add_argument("--apply", action="store_true", help="Add only missing fields and non-unique indexes.")
    parser.add_argument("--database", default=os.getenv("MONGODB_DB", "smart_campus"))
    args = parser.parse_args(argv)
    client = MongoClient(os.getenv("MONGODB_URI", "mongodb://127.0.0.1:27017"), serverSelectionTimeoutMS=5000)
    try:
        db = client[args.database]
        if args.apply:
            report = apply_migration(db)
        else:
            report = {"mode": "dry_run", **inspect_migration(db)}
        print(json.dumps(report, ensure_ascii=False, indent=2, default=str))
        return 0
    finally:
        client.close()


if __name__ == "__main__":
    raise SystemExit(main())
