"""Filesystem helpers for the Admin infrastructure research workflow.

MongoDB remains the source of truth for the college directory and infrastructure.
Research batches are immutable, versioned workspaces and never contain sensor data.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from services.college_batch_state import CollegeBatch, ManifestValidationError
from services.source_registry import SourceRecordError, SourceRegistry
from services.infrastructure_optional_fields import (
    validate_confidence,
    validate_quantity,
    validate_room_type,
)


_BATCH_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,95}$")
BATCH_ROOT = Path(__file__).resolve().parents[1] / "data" / "research_batches"


class WorkflowFileError(RuntimeError):
    """A batch artifact is missing, invalid, or outside its batch workspace."""


def _batch_directory(batch_id: str, *, root: str | Path = BATCH_ROOT) -> Path:
    if not isinstance(batch_id, str) or not _BATCH_ID.fullmatch(batch_id):
        raise WorkflowFileError("Invalid infrastructure batch ID.")
    root_path = Path(root).resolve()
    directory = (root_path / batch_id).resolve()
    if not directory.is_relative_to(root_path):
        raise WorkflowFileError("Batch path escapes the infrastructure research workspace.")
    return directory


def load_batch(batch_id: str, *, root: str | Path = BATCH_ROOT) -> CollegeBatch:
    directory = _batch_directory(batch_id, root=root)
    try:
        return CollegeBatch(directory)
    except ManifestValidationError as exc:
        raise WorkflowFileError(str(exc)) from exc


def list_batches(*, root: str | Path = BATCH_ROOT) -> list[dict[str, Any]]:
    root_path = Path(root)
    if not root_path.is_dir():
        return []
    batches = []
    for path in root_path.iterdir():
        if not path.is_dir() or not _BATCH_ID.fullmatch(path.name):
            continue
        try:
            manifest = load_batch(path.name, root=root_path).manifest
        except WorkflowFileError:
            continue
        batches.append({
            "batch_id": manifest["batch_id"],
            "batch_state": manifest["batch_state"],
            "created_at": manifest["created_at"],
            "updated_at": manifest["updated_at"],
            "college_count": len(manifest["colleges"]),
            "snapshot_hash": manifest["snapshot_hash"],
        })
    return sorted(batches, key=lambda item: item["created_at"], reverse=True)


def workspace_for(batch: CollegeBatch, directory_id: int) -> Path:
    college = batch.college(directory_id)
    expected = f"colleges/directory_{directory_id}__campus_{college['campus_id'] or 'unresolved'}"
    if college.get("workspace") != expected:
        raise WorkflowFileError("Batch manifest contains an unexpected college workspace path.")
    workspace = (Path(batch.directory) / expected).resolve()
    if not workspace.is_relative_to(Path(batch.directory).resolve()):
        raise WorkflowFileError("College workspace escapes its batch directory.")
    return workspace


def save_versioned_json(path: str | Path, payload: dict[str, Any]) -> Path:
    """Create an immutable JSON artifact; never replace a prior collection run."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    content = (json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")
    descriptor, temporary_name = __import__("tempfile").mkstemp(
        prefix=f".{target.name}.", suffix=".tmp", dir=target.parent,
    )
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        try:
            os.link(temporary, target)
        except FileExistsError:
            raise WorkflowFileError(f"Refusing to overwrite existing batch artifact {target.name}.") from None
    finally:
        try:
            temporary.unlink()
        except OSError:
            pass
    return target


def save_discovery_suggestions(
    batch: CollegeBatch,
    directory_id: int,
    *,
    results: list[dict[str, Any]],
    status: str,
    reason: str | None = None,
    discovered_at: str | None = None,
) -> dict[str, Any]:
    if status not in {"completed", "failed"}:
        raise WorkflowFileError("Discovery outcome must be completed or failed.")
    if status == "failed" and not isinstance(reason, str) or status == "failed" and not reason.strip():
        raise WorkflowFileError("A failed discovery requires a reason.")
    college = batch.college(directory_id)
    timestamp = discovered_at or datetime.now(timezone.utc).isoformat()
    payload = {
        "schema_version": "official_site_discovery_v1",
        "batch_id": batch.batch_id,
        "college_directory_id": directory_id,
        "campus_id_reference": college.get("campus_id"),
        "institution_name": college.get("institution_name"),
        "source": "Wikidata secondary discovery leads; not official-site verification",
        "status": status,
        "reason": reason,
        "discovered_at": timestamp,
        "results": results,
    }
    digest = hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()
    payload["sha256"] = digest
    suffix = f"{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')}_{uuid.uuid4().hex[:8]}"
    save_versioned_json(workspace_for(batch, directory_id) / f"official_site_discovery_{suffix}.json", payload)
    return payload


