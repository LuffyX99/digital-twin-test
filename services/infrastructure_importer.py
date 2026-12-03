"""Source-reviewed importer for the existing campus infrastructure collections.

The default CLI mode is read-only. Apply mode preflights the complete file and then
inserts sequentially. Standalone MongoDB has no multi-document transactions, so an
apply can be partial after a runtime failure; the report describes recovery state.
"""

import csv
import hashlib
import json
import math
import re
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

from services.infrastructure_optional_fields import (
    ROOM_TYPES,
    reviewed_source_entry,
    validate_confidence,
    validate_quantity,
    validate_room_type,
)


COLLECTIONS_BY_TYPE = {
    "building": "buildings",
    "floor": "floors",
    "room": "rooms",
    "equipment": "equipment",
}
TYPE_ORDER = {"building": 0, "floor": 1, "room": 2, "equipment": 3}
VERIFICATION_METHODS = {"official_documentation", "campus_verified"}


def normalize_name(value):
    """Match app.py's _entity_name_key normalization."""
    return " ".join(str(value or "").casefold().split())


def _as_int(value, field, *, minimum=None):
    """Accept the same integer spellings from JSON and CSV (CSV values are strings)."""
    if isinstance(value, bool) or value in (None, ""):
        raise ValueError(f"{field} is required and must be an integer.")
    if isinstance(value, int):
        result = value
    elif isinstance(value, float):
        if not math.isfinite(value) or not value.is_integer():
            raise ValueError(f"{field} must be an integer.")
        result = int(value)
    elif isinstance(value, str) and re.fullmatch(r"[+-]?\d+(?:\.0+)?", value.strip()):
        result = int(float(value.strip()))
    else:
        raise ValueError(f"{field} must be an integer.")
    if minimum is not None and result < minimum:
        raise ValueError(f"{field} must be at least {minimum}.")
    return result


def load_records(path, input_format=None):
    """Load JSON (array or {records: [...]}) or one-record-per-row CSV input."""
    path = Path(path)
    kind = (input_format or path.suffix.lstrip(".")).casefold()
    if kind == "json":
        with path.open(encoding="utf-8") as source:
            payload = json.load(source)
        records = payload.get("records") if isinstance(payload, dict) else payload
    elif kind == "csv":
        with path.open(encoding="utf-8-sig", newline="") as source:
            records = list(csv.DictReader(source))
    else:
        raise ValueError("Input format must be JSON or CSV.")
    if not isinstance(records, list) or any(not isinstance(row, dict) for row in records):
        raise ValueError("Input must contain a list of infrastructure record objects.")
    return records


def load_review_manifest(path):
    """Read the separately curated source-review manifest."""
    with Path(path).open(encoding="utf-8") as source:
        payload = json.load(source)
    records = payload.get("records") if isinstance(payload, dict) else payload
    if not isinstance(records, list) or any(not isinstance(row, dict) for row in records):
        raise ValueError("Review manifest must contain a list of review objects.")
    return records


