"""Resumable file-backed state engine for coordinated college research batches.

Batch identity, directory/campus links, and the source snapshot are immutable.
Progress is updated atomically while append-only, hash-chained history preserves
state transitions, human identity decisions, and checkpoints. This module is
filesystem-only: it does not import the application or access MongoDB.
"""

from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import tempfile
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from services.college_directory_snapshot import DirectorySnapshot, snapshot_hash


MANIFEST_NAME = "batch_manifest.json"
MANIFEST_SCHEMA = "college_research_batch_v1"
SOFTWARE_VERSION = "1.0.0"
EXPECTED_COLLEGE_COUNT = 24
_ZERO_HASH = "0" * 64
_BATCH_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,95}$")
_HASH_PATTERN = re.compile(r"^[a-f0-9]{64}$")
_MAPPING_STATUSES = frozenset({
    "resolved", "ambiguous", "missing_campus_link", "campus_record_not_found",
})

COLLEGE_STATES = frozenset({
    "pending",
    "identity_review",
    "identity_blocked",
    "source_collection",
    "extraction",
    "candidate_validation",
    "review_package_ready",
    "completed",
    "failed",
})
BATCH_STATES = frozenset({"pending", "in_progress", "identity_blocked", "failed", "completed"})
_ACTIVE_COLLEGE_STATES = frozenset({
    "identity_review", "source_collection", "extraction",
    "candidate_validation", "review_package_ready",
})
_ALLOWED_TRANSITIONS = {
    "pending": {"identity_review", "identity_blocked", "failed"},
    "identity_review": {"identity_blocked", "source_collection", "failed"},
    "identity_blocked": {"identity_review", "source_collection", "failed"},
    "source_collection": {"extraction", "failed"},
    "extraction": {"candidate_validation", "failed"},
    "candidate_validation": {"review_package_ready", "failed"},
    "review_package_ready": {"completed", "failed"},
    "completed": set(),
    "failed": {"pending"},
}
_ALLOWED_BATCH_TRANSITIONS = {
    "pending": {"in_progress"},
    "in_progress": {"pending", "identity_blocked", "failed", "completed"},
    "identity_blocked": {"in_progress", "failed"},
    "failed": {"in_progress"},
    "completed": set(),
}


class BatchStateError(RuntimeError):
    """Base exception for batch state and storage errors."""


class ManifestValidationError(BatchStateError):
    """Raised when a manifest or its embedded snapshot is malformed."""


class SnapshotHashMismatch(ManifestValidationError):
    """Raised when the supplied/current snapshot differs from the batch source."""


class InvalidTransition(BatchStateError):
    """Raised for an invalid or unsafe workflow transition."""


class BatchAlreadyExists(BatchStateError):
    """Raised rather than reusing or overwriting an existing batch directory."""