def latest_discovery(batch: CollegeBatch, directory_id: int) -> dict[str, Any] | None:
    workspace = workspace_for(batch, directory_id)
    paths = sorted(workspace.glob("official_site_discovery_*.json"), key=lambda item: item.name)
    if not paths:
        return None
    try:
        with paths[-1].open("r", encoding="utf-8") as stream:
            payload = json.load(stream)
    except (OSError, json.JSONDecodeError) as exc:
        raise WorkflowFileError("Latest official-site discovery artifact is unreadable.") from exc
    if payload.get("batch_id") != batch.batch_id or payload.get("college_directory_id") != directory_id:
        raise WorkflowFileError("Official-site discovery artifact does not match its batch/college workspace.")
    return payload


def candidate_documents(batch: CollegeBatch, directory_id: int) -> list[dict[str, Any]]:
    workspace = workspace_for(batch, directory_id)
    paths = sorted(workspace.glob("candidates_*.json"), key=lambda item: item.stat().st_mtime_ns, reverse=True)
    if not paths:
        return []
    try:
        with paths[0].open("r", encoding="utf-8") as stream:
            document = json.load(stream)
    except (OSError, json.JSONDecodeError) as exc:
        raise WorkflowFileError("Latest candidate artifact is unreadable.") from exc
    if document.get("batch_id") != batch.batch_id:
        raise WorkflowFileError("Candidate artifact belongs to a different batch.")
    rows = document.get("candidates")
    if not isinstance(rows, list):
        raise WorkflowFileError("Candidate artifact has no candidate list.")
    return rows


def candidate_review_map(batch: CollegeBatch, directory_id: int) -> dict[str, dict[str, Any]]:
    workspace = workspace_for(batch, directory_id)
    review_root = workspace / "candidate_reviews"
    latest: dict[str, dict[str, Any]] = {}
    if not review_root.is_dir():
        return latest
    for path in review_root.glob("*/*.json"):
        try:
            with path.open("r", encoding="utf-8") as stream:
                review = json.load(stream)
        except (OSError, json.JSONDecodeError) as exc:
            raise WorkflowFileError(f"Candidate review history is unreadable: {path.name}.") from exc
        if review.get("batch_id") != batch.batch_id or review.get("college_directory_id") != directory_id:
            raise WorkflowFileError("Candidate review history crosses a batch or college boundary.")
        candidate_ref = review.get("candidate_ref")
        if not isinstance(candidate_ref, str):
            raise WorkflowFileError("Candidate review history has no candidate reference.")
        prior = latest.get(candidate_ref)
        if prior is None or (review.get("reviewed_at", ""), path.name) > (
            prior.get("reviewed_at", ""), prior.get("_artifact_name", ""),
        ):
            review["_artifact_name"] = path.name
            latest[candidate_ref] = review
    for review in latest.values():
        review.pop("_artifact_name", None)
    return latest


def source_domain_review_map(batch: CollegeBatch, directory_id: int) -> dict[str, dict[str, Any]]:
    """Return the latest append-only Admin decision for each source domain."""
    review_root = workspace_for(batch, directory_id) / "source_domain_reviews"
    latest: dict[str, dict[str, Any]] = {}
    if not review_root.is_dir():
        return latest
    for path in review_root.glob("*/*.json"):
        try:
            with path.open("r", encoding="utf-8") as stream:
                review = json.load(stream)
        except (OSError, json.JSONDecodeError) as exc:
            raise WorkflowFileError(f"Source-domain review history is unreadable: {path.name}.") from exc
        if review.get("batch_id") != batch.batch_id or review.get("college_directory_id") != directory_id:
            raise WorkflowFileError("Source-domain review crosses a batch or college boundary.")
        source_id = review.get("source_id")
        if not isinstance(source_id, str) or review.get("decision") not in {"verified_official", "rejected"}:
            raise WorkflowFileError("Source-domain review has an invalid source ID or decision.")
        review_digest = review.get("review_sha256")
        unsigned_review = {key: value for key, value in review.items() if key != "review_sha256"}
        canonical_review = json.dumps(
            unsigned_review, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
        ).encode("utf-8")
        if review_digest != hashlib.sha256(canonical_review).hexdigest():
            raise WorkflowFileError(f"Source-domain review integrity check failed: {path.name}.")
        prior = latest.get(source_id)
        if prior is None or (review.get("reviewed_at", ""), path.name) > (
            prior.get("reviewed_at", ""), prior.get("_artifact_name", ""),
        ):
            review["_artifact_name"] = path.name
            latest[source_id] = review
    for review in latest.values():
        review.pop("_artifact_name", None)
    return latest


