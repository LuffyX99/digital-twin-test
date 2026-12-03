"""Read-only, immutable snapshots of the Bengaluru college directory.

This module deliberately avoids importing ``database`` or ``app``. The MongoDB
adapter issues only projected ``find`` queries; it does not initialize the
application, create indexes, seed data, or expose mutation methods.

For server-enforced least privilege, set ``MONGODB_READONLY_URI`` to a MongoDB
account granted read access only. If it is absent, the existing ``MONGODB_URI``
configuration is used, while this module still issues read operations only.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Protocol


EXPECTED_DIRECTORY_COUNT = 24
DEFAULT_DATABASE_NAME = "smart_campus"
DEFAULT_MONGODB_URI = "mongodb://127.0.0.1:27017"

# Keep in sync with app._bengaluru_directory_query's base filters. Do not import
# app.py here: importing it starts services and invokes database initialization.
ACTIVE_DIRECTORY_QUERY = {
    "$and": [
        {"city": {"$regex": "^Bengaluru$", "$options": "i"}},
        {"state": {"$regex": "^Karnataka$", "$options": "i"}},
        {"is_active": {"$ne": False}},
    ]
}
DIRECTORY_PROJECTION = {
    "_id": 0,
    "id": 1,
    "campus_id": 1,
    "name": 1,
    "category": 1,
}
CAMPUS_PROJECTION = {
    "_id": 0,
    "id": 1,
    "name": 1,
    "verification_status": 1,
    "data_classification": 1,
}


class SnapshotError(RuntimeError):
    """Base exception for snapshot capture errors."""


class SnapshotReadError(SnapshotError):
    """Raised when the read-only data source cannot be queried."""


class SnapshotReader(Protocol):
    """Narrow read-only boundary consumed by :func:`capture_snapshot`."""

    def read_active_directory(self) -> list[dict[str, Any]]: ...

    def read_campuses_by_ids(self, campus_ids: list[int]) -> list[dict[str, Any]]: ...


@dataclass(frozen=True)
class SnapshotIssue:
    code: str
    severity: str
    message: str
    directory_ids: tuple[int, ...] = ()
    campus_ids: tuple[int, ...] = ()


@dataclass(frozen=True)
class CollegeSnapshotEntry:
    directory_id: int | None
    campus_id: int | None
    institution_name: str | None
    category: str | None
    campus_name: str | None
    campus_identity_status: str | None
    campus_identity_classification: str | None
    mapping_status: str
    issues: tuple[str, ...] = ()


@dataclass(frozen=True)
class DirectorySnapshot:
    schema_version: str
    generated_at: str
    expected_directory_count: int
    observed_directory_count: int
    entries: tuple[CollegeSnapshotEntry, ...]
    issues: tuple[SnapshotIssue, ...]
    sha256: str

    def payload(self) -> dict[str, Any]:
        """Return a fresh JSON-compatible copy, excluding the digest itself."""
        return {
            "schema_version": self.schema_version,
            "generated_at": self.generated_at,
            "expected_directory_count": self.expected_directory_count,
            "observed_directory_count": self.observed_directory_count,
            "entries": [asdict(entry) for entry in self.entries],
            "issues": [asdict(issue) for issue in self.issues],
        }

    def to_dict(self) -> dict[str, Any]:
        result = self.payload()
        result["sha256"] = self.sha256
        return result

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, indent=2, sort_keys=True) + "\n"


class MongoSnapshotReader:
    """Read directory and campus documents through MongoDB ``find`` only."""

    def __init__(self, mongo_database: Any):
        self._database = mongo_database

    def read_active_directory(self) -> list[dict[str, Any]]:
        cursor = self._database["college_directory"].find(
            ACTIVE_DIRECTORY_QUERY,
            DIRECTORY_PROJECTION,
        )
        return list(cursor.sort("id", 1))

    def read_campuses_by_ids(self, campus_ids: list[int]) -> list[dict[str, Any]]:
        if not campus_ids:
            return []
        cursor = self._database["campuses"].find(
            {"id": {"$in": sorted(set(campus_ids))}},
            CAMPUS_PROJECTION,
        )
        return list(cursor.sort("id", 1))


def _valid_identifier(value: Any) -> int | None:
    # bool is an int subclass but is not a valid persistent identifier here.
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def snapshot_hash(snapshot: DirectorySnapshot | dict[str, Any]) -> str:
    """Recompute the SHA-256 digest for consistency checks."""
    payload = snapshot.payload() if isinstance(snapshot, DirectorySnapshot) else {
        key: value for key, value in snapshot.items() if key != "sha256"
    }
    return hashlib.sha256(_canonical_json(payload).encode("utf-8")).hexdigest()


def capture_snapshot(
    reader: SnapshotReader,
    *,
    expected_count: int = EXPECTED_DIRECTORY_COUNT,
    generated_at: datetime | None = None,
) -> DirectorySnapshot:
    """Read and validate a directory/campus snapshot without mutating its source."""
    try:
        directory_rows = reader.read_active_directory()
        if not isinstance(directory_rows, list):
            raise TypeError("Directory reader must return a list of documents.")
        campus_ids = [
            campus_id
            for row in directory_rows
            if isinstance(row, dict)
            for campus_id in [_valid_identifier(row.get("campus_id"))]
            if campus_id is not None
        ]
        campus_rows = reader.read_campuses_by_ids(campus_ids)
        if not isinstance(campus_rows, list):
            raise TypeError("Campus reader must return a list of documents.")
    except SnapshotReadError:
        raise
    except Exception as exc:
        raise SnapshotReadError(f"Unable to read the directory/campus snapshot: {exc}") from exc

    issues: list[SnapshotIssue] = []
    directory_id_groups: dict[int, list[int]] = {}
    campus_mapping_groups: dict[int, list[int]] = {}
    campus_record_groups: dict[int, list[dict[str, Any]]] = {}

    for index, row in enumerate(directory_rows):
        if not isinstance(row, dict):
            issues.append(SnapshotIssue(
                "invalid_directory_document", "error",
                f"Directory row {index + 1} is not a document.",
            ))
            continue
        directory_id = _valid_identifier(row.get("id"))
        campus_id = _valid_identifier(row.get("campus_id"))
        if directory_id is None:
            issues.append(SnapshotIssue(
                "invalid_directory_id", "error",
                f"Directory row {index + 1} has no valid integer id.",
            ))
        else:
            directory_id_groups.setdefault(directory_id, []).append(index)
        if campus_id is None:
            issues.append(SnapshotIssue(
                "missing_campus_link", "error",
                f"Directory ID {directory_id!r} has no valid integer campus_id.",
                (directory_id,) if directory_id is not None else (),
            ))
        else:
            campus_mapping_groups.setdefault(campus_id, []).append(index)

    for campus in campus_rows:
        if isinstance(campus, dict):
            campus_id = _valid_identifier(campus.get("id"))
            if campus_id is not None:
                campus_record_groups.setdefault(campus_id, []).append(campus)

    for directory_id, indexes in directory_id_groups.items():
        if len(indexes) > 1:
            issues.append(SnapshotIssue(
                "duplicate_directory_id", "error",
                f"Directory ID {directory_id} appears {len(indexes)} times.",
                (directory_id,),
            ))
    for campus_id, indexes in campus_mapping_groups.items():
        if len(indexes) > 1:
            linked_ids = tuple(sorted({
                _valid_identifier(directory_rows[i].get("id"))
                for i in indexes
                if isinstance(directory_rows[i], dict)
                and _valid_identifier(directory_rows[i].get("id")) is not None
            }))
            issues.append(SnapshotIssue(
                "duplicate_campus_mapping", "error",
                f"Campus ID {campus_id} is linked by {len(indexes)} directory entries.",
                linked_ids,
                (campus_id,),
            ))
    for campus_id, rows in campus_record_groups.items():
        if len(rows) > 1:
            issues.append(SnapshotIssue(
                "duplicate_campus_id", "error",
                f"Campus ID {campus_id} appears in {len(rows)} campus documents.",
                tuple(sorted({
                    _valid_identifier(row.get("id"))
                    for row in directory_rows
                    if isinstance(row, dict)
                    and _valid_identifier(row.get("campus_id")) == campus_id
                    and _valid_identifier(row.get("id")) is not None
                })),
                (campus_id,),
            ))

    if len(directory_rows) != expected_count:
        issues.append(SnapshotIssue(
            "unexpected_directory_count", "warning",
            f"Expected {expected_count} active Bengaluru entries; found {len(directory_rows)}.",
        ))

    entries: list[CollegeSnapshotEntry] = []
    for row in directory_rows:
        if not isinstance(row, dict):
            entries.append(CollegeSnapshotEntry(
                None, None, None, None, None, None, None,
                "invalid_directory_document", ("invalid_directory_document",),
            ))
            continue

        directory_id = _valid_identifier(row.get("id"))
        campus_id = _valid_identifier(row.get("campus_id"))
        entry_issues: list[str] = []
        campus: dict[str, Any] | None = None
        if directory_id is None:
            entry_issues.append("invalid_directory_id")
        elif len(directory_id_groups.get(directory_id, ())) > 1:
            entry_issues.append("duplicate_directory_id")
        duplicate_directory_id = (
            directory_id is not None and len(directory_id_groups.get(directory_id, ())) > 1
        )
        if campus_id is None:
            entry_issues.append("missing_campus_link")
            mapping_status = "missing_campus_link"
        elif (
            duplicate_directory_id
            or len(campus_mapping_groups.get(campus_id, ())) > 1
            or len(campus_record_groups.get(campus_id, ())) > 1
        ):
            if duplicate_directory_id:
                entry_issues.append("duplicate_directory_id")
            if len(campus_mapping_groups.get(campus_id, ())) > 1:
                entry_issues.append("duplicate_campus_mapping")
            if len(campus_record_groups.get(campus_id, ())) > 1:
                entry_issues.append("duplicate_campus_id")
            if len(campus_record_groups.get(campus_id, ())) == 1:
                campus = campus_record_groups[campus_id][0]
            mapping_status = "ambiguous"
        elif not campus_record_groups.get(campus_id):
            entry_issues.append("campus_record_not_found")
            mapping_status = "campus_record_not_found"
        else:
            mapping_status = "resolved"
            campus = campus_record_groups[campus_id][0]

        if campus is not None and campus.get("verification_status") != "Verified":
            entry_issues.append("campus_identity_unverified")

        entries.append(CollegeSnapshotEntry(
            directory_id=directory_id,
            campus_id=campus_id,
            institution_name=row.get("name") if isinstance(row.get("name"), str) else None,
            category=row.get("category") if isinstance(row.get("category"), str) else None,
            campus_name=campus.get("name") if campus and isinstance(campus.get("name"), str) else None,
            campus_identity_status=campus.get("verification_status") if campus else None,
            campus_identity_classification=campus.get("data_classification") if campus else None,
            mapping_status=mapping_status,
            issues=tuple(dict.fromkeys(entry_issues)),
        ))

    entries.sort(key=lambda item: (
        item.directory_id is None,
        item.directory_id if item.directory_id is not None else 0,
        item.campus_id if item.campus_id is not None else 0,
        item.institution_name or "",
    ))
    issues.sort(key=lambda issue: (issue.code, issue.directory_ids, issue.campus_ids))
    timestamp = generated_at or datetime.now(timezone.utc)
    if timestamp.tzinfo is None:
        raise ValueError("generated_at must include a timezone.")
    timestamp_text = timestamp.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
    base = {
        "schema_version": "college_directory_snapshot_v1",
        "generated_at": timestamp_text,
        "expected_directory_count": expected_count,
        "observed_directory_count": len(directory_rows),
        "entries": [asdict(entry) for entry in entries],
        "issues": [asdict(issue) for issue in issues],
    }
    digest = hashlib.sha256(_canonical_json(base).encode("utf-8")).hexdigest()
    return DirectorySnapshot(
        schema_version=base["schema_version"],
        generated_at=timestamp_text,
        expected_directory_count=expected_count,
        observed_directory_count=len(directory_rows),
        entries=tuple(entries),
        issues=tuple(issues),
        sha256=digest,
    )


def save_snapshot_new(path: str | Path, snapshot: DirectorySnapshot) -> Path:
    """Create a new snapshot file without ever overwriting an existing path."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    descriptor = os.open(target, flags, 0o600)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as stream:
            stream.write(snapshot.to_json())
    except Exception:
        try:
            target.unlink()
        except OSError:
            pass
        raise
    return target