class BatchBusy(BatchStateError):
    """Reserved for a batch directory that cannot be locked."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


def _parse_time(value: Any, label: str) -> None:
    if not isinstance(value, str):
        raise ManifestValidationError(f"{label} must be an ISO-8601 timestamp with timezone.")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ManifestValidationError(f"{label} is not a valid ISO-8601 timestamp.") from exc
    if parsed.tzinfo is None:
        raise ManifestValidationError(f"{label} must include a timezone.")


def _canonical(value: Any) -> bytes:
    try:
        return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise ManifestValidationError(f"Manifest contains non-JSON data: {exc}") from exc


def _event_hash(event: dict[str, Any]) -> str:
    body = {key: value for key, value in event.items() if key != "event_hash"}
    return hashlib.sha256(_canonical(body)).hexdigest()


def _append_chained_event(events: list[dict[str, Any]], event: dict[str, Any]) -> dict[str, Any]:
    result = dict(event)
    result["sequence"] = len(events) + 1
    result["previous_event_hash"] = events[-1]["event_hash"] if events else _ZERO_HASH
    result["event_hash"] = _event_hash(result)
    events.append(result)
    return result


def _validate_event_chain(events: Any, label: str, *, event_type: str | None = None) -> None:
    if not isinstance(events, list):
        raise ManifestValidationError(f"{label} must be a list.")
    previous = _ZERO_HASH
    for position, event in enumerate(events, 1):
        if not isinstance(event, dict):
            raise ManifestValidationError(f"{label}[{position - 1}] must be an object.")
        if event.get("sequence") != position or event.get("previous_event_hash") != previous:
            raise ManifestValidationError(f"{label} has a broken sequence/hash chain at event {position}.")
        if event_type and event.get("event_type") != event_type:
            raise ManifestValidationError(f"{label} contains an unexpected event type.")
        if event.get("event_hash") != _event_hash(event):
            raise ManifestValidationError(f"{label} event {position} failed its SHA-256 check.")
        _parse_time(event.get("occurred_at"), f"{label}[{position - 1}].occurred_at")
        previous = event["event_hash"]


def _validate_snapshot(snapshot: DirectorySnapshot | dict[str, Any]) -> dict[str, Any]:
    if isinstance(snapshot, DirectorySnapshot):
        payload = snapshot.to_dict()
    elif isinstance(snapshot, dict):
        payload = copy.deepcopy(snapshot)
    else:
        raise ManifestValidationError("A Step 18 DirectorySnapshot or its JSON object is required.")
    if payload.get("schema_version") != "college_directory_snapshot_v1":
        raise ManifestValidationError("Unsupported or missing directory snapshot schema_version.")
    if not isinstance(payload.get("sha256"), str) or not _HASH_PATTERN.fullmatch(payload["sha256"]):
        raise ManifestValidationError("Directory snapshot has no valid SHA-256 hash.")
    if snapshot_hash(payload) != payload["sha256"]:
        raise SnapshotHashMismatch("Directory snapshot contents do not match their SHA-256 hash.")
    if payload.get("expected_directory_count") != EXPECTED_COLLEGE_COUNT:
        raise ManifestValidationError("Directory snapshot must expect exactly 24 colleges.")
    entries = payload.get("entries")
    if not isinstance(entries, list) or len(entries) != EXPECTED_COLLEGE_COUNT:
        raise ManifestValidationError("Directory snapshot must contain exactly 24 entries.")
    if payload.get("observed_directory_count") != len(entries):
        raise ManifestValidationError("Directory snapshot observed count does not match its entries.")
    _parse_time(payload.get("generated_at"), "snapshot.generated_at")

    directory_ids: list[int] = []
    campus_groups: dict[int, list[dict[str, Any]]] = {}
    for position, entry in enumerate(entries, 1):
        if not isinstance(entry, dict):
            raise ManifestValidationError(f"Snapshot entry {position} must be an object.")
        directory_id = entry.get("directory_id")
        campus_id = entry.get("campus_id")
        if isinstance(directory_id, bool) or not isinstance(directory_id, int) or directory_id <= 0:
            raise ManifestValidationError(f"Snapshot entry {position} has an invalid directory_id.")
        if campus_id is not None and (isinstance(campus_id, bool) or not isinstance(campus_id, int) or campus_id <= 0):
            raise ManifestValidationError(f"Snapshot entry {position} has an invalid campus_id.")
        mapping_status = entry.get("mapping_status")
        if not isinstance(mapping_status, str) or mapping_status not in _MAPPING_STATUSES:
            raise ManifestValidationError(f"Snapshot entry {position} has an invalid mapping_status.")
        if mapping_status == "missing_campus_link":
            if campus_id is not None:
                raise ManifestValidationError(
                    f"Snapshot entry {position} with missing_campus_link must have a null campus_id."
                )
        elif campus_id is None:
            raise ManifestValidationError(
                f"Snapshot entry {position} with {mapping_status} must have a valid campus_id."
            )
        directory_ids.append(directory_id)
        if campus_id is not None:
            campus_groups.setdefault(campus_id, []).append(entry)
    if len(set(directory_ids)) != len(directory_ids):
        raise ManifestValidationError("Snapshot contains duplicate directory IDs.")
    for campus_id, group in campus_groups.items():
        if len(group) > 1 and any(row["mapping_status"] != "ambiguous" for row in group):
            raise ManifestValidationError(
                f"Snapshot campus ID {campus_id} is linked to multiple colleges without marking each mapping ambiguous."
            )
    return payload


def _derive_batch_state(colleges: list[dict[str, Any]]) -> str:
    states = [college["state"] for college in colleges]
    if all(state == "completed" for state in states):
        return "completed"
    if any(state in _ACTIVE_COLLEGE_STATES for state in states):
        return "in_progress"
    if any(state == "pending" for state in states):
        return "pending" if all(state == "pending" for state in states) else "in_progress"
    if any(state == "failed" for state in states):
        return "failed"
    if any(state == "identity_blocked" for state in states):
        return "identity_blocked"
    raise ManifestValidationError("Cannot derive batch state from college states.")


def _manifest_identity_hash(manifest: dict[str, Any]) -> str:
    immutable = {
        "batch_id": manifest.get("batch_id"),
        "created_at": manifest.get("created_at"),
        "software_version": manifest.get("software_version"),
        "expected_college_count": manifest.get("expected_college_count"),
        "snapshot_hash": manifest.get("snapshot_hash"),
        "colleges": [
            {
                key: college.get(key)
                for key in (
                    "directory_id", "campus_id", "institution_name", "category", "campus_name",
                    "campus_identity_status", "campus_identity_classification", "mapping_status",
                    "snapshot_issues", "workspace",
                )
            }
            for college in manifest.get("colleges", [])
        ],
    }
    return hashlib.sha256(_canonical(immutable)).hexdigest()


def _validate_manifest(manifest: Any, expected_batch_id: str | None = None) -> None:
    if not isinstance(manifest, dict):
        raise ManifestValidationError("Manifest root must be a JSON object.")
    if manifest.get("schema_version") != MANIFEST_SCHEMA:
        raise ManifestValidationError("Unsupported or missing manifest schema_version.")
    batch_id = manifest.get("batch_id")
    if not isinstance(batch_id, str) or not _BATCH_ID_PATTERN.fullmatch(batch_id):
        raise ManifestValidationError("Manifest batch_id is invalid.")
    if expected_batch_id is not None and batch_id != expected_batch_id:
        raise ManifestValidationError("Manifest batch_id does not match its directory.")
    _parse_time(manifest.get("created_at"), "created_at")
    _parse_time(manifest.get("updated_at"), "updated_at")

    source_snapshot = manifest.get("source_snapshot")
    source_snapshot = _validate_snapshot(source_snapshot)
    if manifest.get("snapshot_hash") != source_snapshot["sha256"]:
        raise SnapshotHashMismatch("Manifest snapshot_hash does not match the embedded Step 18 snapshot.")
    if manifest.get("expected_college_count") != EXPECTED_COLLEGE_COUNT:
        raise ManifestValidationError("Manifest expected_college_count must be exactly 24.")
    if not isinstance(manifest.get("software_version"), str) or not manifest["software_version"].strip():
        raise ManifestValidationError("Manifest software_version is required.")
    if manifest.get("identity_sha256") != _manifest_identity_hash(manifest):
        raise ManifestValidationError("Manifest immutable identity fields failed their SHA-256 check.")

    source_by_id = {row["directory_id"]: row for row in source_snapshot["entries"]}
    colleges = manifest.get("colleges")
    if not isinstance(colleges, list) or len(colleges) != EXPECTED_COLLEGE_COUNT:
        raise ManifestValidationError("Manifest must contain exactly 24 college entries.")
    college_ids: list[int] = []
    for position, college in enumerate(colleges, 1):
        if not isinstance(college, dict):
            raise ManifestValidationError(f"College entry {position} must be an object.")
        directory_id = college.get("directory_id")
        if isinstance(directory_id, bool) or not isinstance(directory_id, int):
            raise ManifestValidationError(f"College entry {position} has an invalid directory_id.")
        if directory_id not in source_by_id:
            raise ManifestValidationError(f"Unknown college directory ID {directory_id}.")
        if directory_id in college_ids:
            raise ManifestValidationError(f"Duplicate college directory ID {directory_id}.")
        college_ids.append(directory_id)
        source = source_by_id[directory_id]
        if college.get("campus_id") != source.get("campus_id"):
            raise ManifestValidationError(
                f"College {directory_id} campus_id differs from its immutable source snapshot."
            )
        for field in ("institution_name", "category", "campus_name", "campus_identity_status",
                      "campus_identity_classification", "mapping_status"):
            if college.get(field) != source.get(field):
                raise ManifestValidationError(f"College {directory_id} field {field} differs from source snapshot.")
        expected_workspace = f"colleges/directory_{directory_id}__campus_{college['campus_id'] or 'unresolved'}"
        if college.get("workspace") != expected_workspace:
            raise ManifestValidationError(f"College {directory_id} workspace path is invalid.")
        state = college.get("state")
        if state not in COLLEGE_STATES:
            raise ManifestValidationError(f"College {directory_id} has unknown state {state!r}.")
        _parse_time(college.get("created_at"), f"college {directory_id}.created_at")
        _parse_time(college.get("updated_at"), f"college {directory_id}.updated_at")
        _validate_event_chain(college.get("history"), f"college {directory_id}.history", event_type="state_transition")
        if not college["history"] or college["history"][-1].get("to_state") != state:
            raise ManifestValidationError(f"College {directory_id} state does not match its transition history.")
        initial_state = "pending" if college.get("mapping_status") == "resolved" else "identity_blocked"
        if college["history"][0].get("from_state") is not None or college["history"][0].get("to_state") != initial_state:
            raise ManifestValidationError(f"College {directory_id} initial state does not match its snapshot mapping.")
        prior_state = None
        for event in college["history"]:
            if event.get("from_state") != prior_state or event.get("to_state") not in COLLEGE_STATES:
                raise ManifestValidationError(f"College {directory_id} has an invalid state transition chain.")
            if prior_state is not None and event["to_state"] not in _ALLOWED_TRANSITIONS.get(prior_state, set()):
                raise ManifestValidationError(f"College {directory_id} history contains an invalid transition.")
            if event["to_state"] == "source_collection":
                resolution = college.get("identity_resolution")
                if (
                    prior_state not in {"identity_review", "identity_blocked"}
                    or not resolution
                    or resolution.get("decision") != "confirmed_for_research"
                    or event.get("actor") != resolution.get("reviewer_identity")
                ):
                    raise ManifestValidationError(
                        f"College {directory_id} entered source_collection without a matching human decision."
                    )
            prior_state = event["to_state"]
        review_history = college.get("identity_review_history")
        _validate_event_chain(
            review_history,
            f"college {directory_id}.identity_review_history",
            event_type="identity_review",
        )
        resolution = college.get("identity_resolution")
        if resolution is not None:
            if not isinstance(resolution, dict):
                raise ManifestValidationError(f"College {directory_id} identity_resolution must be an object or null.")
            if not review_history or review_history[-1].get("decision") != resolution.get("decision"):
                raise ManifestValidationError(f"College {directory_id} identity decision does not match its history.")
            last_review = review_history[-1]
            for key in ("decision", "reviewer_identity", "reviewer_role", "reviewed_at", "evidence_checked", "notes"):
                if resolution.get(key) != last_review.get(key):
                    raise ManifestValidationError(f"College {directory_id} identity resolution differs from review history.")
            if resolution.get("status") != "human_review_recorded":
                raise ManifestValidationError(f"College {directory_id} identity resolution has an invalid status.")
            _parse_time(resolution.get("reviewed_at"), f"college {directory_id}.identity_resolution.reviewed_at")
            if resolution.get("decision") == "confirmed_for_research":
                if resolution.get("confirmed_campus_id") != college.get("campus_id"):
                    raise ManifestValidationError(f"College {directory_id} confirmed a different campus ID.")
        checkpoints = college.get("checkpoint_history")
        _validate_event_chain(checkpoints, f"college {directory_id}.checkpoint_history", event_type="checkpoint")
        if college.get("checkpoint") != (checkpoints[-1].get("checkpoint") if checkpoints else None):
            raise ManifestValidationError(f"College {directory_id} checkpoint does not match its history.")
        errors = college.get("errors")
        if not isinstance(errors, list):
            raise ManifestValidationError(f"College {directory_id}.errors must be a list.")
        for error in errors:
            if not isinstance(error, dict) or not isinstance(error.get("message"), str):
                raise ManifestValidationError(f"College {directory_id} contains a malformed error record.")
            _parse_time(error.get("occurred_at"), f"college {directory_id} error timestamp")
        history_errors = [event["error_record"] for event in college["history"] if "error_record" in event]
        if errors != history_errors:
            raise ManifestValidationError(f"College {directory_id} errors do not match its hashed transition history.")
        if state in {"source_collection", "extraction", "candidate_validation", "review_package_ready", "completed"}:
            if not resolution or resolution.get("decision") != "confirmed_for_research":
                raise ManifestValidationError(
                    f"College {directory_id} entered infrastructure research without human identity resolution."
                )

    if set(college_ids) != set(source_by_id):
        raise ManifestValidationError("Manifest colleges do not exactly match the snapshot directory IDs.")

    batch_state = manifest.get("batch_state")
    if batch_state not in BATCH_STATES or batch_state != _derive_batch_state(colleges):
        raise ManifestValidationError("Manifest batch_state is invalid or inconsistent with college states.")
    _validate_event_chain(manifest.get("history"), "history", event_type="batch_state_transition")
    history = manifest["history"]
    if not history or history[-1].get("to_state") != batch_state:
        raise ManifestValidationError("Batch state does not match its transition history.")
    initial_colleges = [{"state": college["history"][0]["to_state"]} for college in colleges]
    if history[0].get("from_state") is not None or history[0].get("to_state") != _derive_batch_state(initial_colleges):
        raise ManifestValidationError("Initial batch state does not match initial college states.")
    previous = None
    for event in history:
        if event.get("from_state") != previous or event.get("to_state") not in BATCH_STATES:
            raise ManifestValidationError("Batch history contains an invalid state transition.")
        if previous is not None and event["to_state"] not in _ALLOWED_BATCH_TRANSITIONS.get(previous, set()):
            raise ManifestValidationError("Batch history contains a disallowed state transition.")
        previous = event["to_state"]


def _new_event(event_type: str, occurred_at: str, **fields: Any) -> dict[str, Any]:
    return {"event_type": event_type, "occurred_at": occurred_at, **fields}


def _initial_college(snapshot_entry: dict[str, Any], batch_id: str, occurred_at: str) -> dict[str, Any]:
    mapping_status = snapshot_entry.get("mapping_status")
    state = "pending" if mapping_status == "resolved" else "identity_blocked"
    reason = "Awaiting human identity review." if state == "pending" else "Snapshot mapping is unresolved or ambiguous."
    college = {
        "directory_id": snapshot_entry["directory_id"],
        "campus_id": snapshot_entry["campus_id"],
        "institution_name": snapshot_entry.get("institution_name"),
        "category": snapshot_entry.get("category"),
        "campus_name": snapshot_entry.get("campus_name"),
        "campus_identity_status": snapshot_entry.get("campus_identity_status"),
        "campus_identity_classification": snapshot_entry.get("campus_identity_classification"),
        "mapping_status": mapping_status,
        "snapshot_issues": list(snapshot_entry.get("issues") or []),
        "state": state,
        "created_at": occurred_at,
        "updated_at": occurred_at,
        "identity_resolution": None,
        "identity_review_history": [],
        "checkpoint": None,
        "checkpoint_history": [],
        "errors": [],
        "history": [],
        "workspace": f"colleges/directory_{snapshot_entry['directory_id']}__campus_{snapshot_entry['campus_id'] or 'unresolved'}",
    }
    _append_chained_event(college["history"], _new_event(
        "state_transition", occurred_at, from_state=None, to_state=state,
        actor="system", reason=f"Batch {batch_id} initialized from immutable directory snapshot: {reason}",
    ))
    return college


def _atomic_write(path: Path, content: bytes) -> None:
    temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    except Exception:
        try:
            temporary.unlink()
        except OSError:
            pass
        raise


@contextmanager
def _batch_lock(lock_path: Path):
    """Advisory OS lock; process termination releases it, allowing safe resume."""
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open("a+b") as stream:
        if os.name == "nt":
            import msvcrt

            stream.seek(0, os.SEEK_END)
            if stream.tell() == 0:
                stream.write(b"0")
                stream.flush()
            stream.seek(0)
            msvcrt.locking(stream.fileno(), msvcrt.LK_LOCK, 1)
            try:
                yield
            finally:
                stream.seek(0)
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            fcntl.flock(stream.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(stream.fileno(), fcntl.LOCK_UN)


class CollegeBatch:
    """Stateful handle for a single immutable batch identity."""

    def __init__(self, batch_directory: str | Path):
        self.directory = Path(batch_directory)
        self.manifest_path = self.directory / MANIFEST_NAME
        self.lock_path = self.directory / ".batch_manifest.lock"
        if not self.manifest_path.is_file():
            raise ManifestValidationError(f"Missing {MANIFEST_NAME} in {self.directory}.")
        manifest = self._load()
        _validate_manifest(manifest, expected_batch_id=self.directory.name)

    @property
    def batch_id(self) -> str:
        return self._load()["batch_id"]

    @property
    def manifest(self) -> dict[str, Any]:
        return copy.deepcopy(self._load())

    def _load(self) -> dict[str, Any]:
        try:
            with self.manifest_path.open("r", encoding="utf-8") as stream:
                value = json.load(stream)
        except (OSError, json.JSONDecodeError) as exc:
            raise ManifestValidationError(f"Cannot read batch manifest {self.manifest_path}: {exc}") from exc
        _validate_manifest(value, expected_batch_id=self.directory.name)
        return value

    def _commit(self, manifest: dict[str, Any]) -> None:
        manifest["updated_at"] = _now()
        _validate_manifest(manifest, expected_batch_id=self.directory.name)
        _atomic_write(self.manifest_path, (json.dumps(
            manifest, ensure_ascii=False, indent=2, sort_keys=True,
        ) + "\n").encode("utf-8"))

    def _mutate(self, mutator):
        with _batch_lock(self.lock_path):
            current = self._load()
            updated = copy.deepcopy(current)
            result = mutator(updated)
            self._commit(updated)
            return result

    def college(self, directory_id: int) -> dict[str, Any]:
        for college in self._load()["colleges"]:
            if college["directory_id"] == directory_id:
                return copy.deepcopy(college)
        raise ManifestValidationError(f"Unknown college directory ID {directory_id}.")

    def transition_college(
        self,
        directory_id: int,
        new_state: str,
        *,
        actor: str,
        reason: str,
        error: str | None = None,
        retryable: bool = False,
    ) -> dict[str, Any]:
        if new_state not in COLLEGE_STATES:
            raise InvalidTransition(f"Unknown college state {new_state!r}.")
        if not isinstance(actor, str) or not actor.strip() or not isinstance(reason, str) or not reason.strip():
            raise InvalidTransition("State transitions require a non-empty actor and reason.")
        if new_state == "source_collection":
            raise InvalidTransition("Use record_identity_resolution() to enter source_collection.")
        occurred_at = _now()

        def change(manifest):
            college = _get_college(manifest, directory_id)
            old_state = college["state"]
            if new_state not in _ALLOWED_TRANSITIONS[old_state]:
                raise InvalidTransition(f"College {directory_id}: {old_state} -> {new_state} is not allowed.")
            if old_state == "failed" and new_state == "pending":
                if not college.get("errors") or college["errors"][-1].get("retryable") is not True:
                    raise InvalidTransition("Only a recorded retryable failure can return to pending.")
            if new_state in {"extraction", "candidate_validation", "review_package_ready", "completed"}:
                _require_identity_resolution(college)
            college["state"] = new_state
            college["updated_at"] = occurred_at
            error_record = None
            if error is not None:
                if new_state != "failed" or not isinstance(error, str) or not error.strip():
                    raise InvalidTransition("An error message is allowed only when transitioning to failed.")
                error_record = {
                    "occurred_at": occurred_at,
                    "message": error.strip(),
                    "retryable": bool(retryable),
                    "from_state": old_state,
                }
                college["errors"].append(error_record)
            elif new_state == "failed":
                raise InvalidTransition("Failed transitions require an error message.")
            event_fields = dict(
                from_state=old_state, to_state=new_state,
                actor=actor.strip(), reason=reason.strip(),
            )
            if error_record is not None:
                event_fields["error_record"] = error_record
            _append_chained_event(college["history"], _new_event(
                "state_transition", occurred_at, **event_fields,
            ))
            _refresh_batch_state(manifest, occurred_at, actor.strip(), f"College {directory_id}: {reason.strip()}")
            return copy.deepcopy(college)

        return self._mutate(change)

    def record_identity_resolution(
        self,
        directory_id: int,
        *,
        decision: str,
        reviewer_identity: str,
        reviewer_role: str,
        reviewed_at: str,
        evidence_checked: list[str],
        notes: str,
    ) -> dict[str, Any]:
        """Record a human campus-identity decision; this never changes verification fields."""
        decisions = {"confirmed_for_research", "needs_clarification", "rejected"}
        if decision not in decisions:
            raise InvalidTransition(f"Identity decision must be one of {sorted(decisions)}.")
        if any(not isinstance(value, str) or not value.strip()
               for value in (reviewer_identity, reviewer_role, notes)):
            raise InvalidTransition("Identity review requires reviewer identity, role, and notes.")
        if not isinstance(evidence_checked, list) or not evidence_checked or any(
            not isinstance(item, str) or not item.strip() for item in evidence_checked
        ):
            raise InvalidTransition("Identity review must list evidence checked.")
        _parse_time(reviewed_at, "reviewed_at")
        occurred_at = _now()

        def change(manifest):
            college = _get_college(manifest, directory_id)
            if college["state"] not in {"identity_review", "identity_blocked"}:
                raise InvalidTransition("Identity decisions are accepted only in identity_review or identity_blocked.")
            if decision == "confirmed_for_research":
                structurally_blocked = {
                    "missing_campus_link", "campus_record_not_found", "duplicate_directory_id", "duplicate_campus_id",
                }
                blockers = structurally_blocked.intersection(college.get("snapshot_issues", []))
                if blockers or college.get("campus_id") is None:
                    raise InvalidTransition(
                        "This snapshot has a structural campus-link problem and cannot be confirmed; "
                        "capture a corrected snapshot first."
                    )
            old_state = college["state"]
            target_state = "source_collection" if decision == "confirmed_for_research" else "identity_blocked"
            resolution = {
                "decision": decision,
                "status": "human_review_recorded",
                "reviewer_identity": reviewer_identity.strip(),
                "reviewer_role": reviewer_role.strip(),
                "reviewed_at": reviewed_at,
                "evidence_checked": [item.strip() for item in evidence_checked],
                "notes": notes.strip(),
                "confirmed_campus_id": college["campus_id"] if decision == "confirmed_for_research" else None,
                "recorded_at": occurred_at,
            }
            college["identity_resolution"] = resolution
            _append_chained_event(college["identity_review_history"], _new_event(
                "identity_review", occurred_at, decision=decision,
                reviewer_identity=resolution["reviewer_identity"],
                reviewer_role=resolution["reviewer_role"],
                reviewed_at=reviewed_at,
                evidence_checked=resolution["evidence_checked"],
                notes=resolution["notes"],
            ))
            if old_state != target_state:
                college["state"] = target_state
                _append_chained_event(college["history"], _new_event(
                    "state_transition", occurred_at,
                    from_state=old_state, to_state=target_state,
                    actor=resolution["reviewer_identity"],
                    reason=f"Human identity decision: {decision}",
                ))
            college["updated_at"] = occurred_at
            _refresh_batch_state(manifest, occurred_at, resolution["reviewer_identity"],
                                 f"College {directory_id} identity decision: {decision}")
            return copy.deepcopy(college)

        return self._mutate(change)

    def record_checkpoint(
        self,
        directory_id: int,
        *,
        checkpoint_id: str,
        stage: str,
        completed_units: list[str],
        input_hashes: dict[str, str],
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        if not checkpoint_id.strip() or not stage.strip():
            raise ManifestValidationError("Checkpoint ID and stage are required.")
        if not isinstance(completed_units, list) or any(not isinstance(x, str) or not x for x in completed_units):
            raise ManifestValidationError("completed_units must be a list of non-empty strings.")
        if not isinstance(input_hashes, dict) or any(
            not isinstance(key, str) or not isinstance(value, str) or not _HASH_PATTERN.fullmatch(value)
            for key, value in input_hashes.items()
        ):
            raise ManifestValidationError("input_hashes must map names to lowercase SHA-256 values.")
        if metadata is not None and not isinstance(metadata, dict):
            raise ManifestValidationError("Checkpoint metadata must be an object.")
        payload = {
            "checkpoint_id": checkpoint_id.strip(),
            "stage": stage.strip(),
            "completed_units": list(completed_units),
            "input_hashes": dict(input_hashes),
            "software_version": SOFTWARE_VERSION,
            "metadata": copy.deepcopy(metadata or {}),
            "recorded_at": _now(),
        }
        _canonical(payload)

        def change(manifest):
            college = _get_college(manifest, directory_id)
            if college["state"] == "identity_blocked":
                raise InvalidTransition("Cannot checkpoint infrastructure work while campus identity is blocked.")
            college["checkpoint"] = payload
            _append_chained_event(college["checkpoint_history"], _new_event(
                "checkpoint", payload["recorded_at"], checkpoint=payload,
            ))
            college["updated_at"] = payload["recorded_at"]
            return copy.deepcopy(payload)

        return self._mutate(change)


def _get_college(manifest: dict[str, Any], directory_id: int) -> dict[str, Any]:
    for college in manifest["colleges"]:
        if college["directory_id"] == directory_id:
            return college
    raise ManifestValidationError(f"Unknown college directory ID {directory_id}.")


def _require_identity_resolution(college: dict[str, Any]) -> None:
    resolution = college.get("identity_resolution")
    if not resolution or resolution.get("decision") != "confirmed_for_research":
        raise InvalidTransition(
            f"College {college['directory_id']} must have a human identity decision before infrastructure work."
        )


def require_campus_identity_review(batch: Any, directory_id: int, campus_id: int | None) -> dict[str, Any]:
    """Validate the current batch-bound human decision before campus work."""
    manifest = batch.manifest
    _validate_manifest(manifest, expected_batch_id=manifest.get("batch_id"))
    if not isinstance(directory_id, int) or isinstance(directory_id, bool):
        raise InvalidTransition("A valid college directory ID is required for campus-specific work.")
    college = _get_college(manifest, directory_id)
    snapshot_row = next(row for row in manifest["source_snapshot"]["entries"] if row["directory_id"] == directory_id)
    if college.get("campus_id") != campus_id or snapshot_row.get("campus_id") != campus_id:
        raise InvalidTransition(f"College {directory_id} campus ID does not match the batch snapshot.")
    resolution = college.get("identity_resolution")
    reviews = college.get("identity_review_history") or []
    if (not isinstance(resolution, dict) or resolution.get("decision") != "confirmed_for_research"
            or resolution.get("status") != "human_review_recorded"
            or resolution.get("confirmed_campus_id") != campus_id
            or not reviews or reviews[-1].get("decision") != "confirmed_for_research"
            or reviews[-1].get("reviewer_identity") != resolution.get("reviewer_identity")):
        raise InvalidTransition(
            f"College {directory_id} in batch {manifest['batch_id']} lacks a valid matching human campus-identity review."
        )
    return copy.deepcopy(college)


def _refresh_batch_state(manifest: dict[str, Any], occurred_at: str, actor: str, reason: str) -> None:
    old_state = manifest["batch_state"]
    new_state = _derive_batch_state(manifest["colleges"])
    if old_state != new_state:
        manifest["batch_state"] = new_state
        _append_chained_event(manifest["history"], _new_event(
            "batch_state_transition", occurred_at,
            from_state=old_state, to_state=new_state,
            actor=actor, reason=reason,
        ))


def create_batch(
    snapshot: DirectorySnapshot | dict[str, Any],
    root: str | Path,
    *,
    batch_id: str | None = None,
    software_version: str = SOFTWARE_VERSION,
) -> CollegeBatch:
    """Create a batch exactly once; never reuse or overwrite an existing batch."""
    source_snapshot = _validate_snapshot(snapshot)
    new_id = batch_id or f"batch-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}-{uuid.uuid4().hex[:12]}"
    if not isinstance(new_id, str) or not _BATCH_ID_PATTERN.fullmatch(new_id):
        raise ManifestValidationError("batch_id must be a safe path component.")
    if not isinstance(software_version, str) or not software_version.strip():
        raise ManifestValidationError("software_version is required.")
    root_path = Path(root)
    root_path.mkdir(parents=True, exist_ok=True)
    batch_directory = root_path / new_id
    try:
        batch_directory.mkdir()
    except FileExistsError as exc:
        raise BatchAlreadyExists(f"Batch {new_id} already exists; it will not be overwritten.") from exc

    created_at = _now()
    by_id = {entry["directory_id"]: entry for entry in source_snapshot["entries"]}
    colleges = [
        _initial_college(by_id[directory_id], new_id, created_at)
        for directory_id in sorted(by_id)
    ]
    initial_state = _derive_batch_state(colleges)
    history: list[dict[str, Any]] = []
    _append_chained_event(history, _new_event(
        "batch_state_transition", created_at, from_state=None, to_state=initial_state,
        actor="system", reason="Batch created from immutable Step 18 snapshot.",
    ))
    manifest = {
        "schema_version": MANIFEST_SCHEMA,
        "batch_id": new_id,
        "created_at": created_at,
        "updated_at": created_at,
        "software_version": software_version.strip(),
        "batch_state": initial_state,
        "expected_college_count": EXPECTED_COLLEGE_COUNT,
        "snapshot_hash": source_snapshot["sha256"],
        "source_snapshot": source_snapshot,
        "colleges": colleges,
        "history": history,
    }
    manifest["identity_sha256"] = _manifest_identity_hash(manifest)
    try:
        _validate_manifest(manifest, expected_batch_id=new_id)
        _atomic_write(batch_directory / MANIFEST_NAME, (json.dumps(
            manifest, ensure_ascii=False, indent=2, sort_keys=True,
        ) + "\n").encode("utf-8"))
    except Exception:
        try:
            (batch_directory / MANIFEST_NAME).unlink(missing_ok=True)
            batch_directory.rmdir()
        except OSError:
            pass
        raise
    _ensure_workspaces(batch_directory, manifest)
    return CollegeBatch(batch_directory)


def resume_batch(
    batch_directory: str | Path,
    *,
    current_snapshot: DirectorySnapshot | dict[str, Any] | None = None,
) -> CollegeBatch:
    """Resume only when a freshly captured compatible directory snapshot is supplied."""
    if current_snapshot is None:
        raise ManifestValidationError("A fresh current directory snapshot is required to resume a batch.")
    batch = CollegeBatch(batch_directory)
    manifest = batch.manifest
    fresh = _validate_snapshot(current_snapshot)
    generated = datetime.fromisoformat(fresh["generated_at"].replace("Z", "+00:00"))
    created = datetime.fromisoformat(manifest["created_at"].replace("Z", "+00:00"))
    if generated <= created:
        raise SnapshotHashMismatch("Resume requires a freshly captured snapshot newer than the batch creation time.")
    fresh_rows = {row["directory_id"]: row for row in fresh["entries"]}
    original_rows = {row["directory_id"]: row for row in manifest["source_snapshot"]["entries"]}
    for college in manifest["colleges"]:
        current = fresh_rows.get(college["directory_id"])
        original = original_rows[college["directory_id"]]
        if (original.get("mapping_status") != "resolved" or original.get("campus_id") is None
                or current is None or current.get("mapping_status") != "resolved"
                or current.get("campus_id") is None):
            raise SnapshotHashMismatch(
                f"College {college['directory_id']} has a missing or ambiguous campus mapping; resume is blocked."
            )
        identity_fields = (
            "directory_id", "campus_id", "institution_name", "category", "campus_name",
            "campus_identity_status", "campus_identity_classification", "mapping_status", "issues",
        )
        if any(current.get(field) != original.get(field) for field in identity_fields):
            raise SnapshotHashMismatch("Fresh snapshot has changed or ambiguous college-campus identities/mappings.")
    _ensure_workspaces(batch.directory, manifest)
    return batch


def _ensure_workspaces(batch_directory: Path, manifest: dict[str, Any]) -> None:
    """Create missing empty college boundaries; never replace existing content."""
    for college in manifest["colleges"]:
        workspace = batch_directory / Path(college["workspace"])
        if workspace.exists():
            if not workspace.is_dir():
                raise ManifestValidationError(f"College workspace path is not a directory: {workspace}")
            continue
        try:
            workspace.mkdir(parents=True, exist_ok=False)
        except FileExistsError:
            if not workspace.is_dir():
                raise ManifestValidationError(f"College workspace path is not a directory: {workspace}")


def validate_manifest_file(path: str | Path) -> dict[str, Any]:
    """Load and validate a manifest without modifying any file or database."""
    manifest_path = Path(path)
    try:
        with manifest_path.open("r", encoding="utf-8") as stream:
            manifest = json.load(stream)
    except (OSError, json.JSONDecodeError) as exc:
        raise ManifestValidationError(f"Cannot parse manifest {manifest_path}: {exc}") from exc
    _validate_manifest(manifest, expected_batch_id=manifest_path.parent.name)
    return manifest