def save_source_domain_review(
    batch: CollegeBatch,
    directory_id: int,
    source_id: str,
    *,
    decision: str,
    reviewer_identity: str,
    reviewer_role: str,
    evidence_checked: list[str],
    review_note: str,
    domain_control_attested: bool,
    reviewed_at: str | None = None,
) -> dict[str, Any]:
    """Record an explicit human source-domain decision without changing the source claim."""
    if decision not in {"verified_official", "rejected"}:
        raise WorkflowFileError("Source-domain decision must be verified_official or rejected.")
    if not isinstance(reviewer_identity, str) or not reviewer_identity.strip() or reviewer_role != "Administrator":
        raise WorkflowFileError("A signed-in Administrator is required to review a source domain.")
    if not isinstance(review_note, str) or not review_note.strip() or len(review_note) > 4000:
        raise WorkflowFileError("A substantive source-domain review note is required.")
    if not isinstance(evidence_checked, list) or not evidence_checked or any(
        not isinstance(item, str) or not item.strip() for item in evidence_checked
    ):
        raise WorkflowFileError("List at least one official page or published document checked for domain ownership.")
    checked_urls = []
    for value in evidence_checked:
        parsed = urlsplit(value.strip())
        if parsed.scheme != "https" or not parsed.hostname:
            raise WorkflowFileError("Every domain-review evidence reference must be an absolute HTTPS URL.")
        if parsed.hostname.casefold() == "wikidata.org" or parsed.hostname.casefold().endswith(".wikidata.org"):
            raise WorkflowFileError("Wikidata is a discovery lead, not official-domain ownership evidence.")
        checked_urls.append(value.strip())
    if decision == "verified_official" and domain_control_attested is not True:
        raise WorkflowFileError("Confirm that you checked the domain against official college material before verification.")
    try:
        source = SourceRegistry(batch).require_active_source(directory_id, source_id)
    except SourceRecordError as exc:
        raise WorkflowFileError(str(exc)) from exc
    if source.get("source_url") is None or source.get("source_domain") is None:
        raise WorkflowFileError("The source registry entry has no valid source URL/domain.")
    timestamp = reviewed_at or datetime.now(timezone.utc).isoformat()
    try:
        parsed_time = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
    except (TypeError, ValueError) as exc:
        raise WorkflowFileError("reviewed_at must be a timezone-aware ISO-8601 timestamp.") from exc
    if parsed_time.tzinfo is None:
        raise WorkflowFileError("reviewed_at must include a timezone.")
    review = {
        "schema_version": "source_domain_review_v1",
        "batch_id": batch.batch_id,
        "college_directory_id": directory_id,
        "campus_id": batch.college(directory_id).get("campus_id"),
        "source_id": source_id,
        "source_url": source["source_url"],
        "source_domain": source["source_domain"],
        "decision": decision,
        "reviewer_identity": reviewer_identity.strip(),
        "reviewer_role": reviewer_role,
        "reviewed_at": timestamp,
        "evidence_checked": checked_urls,
        "review_note": review_note.strip(),
        "domain_control_attested": domain_control_attested is True,
    }
    review["review_sha256"] = hashlib.sha256(json.dumps(
        review, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
    ).encode("utf-8")).hexdigest()
    key = hashlib.sha256(source_id.encode("utf-8")).hexdigest()[:24]
    suffix = f"{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')}_{uuid.uuid4().hex[:8]}"
    save_versioned_json(
        workspace_for(batch, directory_id) / "source_domain_reviews" / key / f"{suffix}.json",
        review,
    )
    return review


def require_verified_official_source(batch: CollegeBatch, directory_id: int, source_id: str) -> dict[str, Any]:
    source = SourceRegistry(batch).require_active_source(directory_id, source_id)
    review = source_domain_review_map(batch, directory_id).get(source_id)
    if (
        not review
        or review.get("decision") != "verified_official"
        or review.get("source_url") != source.get("source_url")
        or review.get("source_domain") != source.get("source_domain")
        or review.get("campus_id") != batch.college(directory_id).get("campus_id")
        or review.get("domain_control_attested") is not True
    ):
        raise WorkflowFileError("Official-domain review is required before this source can be collected or imported.")
    return {**source, "domain_review": review}