def capture_mongo_snapshot(
    *,
    mongo_uri: str | None = None,
    database_name: str | None = None,
    expected_count: int = EXPECTED_DIRECTORY_COUNT,
    client_factory: Any = None,
) -> DirectorySnapshot:
    """Capture through a short-lived PyMongo client, with no application startup."""
    try:
        if client_factory is None:
            from pymongo import MongoClient

            client_factory = MongoClient
        client = client_factory(
            mongo_uri
            or os.getenv("MONGODB_READONLY_URI")
            or os.getenv("MONGODB_URI", DEFAULT_MONGODB_URI),
            serverSelectionTimeoutMS=5000,
        )
        try:
            database = client[database_name or os.getenv("MONGODB_DB", DEFAULT_DATABASE_NAME)]
            return capture_snapshot(MongoSnapshotReader(database), expected_count=expected_count)
        finally:
            close = getattr(client, "close", None)
            if callable(close):
                close()
    except SnapshotError:
        raise
    except Exception as exc:
        raise SnapshotReadError(f"Unable to connect to or read MongoDB: {exc}") from exc


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Capture a read-only Bengaluru college directory snapshot.")
    parser.add_argument("--output", help="Optional new JSON path; an existing file is never overwritten.")
    parser.add_argument("--expected-count", type=int, default=EXPECTED_DIRECTORY_COUNT)
    args = parser.parse_args(argv)
    try:
        snapshot = capture_mongo_snapshot(expected_count=args.expected_count)
        if args.output:
            path = save_snapshot_new(args.output, snapshot)
            print(json.dumps({"output": str(path), "sha256": snapshot.sha256, "entries": snapshot.observed_directory_count}))
        else:
            print(snapshot.to_json(), end="")
        return 0
    except SnapshotReadError as exc:
        parser.exit(2, f"snapshot failed: {exc}\n")


if __name__ == "__main__":
    raise SystemExit(main())