class InfrastructureImporter:
    """Importer using the project's existing database helper interface."""

    def __init__(self, database_api):
        self.database = database_api

    def run(self, records, *, dry_run=True, college_id=None, review_manifest=None):
        # Step 24 quarantine-only mode has no independently verifiable authorization service.
        # Keep this unconditional: there is no caller-supplied flag that can enable writes.
        if not dry_run:
            return self._blocked_apply(college_id)
        return self._run(records, dry_run=True, college_id=college_id, review_manifest=review_manifest)

    def run_admin_approved(self, records, *, college_id, review_manifest, approval):
        """Apply one reviewed campus package after an authenticated Admin confirmation.

        The public CLI and the ordinary ``run(dry_run=False)`` entry point remain
        blocked. Flask's Admin route supplies an approval bound to the exact input
        hashes, campus ID, signed-in reviewer, and an explicit confirmation phrase.
        All existing campus, parent, source, manifest, and unique-index checks still
        run before the first insert.
        """
        if not isinstance(approval, dict):
            return self._blocked_apply(college_id)
        if (
            approval.get("role") != "Administrator"
            or not isinstance(approval.get("actor"), str)
            or not approval["actor"].strip()
            or approval.get("campus_id") != college_id
            or approval.get("confirmation") != f"IMPORT {college_id}"
            or not isinstance(approval.get("approved_at"), str)
        ):
            return self._blocked_apply(college_id)
        package = {
            "college_id": college_id,
            "records": records,
            "review_manifest": review_manifest,
        }
        package_hash = hashlib.sha256(json.dumps(
            package, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
        ).encode("utf-8")).hexdigest()
        if approval.get("package_sha256") != package_hash:
            return self._blocked_apply(college_id)
        try:
            approved_at = datetime.fromisoformat(approval["approved_at"].replace("Z", "+00:00"))
        except ValueError:
            return self._blocked_apply(college_id)
        if approved_at.tzinfo is None:
            return self._blocked_apply(college_id)
        return self._run(records, dry_run=False, college_id=college_id, review_manifest=review_manifest)

    @staticmethod
    def _blocked_apply(college_id):
        return {
            "dry_run": False,
            "college_id": college_id,
            "apply_state": "blocked_security_authorization_unavailable",
            "summary": {"inserted": 0, "skipped": 0, "updated": 0, "failed": 1},
            "records": [{
                "row": None,
                "status": "failed",
                "message": "Import apply requires the authenticated Admin review and campus-scoped confirmation flow; no database operation was performed.",
            }],
        }

    def _run(self, records, *, dry_run, college_id, review_manifest):
        # On standalone MongoDB a write transaction is unavailable. Preflight every
        # row first so validation failures cannot leave a partially imported batch.
        if not dry_run:
            preflight = self.run(
                records, dry_run=True, college_id=college_id,
                review_manifest=review_manifest,
            )
            if preflight["summary"]["failed"]:
                preflight.update({
                    "dry_run": False,
                    "apply_state": "aborted_before_write",
                    "recovery": "Correct the reported validation failures, then rerun the same reviewed input.",
                })
                preflight["summary"]["would_insert"] = 0
                return preflight

        report = {
            "dry_run": bool(dry_run),
            "college_id": college_id,
            "apply_state": "preview" if dry_run else "in_progress",
            "summary": {key: 0 for key in ("inserted", "skipped", "updated", "failed")},
            "records": [],
        }
        if not isinstance(records, list):
            report["summary"]["failed"] = 1
            report["records"].append(self._result(None, "failed", "Input must be a list."))
            return report

        review_by_key, manifest_errors = self._index_reviews(review_manifest)
        rows = []
        for index, original in enumerate(records, 1):
            if not isinstance(original, dict):
                report["records"].append(self._result(index, "failed", "Record must be an object."))
                report["summary"]["failed"] += 1
                continue
            row = dict(original)
            row["_row"] = index
            rows.append(row)

        ref_rows = defaultdict(list)
        for row in rows:
            kind = str(row.get("record_type", "")).strip().casefold()
            ref = str(row.get("ref", "")).strip()
            if kind in COLLECTIONS_BY_TYPE and ref:
                ref_rows[(kind, ref)].append(row)
        invalid_refs = {key for key, group in ref_rows.items() if len(group) > 1}
        for (kind, ref) in invalid_refs:
            for row in ref_rows[(kind, ref)]:
                self._fail(report, row, f"Duplicate {kind} ref '{ref}'.")
        entries = [
            row for row in rows
            if (str(row.get("record_type", "")).strip().casefold(), str(row.get("ref", "")).strip()) not in invalid_refs
        ]
        entries.sort(key=lambda row: (TYPE_ORDER.get(str(row.get("record_type", "")).casefold(), 99), row["_row"]))
        refs = {}
        existing_cache = {}
        run_campus_id = _as_int(college_id, "college_id", minimum=1) if college_id is not None else None

        for row in entries:
            row_number = row["_row"]
            document = {}
            record_type = str(row.get("record_type", "")).strip().casefold()
            try:
                if record_type not in COLLECTIONS_BY_TYPE:
                    raise ValueError("record_type must be building, floor, room, or equipment.")
                campus_id = _as_int(row.get("campus_id"), "campus_id", minimum=1)
                if college_id is not None and campus_id != _as_int(college_id, "college_id", minimum=1):
                    raise ValueError(f"Record campus_id {campus_id} does not match requested college_id {college_id}.")
                if run_campus_id is None:
                    run_campus_id = campus_id
                    report["college_id"] = campus_id
                elif campus_id != run_campus_id:
                    raise ValueError("Each import file must contain records for only one campus.")
                review = self._validate_source(row, review_by_key, manifest_errors)
                parents = self._resolve_parents(row, record_type, campus_id, refs)
                document = self._build_document(row, record_type, campus_id, parents, review)
                collection = COLLECTIONS_BY_TYPE[record_type]
                cache_key = (collection, campus_id)
                if cache_key not in existing_cache:
                    existing_cache[cache_key] = self._load_existing(collection, campus_id)

                existing, conflict = self._find_existing(record_type, document, existing_cache[cache_key])
                if conflict:
                    raise ValueError(conflict)
                if existing is not None:
                    result = self._result(row_number, "skipped", "Matching record already exists; existing record was left unchanged.")
                    result["existing_id"] = existing.get("id")
                    result["provenance"] = "review_manifest_approved"
                    report["records"].append(result)
                    report["summary"]["skipped"] += 1
                    self._remember_ref(refs, row, existing, record_type)
                    continue

                result = self._result(row_number, "would_insert" if dry_run else "inserted", "Validated against the reviewed source manifest.")
                result["collection"] = collection
                result["provenance"] = "review_manifest_approved"
                if dry_run:
                    record_id = f"dry-run:{record_type}:{row_number}"
                    report["records"].append(result)
                else:
                    safe_insert = getattr(self.database, "insert_if_absent", None)
                    if callable(safe_insert):
                        record_id = safe_insert(
                            collection,
                            self._natural_query(record_type, document),
                            document,
                        )
                        if record_id is None:
                            existing = self._find_after_duplicate(record_type, document, row)
                            if existing is None:
                                raise RuntimeError("An idempotent upsert matched an existing identity that could not be read back.")
                            result = self._result(row_number, "skipped", "Matching record already exists; existing record was left unchanged.")
                            result["existing_id"] = existing.get("id")
                            result["collection"] = collection
                            result["provenance"] = "review_manifest_approved"
                            report["summary"]["skipped"] += 1
                            report["records"].append(result)
                            self._remember_ref(refs, row, existing, record_type)
                            continue
                    else:
                        record_id = self.database.insert(collection, document)
                    result["id"] = record_id
                    report["summary"]["inserted"] += 1
                    report["records"].append(result)
                document["id"] = record_id
                existing_cache[cache_key].append(document)
                self._remember_ref(refs, row, document, record_type)
            except Exception as error:
                if not isinstance(error, (TypeError, ValueError)) and self._is_duplicate_error(error):
                    try:
                        existing = self._find_after_duplicate(record_type, document, row)
                    except Exception as lookup_error:
                        self._fail(
                            report, row,
                            f"Duplicate-key result could not be confirmed: {type(lookup_error).__name__}: {lookup_error}",
                        )
                        if not dry_run:
                            report["apply_state"] = "partial_or_ambiguous_failure"
                            report["recovery"] = (
                                "The duplicate may have committed, but its stored record could not be read. "
                                "Inspect the natural identity/import_key and rerun the same reviewed input only after confirming it."
                            )
                            break
                        continue
                    if existing is not None:
                        report["records"].append(self._result(row_number, "skipped", "Concurrent import inserted the same identity; existing record was left unchanged."))
                        report["records"][-1]["existing_id"] = existing.get("id")
                        report["summary"]["skipped"] += 1
                        self._remember_ref(refs, row, existing, record_type)
                        continue
                self._fail(report, row, str(error) if isinstance(error, (TypeError, ValueError)) else f"Database operation failed: {type(error).__name__}: {error}")
                if not dry_run:
                    report["apply_state"] = "partial_or_ambiguous_failure"
                    report["recovery"] = (
                        "Some earlier inserts may have committed. Inspect this report and the affected collections, "
                        "then rerun the exact same reviewed input; established identities will be skipped. "
                        "Do not edit or remove records to force a retry."
                    )
                    break

        report["summary"]["would_insert"] = sum(item["status"] == "would_insert" for item in report["records"])
        if not dry_run and report["apply_state"] == "in_progress":
            report["apply_state"] = "complete"
        if dry_run:
            report["summary"]["inserted"] = 0
        return report

    @staticmethod
    def _index_reviews(review_manifest):
        errors = []
        reviews = {}
        if not isinstance(review_manifest, list):
            return reviews, ["A separate review manifest is required."]
        for index, review in enumerate(review_manifest, 1):
            if not isinstance(review, dict):
                errors.append(f"Review manifest row {index} must be an object.")
                continue
            key = (str(review.get("record_type", "")).strip().casefold(), str(review.get("ref", "")).strip())
            if not key[0] or not key[1]:
                errors.append(f"Review manifest row {index} needs record_type and ref.")
                continue
            if key in reviews:
                errors.append(f"Duplicate review manifest entry for {key[0]} ref '{key[1]}'.")
                continue
            reviews[key] = review
        return reviews, errors

    def _validate_source(self, row, reviews, manifest_errors):
        if manifest_errors:
            raise ValueError("; ".join(manifest_errors))
        kind = str(row.get("record_type", "")).strip().casefold()
        ref = str(row.get("ref", "")).strip()
        if not ref:
            raise ValueError("ref is required so the reviewed source manifest can identify this record.")
        # verification_status in the data file is a claim only. It never suffices
        # without a separate, matching review manifest entry.
        if str(row.get("verification_status", "")).strip() != "Verified":
            raise ValueError("The input verification claim must be Verified and independently reviewed in the manifest.")
        url = str(row.get("source_url", "")).strip()
        if not self._https_url(url):
            raise ValueError("source_url must be an absolute HTTPS URL.")
        labels = " ".join(str(row.get(field, "")) for field in ("source", "data_source", "data_classification")).casefold()
        if "simulat" in labels or "demo" in labels:
            raise ValueError("Generated demo/simulated records cannot be imported as institution infrastructure.")
        review = reviews.get((kind, ref))
        if not review or str(review.get("review_status", "")).casefold() != "approved":
            raise ValueError(f"No approved independent source review exists for {kind} ref '{ref}'.")
        if str(review.get("source_url", "")).strip() != url:
            raise ValueError(f"Reviewed source URL does not match {kind} ref '{ref}'.")
        domain_review = review.get("source_domain_review")
        reviewed_domain = str((domain_review or {}).get("source_domain") or "").casefold().rstrip(".")
        source_host = str(urlparse(url).hostname or "").casefold().rstrip(".")
        if (
            not isinstance(domain_review, dict)
            or domain_review.get("decision") != "verified_official"
            or domain_review.get("domain_control_attested") is not True
            or not reviewed_domain
            or reviewed_domain != source_host
            or domain_review.get("source_url") != url
            or not str(domain_review.get("reviewer_identity") or "").strip()
            or domain_review.get("reviewer_role") != "Administrator"
            or not str(domain_review.get("review_note") or "").strip()
            or not isinstance(domain_review.get("evidence_checked"), list)
            or not domain_review["evidence_checked"]
        ):
            raise ValueError("Source domain must have a matching human Admin review confirming official college ownership.")
        for evidence_url in domain_review["evidence_checked"]:
            if not self._https_url(evidence_url):
                raise ValueError("Official-domain review evidence must contain HTTPS URLs.")
        method = str(review.get("verification_method", "")).strip()
        if method not in VERIFICATION_METHODS:
            raise ValueError("Review manifest verification_method must be official_documentation or campus_verified.")
        claimed_method = str(row.get("verification_method", "")).strip()
        if claimed_method and claimed_method != method:
            raise ValueError("Input verification_method claim conflicts with the reviewed manifest.")
        reviewer = str(review.get("reviewed_by", "")).strip()
        reviewer_independent = review.get("reviewer_independent") is True
        note = str(review.get("review_note", "")).strip()
        if not reviewer or not note or not reviewer_independent:
            raise ValueError("Approved source reviews require reviewed_by, reviewer_independent=true, and a non-empty review_note.")
        try:
            reviewed_at = datetime.fromisoformat(str(review.get("reviewed_at", "")).replace("Z", "+00:00"))
        except ValueError:
            raise ValueError("Review manifest reviewed_at must be an ISO-8601 timestamp with a timezone.") from None
        if reviewed_at.tzinfo is None:
            raise ValueError("Review manifest reviewed_at must include a timezone.")
        return {
            "verification_method": method,
            "source_domain_review": domain_review,
            "reviewed_by": reviewer,
            "reviewer_independent": reviewer_independent,
            "reviewed_at": reviewed_at.astimezone(timezone.utc).isoformat(),
            "review_note": note,
        }

    def _resolve_parents(self, row, record_type, campus_id, refs):
        campus = self.database.find_one("campuses", {"id": campus_id})
        if not campus:
            raise ValueError(f"campus_id {campus_id} does not identify an existing campus.")
        if campus.get("demo_seed_key") or campus.get("data_classification") == "simulated_demo":
            raise ValueError("Demo/simulated campuses cannot receive imported institution infrastructure.")
        if campus.get("verification_status") != "Verified" or not self._https_url(campus.get("official_source_url")):
            raise ValueError("The target campus must have a verified identity and HTTPS official_source_url.")
        if record_type == "building":
            return {}

        building_id, building = self._resolve_ref_or_id(row, "building_ref", "building_id", "building", refs)
        if building is None:
            building = self.database.find_one("buildings", {"id": building_id, "campus_id": campus_id})
        if not building or building.get("campus_id") != campus_id:
            raise ValueError(f"Building {building_id} does not belong to campus {campus_id}.")
        if building.get("data_classification") == "simulated_demo":
            raise ValueError("Demo/simulated buildings cannot receive imported institution infrastructure.")
        self._require_verified_parent(building, "building")
        parents = {"building": building}

        if record_type in {"room", "equipment"}:
            floor_id, floor = self._resolve_ref_or_id(row, "floor_ref", "floor_id", "floor", refs)
            if floor is None:
                floor = self.database.find_one("floors", {
                    "id": floor_id, "campus_id": campus_id, "building_id": building_id,
                })
            if not floor or floor.get("campus_id") != campus_id or floor.get("building_id") != building_id:
                raise ValueError(f"Floor {floor_id} does not belong to building {building_id} on campus {campus_id}.")
            self._require_verified_parent(floor, "floor")
            parents["floor"] = floor

        if record_type == "equipment":
            room_id, room = self._resolve_ref_or_id(row, "room_ref", "room_id", "room", refs)
            if room is None:
                room = self.database.find_one("rooms", {
                    "id": room_id, "campus_id": campus_id, "building_id": building_id,
                    "floor_id": parents["floor"]["id"],
                })
            if (
                not room or room.get("campus_id") != campus_id
                or room.get("building_id") != building_id
                or room.get("floor_id") != parents["floor"].get("id")
            ):
                raise ValueError(f"Room {room_id} does not belong to the selected campus, building, and floor.")
            self._require_verified_parent(room, "room")
            parents["room"] = room
        return parents

    @staticmethod
    def _https_url(value):
        parsed = urlparse(str(value or ""))
        return parsed.scheme == "https" and bool(parsed.netloc)

    @classmethod
    def _require_verified_parent(cls, record, label):
        if record.get("verification_status") != "Verified" or not cls._https_url(record.get("source_url")):
            raise ValueError(f"The parent {label} must be Verified and have an HTTPS source_url.")

    @staticmethod
    def _resolve_ref_or_id(row, ref_field, id_field, parent_type, refs):
        ref_value = row.get(ref_field)
        if ref_value not in (None, ""):
            key = (parent_type, str(ref_value).strip())
            if key not in refs:
                raise ValueError(f"{ref_field} '{ref_value}' does not identify an imported {parent_type}.")
            parent = refs[key]
            return parent["id"], parent
        return _as_int(row.get(id_field), id_field, minimum=1), None

    def _build_document(self, row, record_type, campus_id, parents, review):
        now = datetime.now(timezone.utc).isoformat()
        source_url = str(row["source_url"]).strip()
        method = review["verification_method"]
        ref = str(row["ref"]).strip()
        metadata = {
            "source_url": source_url,
            "source": method,
            "data_source": f"Reviewed source manifest: {method}",
            "source_collected_at": row.get("source_collected_at"),
            "source_content_sha256": row.get("source_content_sha256"),
            "source_locator": row.get("source_locator"),
            "source_wording": row.get("source_wording"),
            "source_evidence_description": row.get("source_evidence_description"),
            "source_registry_id": row.get("source_registry_id"),
            "source_candidate_ref": row.get("source_candidate_ref"),
            "research_batch_id": row.get("research_batch_id"),
            "verification_method": method,
            "verification_status": "Verified",
            "data_completeness_status": "Verified",
            "provenance_status": "review_manifest_approved",
            "source_review_status": "approved",
            "source_reviewed_by": review["reviewed_by"],
            "source_reviewer_independent": review["reviewer_independent"],
            "source_reviewed_at": review["reviewed_at"],
            "source_review_note": review["review_note"],
            "domain_relationship_claim": "institution_controlled_claim",
            "domain_review_status": "verified_official",
            "domain_reviewed_by": review["source_domain_review"]["reviewer_identity"],
            "domain_reviewed_at": review["source_domain_review"]["reviewed_at"],
            "domain_review_evidence": review["source_domain_review"]["evidence_checked"],
            "data_classification": "verified_external",
            "created_by": "Infrastructure Import",
            "created_at": now,
            "updated_at": now,
        }
        source_entry = reviewed_source_entry(row)
        metadata["sources"] = [source_entry] if source_entry else []
        if "confidence" in row:
            metadata["confidence"] = validate_confidence(row["confidence"])
        if record_type == "building":
            name = self._required_text(row, "name", 120)
            return {
                "campus_id": campus_id, "name": name,
                "name_key": normalize_name(name),
                "category": self._required_text(row, "category", 80), **metadata,
            }
        building = parents["building"]
        base = {"campus_id": campus_id, "building_id": building["id"], **metadata}
        if record_type == "floor":
            return {
                **base,
                "floor_number": _as_int(row.get("floor_number"), "floor_number"),
                "name": self._required_text(row, "name", 80),
            }
        floor = parents["floor"]
        base["floor_id"] = floor["id"]
        if record_type == "room":
            name = self._required_text(row, "name", 100)
            room_number = self._required_text(row, "room_number", 40)
            capacity = row.get("capacity")
            if capacity not in (None, ""):
                capacity = _as_int(capacity, "capacity", minimum=1)
            document = {
                **base, "name": name, "name_key": normalize_name(name),
                "room_number": room_number,
                "room_number_key": normalize_name(room_number),
                "room_type": self._required_text(row, "room_type", 80),
                "capacity": capacity,
            }
            if "type" in row:
                room_type_value = validate_room_type(row["type"])
                if room_type_value is not None:
                    document["type"] = room_type_value
            department = str(row.get("department", "")).strip()
            if department:
                document["department"] = department
            return document
        if record_type == "equipment":
            name = self._required_text(row, "name", 120)
            equipment_type = self._required_text(row, "equipment_type", 80)
            import_key = self._equipment_import_key(campus_id, building["id"], floor["id"], parents["room"]["id"], row, name, equipment_type)
            document = {
                **base,
                "room_id": parents["room"]["id"],
                "name": name,
                "name_key": normalize_name(name),
                "equipment_type": equipment_type,
                "import_key": import_key,
                "device_id": f"IMP-{import_key[:16].upper()}",
                "status": "Unknown",
                "status_data_source": "No authorized live equipment source recorded",
                "maintenance_status": "Not assessed",
            }
            if row.get("quantity") not in (None, ""):
                quantity = _as_int(row["quantity"], "quantity", minimum=1)
                document["quantity"] = validate_quantity(quantity)
            source_record_id = str(row.get("source_record_id", "")).strip()
            if source_record_id:
                document["source_record_id"] = source_record_id
            return document
        raise ValueError("Unsupported record type.")

    @staticmethod
    def _equipment_import_key(campus_id, building_id, floor_id, room_id, row, name, equipment_type):
        source_id = str(row.get("source_record_id", "")).strip()
        identity = (
            ("source-record", campus_id, str(row.get("source_url", "")).strip(), source_id) if source_id else
            ("location", campus_id, building_id, floor_id, room_id, normalize_name(name), normalize_name(equipment_type))
        )
        return hashlib.sha256(json.dumps(identity, ensure_ascii=False, separators=(",", ":")).encode("utf-8")).hexdigest()

    @staticmethod
    def _required_text(row, field, max_length):
        value = row.get(field)
        if not isinstance(value, str) or not value.strip() or len(value.strip()) > max_length:
            raise ValueError(f"{field} is required and must be at most {max_length} characters.")
        return value.strip()

    def _load_existing(self, collection, campus_id):
        documents = self.database.find(collection, {"campus_id": campus_id})
        if collection in {"rooms", "equipment"}:
            buildings = self.database.find("buildings", {"campus_id": campus_id}, {"id": 1})
            building_ids = {building["id"] for building in buildings}
            linked = self.database.find(collection, {"building_id": {"$in": list(building_ids)}})
            by_id = {item.get("id"): item for item in documents}
            by_id.update({item.get("id"): item for item in linked})
            documents = list(by_id.values())
        return documents

    def _find_existing(self, record_type, document, existing_documents):
        if record_type == "room":
            name_key = normalize_name(document["name"])
            room_number = normalize_name(document["room_number"])
            for existing in existing_documents:
                if existing.get("building_id") != document["building_id"]:
                    continue
                existing_number = normalize_name(existing.get("room_number", ""))
                existing_number_key = normalize_name(existing.get("room_number_key") or existing_number)
                existing_name = normalize_name(existing.get("name", ""))
                if existing_number_key and existing_number_key == room_number:
                    return existing, None
                if existing_name == name_key:
                    if existing_number and existing_number != room_number:
                        return None, (
                            f"Room name '{document['name']}' conflicts with an existing room at number "
                            f"'{existing.get('room_number')}'; app uniqueness is building plus name."
                        )
                    if not existing_number:
                        return None, (
                            f"Room name '{document['name']}' matches a legacy record without room_number; "
                            "cannot safely decide whether it is the same room."
                        )
            return None, None
        if record_type == "equipment":
            source_id = document.get("source_record_id")
            natural = self._equipment_natural_identity(document)
            for existing in existing_documents:
                try:
                    existing_natural = self._equipment_natural_identity(existing)
                except KeyError:
                    continue
                existing_source_id = existing.get("source_record_id")
                if source_id and existing_source_id == source_id:
                    return existing, None
                if existing_natural == natural:
                    if source_id and not existing_source_id:
                        return None, "Matching legacy equipment has no source_record_id; review its identity before importing."
                    if not source_id and existing_source_id:
                        return None, "Matching equipment has a source_record_id; provide it to confirm record identity."
                    if not source_id and not existing_source_id:
                        return existing, None
            return None, None
        identity = self._identity(record_type, document)
        for existing in existing_documents:
            try:
                if self._identity(record_type, existing) == identity:
                    return existing, None
            except KeyError:
                continue
        return None, None

    @staticmethod
    def _identity(record_type, document):
        if record_type == "building":
            return (document["campus_id"], normalize_name(document["name"]))
        if record_type == "floor":
            return (document["building_id"], document["floor_number"])
        if record_type == "room":
            return (document["building_id"], normalize_name(document["room_number"]))
        if document.get("source_record_id"):
            return ("source_record", document["source_record_id"])
        return InfrastructureImporter._equipment_natural_identity(document)

    @staticmethod
    def _equipment_natural_identity(document):
        return (
            document["building_id"], document.get("floor_id"), document.get("room_id"),
            normalize_name(document["name"]), normalize_name(document["equipment_type"]),
        )

    def _find_after_duplicate(self, record_type, document, row):
        collection = COLLECTIONS_BY_TYPE.get(record_type)
        if not collection:
            return None
        if record_type == "equipment" and document.get("import_key"):
            return self.database.find_one(collection, {"import_key": document["import_key"]})
        if record_type == "floor":
            return self.database.find_one(collection, {
                "building_id": document.get("building_id"), "floor_number": document.get("floor_number"),
            })
        if record_type == "building":
            return self.database.find_one(collection, {
                "campus_id": document.get("campus_id"), "name_key": document.get("name_key"),
            })
        if record_type == "room":
            by_number = self.database.find_one(collection, {
                "building_id": document.get("building_id"), "room_number_key": document.get("room_number_key"),
            })
            if not by_number:
                by_number = self.database.find_one(collection, {
                    "building_id": document.get("building_id"), "room_number": document.get("room_number"),
                })
            if by_number:
                return by_number
            by_name = self.database.find_one(collection, {
                "building_id": document.get("building_id"), "name_key": document.get("name_key"),
            })
            if by_name:
                existing, conflict = self._find_existing("room", document, [by_name])
                return existing if not conflict else None
            return None
        return None

    @staticmethod
    def _natural_query(record_type, document):
        if record_type == "building":
            return {"campus_id": document["campus_id"], "name_key": document["name_key"]}
        if record_type == "floor":
            return {"building_id": document["building_id"], "floor_number": document["floor_number"]}
        if record_type == "room":
            return {"$or": [
                {"building_id": document["building_id"], "name_key": document["name_key"]},
                {"building_id": document["building_id"], "room_number_key": document["room_number_key"]},
            ]}
        if record_type == "equipment":
            return {"import_key": document["import_key"]}
        raise ValueError("Unsupported record type for idempotent insert.")

    @staticmethod
    def _is_duplicate_error(error):
        return getattr(error, "code", None) == 11000 or type(error).__name__ == "DuplicateKeyError"

    @staticmethod
    def _remember_ref(refs, row, document, record_type):
        ref = str(row.get("ref", "")).strip()
        if ref and document and document.get("id") is not None:
            refs[(record_type, ref)] = document

    @staticmethod
    def _result(row, status, message):
        return {"row": row, "status": status, "message": message}

    @staticmethod
    def _fail(report, row, message):
        report["records"].append(InfrastructureImporter._result(
            row.get("_row") if isinstance(row, dict) else row, "failed", message,
        ))
        report["summary"]["failed"] += 1


def write_report(report, path=None):
    rendered = json.dumps(report, indent=2, ensure_ascii=False)
    if path:
        Path(path).write_text(rendered + "\n", encoding="utf-8")
    return rendered