def save_candidate_review(
    batch: CollegeBatch,
    directory_id: int,
    candidate_ref: str,
    *,
    decision: str,
    reviewer_identity: str,
    reviewer_role: str,
    review_note: str,
    approved_record: dict[str, Any] | None = None,
    verification_method: str | None = None,
    reviewer_independent: bool = False,
    reviewed_at: str | None = None,
) -> dict[str, Any]:
    allowed_decisions = {"approved_for_import", "rejected", "pending_review", "information_pending"}
    if decision not in allowed_decisions:
        raise WorkflowFileError("Unsupported infrastructure review decision.")
    if not isinstance(reviewer_identity, str) or not reviewer_identity.strip() or reviewer_role != "Administrator":
        raise WorkflowFileError("A signed-in Administrator is required to record a candidate decision.")
    if not isinstance(review_note, str) or not review_note.strip() or len(review_note) > 4000:
        raise WorkflowFileError("A substantive review note of at most 4000 characters is required.")
    candidate = next((
        item for item in candidate_documents(batch, directory_id)
        if item.get("candidate_ref") == candidate_ref
    ), None)
    if candidate is None:
        raise WorkflowFileError("Candidate is not present in the latest normalized source evidence.")
    if decision == "approved_for_import":
        if not isinstance(approved_record, dict):
            raise WorkflowFileError("An approved record must include its reviewed, structured infrastructure fields.")
        record_type = approved_record.get("record_type")
        field_sets = {
            "building": {"name", "category", "confidence"},
            "floor": {"building_ref", "building_id", "floor_number", "name", "confidence"},
            "room": {"building_ref", "building_id", "floor_ref", "floor_id", "room_number", "name", "room_type", "type", "capacity", "department", "confidence"},
            "equipment": {"building_ref", "building_id", "floor_ref", "floor_id", "room_ref", "room_id", "name", "equipment_type", "quantity", "source_record_id", "confidence"},
        }
        fields = approved_record.get("fields")
        if record_type not in field_sets or not isinstance(fields, dict):
            raise WorkflowFileError("Approved record type or structured fields are invalid.")
        if set(fields) - field_sets[record_type]:
            raise WorkflowFileError("Approved record contains fields unsupported by the existing MongoDB schema.")
        if not fields:
            raise WorkflowFileError("Approved record has no structured infrastructure fields.")
        try:
            if "confidence" in fields:
                validate_confidence(fields["confidence"])
            if record_type == "room" and "type" in fields:
                validate_room_type(fields["type"])
            if record_type == "equipment" and "quantity" in fields:
                validate_quantity(fields["quantity"])
        except ValueError as error:
            raise WorkflowFileError(str(error)) from error
        if verification_method not in {"official_documentation", "campus_verified"}:
            raise WorkflowFileError("A human-approved record requires an explicit verification method.")
        if reviewer_independent is not True:
            raise WorkflowFileError("Import approval requires an explicit independent-reviewer attestation.")
        provenance = candidate.get("provenance") or {}
        source_id = provenance.get("source_id")
        source_url = provenance.get("source_url")
        if not isinstance(source_id, str) or not isinstance(source_url, str) or not source_url.startswith("https://"):
            raise WorkflowFileError("Candidates require a registered HTTPS source before approval.")
        verified_source = require_verified_official_source(batch, directory_id, source_id)
        if verified_source.get("source_url") != source_url:
            raise WorkflowFileError("Candidate source URL differs from its reviewed official source.")
        if candidate.get("college", {}).get("campus_id_reference") != batch.college(directory_id).get("campus_id"):
            raise WorkflowFileError("Candidate campus reference does not match this batch college.")
    elif approved_record is not None:
        raise WorkflowFileError("Only an approved candidate may contain an import record.")

    review = {
        "schema_version": "infrastructure_candidate_review_v1",
        "batch_id": batch.batch_id,
        "college_directory_id": directory_id,
        "campus_id": batch.college(directory_id).get("campus_id"),
        "candidate_ref": candidate_ref,
        "candidate_sha256": hashlib.sha256(json.dumps(
            candidate, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
        ).encode("utf-8")).hexdigest(),
        "decision": decision,
        "reviewer_identity": reviewer_identity.strip(),
        "reviewer_role": reviewer_role,
        "reviewed_at": reviewed_at or datetime.now(timezone.utc).isoformat(),
        "review_note": review_note.strip(),
        "verification_method": verification_method if decision == "approved_for_import" else None,
        "reviewer_independent": reviewer_independent if decision == "approved_for_import" else False,
        "source_url": candidate.get("provenance", {}).get("source_url"),
        "source_collection_date": candidate.get("provenance", {}).get("extraction_timestamp"),
        "source_sha256": candidate.get("provenance", {}).get("document_sha256"),
        "source_locator": candidate.get("provenance", {}).get("source_locator"),
        "approved_record": approved_record if decision == "approved_for_import" else None,
    }
    ref_digest = hashlib.sha256(candidate_ref.encode("utf-8")).hexdigest()[:24]
    suffix = f"{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')}_{uuid.uuid4().hex[:8]}"
    save_versioned_json(
        workspace_for(batch, directory_id) / "candidate_reviews" / ref_digest / f"{suffix}.json",
        review,
    )
    return review


def approved_import_package(batch: CollegeBatch, directory_id: int) -> dict[str, Any]:
    """Build one campus-only importer package from current, reviewed evidence."""
    candidates = {item["candidate_ref"]: item for item in candidate_documents(batch, directory_id)}
    reviews = candidate_review_map(batch, directory_id)
    registry = None
    rows = []
    manifest = []
    source_records: dict[str, dict[str, Any]] = {}
    stale_refs = []
    for candidate_ref, review in reviews.items():
        if review.get("decision") != "approved_for_import":
            continue
        candidate = candidates.get(candidate_ref)
        if candidate is None:
            stale_refs.append(candidate_ref)
            continue
        current_hash = hashlib.sha256(json.dumps(
            candidate, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
        ).encode("utf-8")).hexdigest()
        if review.get("candidate_sha256") != current_hash:
            stale_refs.append(candidate_ref)
            continue
        provenance = candidate.get("provenance") or {}
        source_id = provenance.get("source_id")
        source_url = provenance.get("source_url")
        if not isinstance(source_id, str) or not isinstance(source_url, str):
            stale_refs.append(candidate_ref)
            continue
        if registry is None:
            from services.source_registry import SourceRegistry

            registry = SourceRegistry(batch)
        try:
            source = require_verified_official_source(batch, directory_id, source_id)
        except Exception:
            stale_refs.append(candidate_ref)
            continue
        if (
            source.get("source_url") != source_url
            or source.get("content_sha256") != provenance.get("document_sha256")
            or source.get("retrieval_status") != "succeeded"
        ):
            stale_refs.append(candidate_ref)
            continue
        approved = review.get("approved_record") or {}
        record_type = approved.get("record_type")
        fields = approved.get("fields")
        if not isinstance(record_type, str) or not isinstance(fields, dict):
            stale_refs.append(candidate_ref)
            continue
        row = {
            **fields,
            "record_type": record_type,
            "ref": candidate_ref,
            "campus_id": batch.college(directory_id).get("campus_id"),
            "verification_status": "Verified",
            "verification_method": review["verification_method"],
            "source_url": source_url,
            "source_collected_at": source.get("last_checked_at"),
            "source_content_sha256": provenance.get("document_sha256"),
            "source_locator": provenance.get("source_locator"),
            "source_wording": candidate.get("source_wording"),
            "source_evidence_description": provenance.get("evidence_description"),
            "source_registry_id": source_id,
            "source_candidate_ref": candidate_ref,
            "research_batch_id": batch.batch_id,
            "source": "reviewed_official_documentation",
            "data_source": "Human-reviewed public infrastructure source",
            "source_domain_review": source["domain_review"],
        }
        rows.append(row)
        manifest.append({
            "record_type": record_type,
            "ref": candidate_ref,
            "source_url": source_url,
            "review_status": "approved",
            "verification_method": review["verification_method"],
            "reviewed_by": review["reviewer_identity"],
            "reviewer_independent": review["reviewer_independent"],
            "reviewed_at": review["reviewed_at"],
            "review_note": review["review_note"],
            "source_domain_review": source["domain_review"],
        })
        source_records[source_id] = source
    if stale_refs:
        raise WorkflowFileError(
            "One or more approved decisions no longer match active, unchanged source evidence: "
            + ", ".join(sorted(stale_refs))
        )
    if not rows:
        raise WorkflowFileError("No current candidate records have explicit Administrator approval for import.")
    package = {
        "college_id": batch.college(directory_id).get("campus_id"),
        "records": rows,
        "review_manifest": manifest,
    }
    package["package_sha256"] = hashlib.sha256(json.dumps(
        {key: value for key, value in package.items() if key != "package_sha256"},
        ensure_ascii=False, sort_keys=True, separators=(",", ":"),
    ).encode("utf-8")).hexdigest()
    package["source_records"] = source_records
    return package
