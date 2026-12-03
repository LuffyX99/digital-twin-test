"""Common, provenance-preserving research observations for college batches.

This module adapts legacy BMSCE/Sir MVIT research JSON and Step 21 extraction
artifacts. It never creates importer input, approves observations, verifies
infrastructure, infers parents, or accesses MongoDB.
"""

from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from services.college_batch_state import BatchStateError, CollegeBatch, require_campus_identity_review
from services.source_registry import SourceRecordError, SourceRegistry


SCHEMA_VERSION = "infrastructure_candidate_v1"
ADAPTER_VERSION = "college_candidate_adapters_v1.0.0"
NORMALIZER_VERSION = "candidate_normalizer_v1.0.0"
ALLOWED_REVIEW_STATUSES = frozenset({
    "Needs Review", "Parent Relationship Unconfirmed", "Source Conflict", "Candidate for Import",
})
RECORD_TYPES = frozenset({
    "building_or_location_label", "building", "floor", "room_code_group", "room", "laboratory_or_named_space", "physical_equipment",
    "facility", "utility", "software_listing", "source_observation", "source_conflict",
})
_SHA256 = re.compile(r"^[a-f0-9]{64}$")


class CandidateFormatError(ValueError):
    """Malformed legacy source, canonical record, or batch data."""


def _reviewed_adapter_batch(batch: Any, directory_id: int, campus_id: int) -> str:
    if not isinstance(batch, CollegeBatch):
        raise CandidateFormatError("A current Step 19 CollegeBatch with a human campus identity review is required.")
    try:
        require_campus_identity_review(batch, directory_id, campus_id)
        return batch.manifest["batch_id"]
    except BatchStateError as exc:
        raise CandidateFormatError(str(exc)) from exc


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


def _canonical(value: Any) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _digest(value: Any) -> str:
    return hashlib.sha256(_canonical(value)).hexdigest()


def _load_json(value: str | Path | dict[str, Any]) -> dict[str, Any]:
    if isinstance(value, dict):
        return copy.deepcopy(value)
    try:
        with Path(value).open("r", encoding="utf-8-sig") as stream:
            payload = json.load(stream)
    except (OSError, json.JSONDecodeError) as exc:
        raise CandidateFormatError(f"Cannot read candidate JSON {value}: {exc}") from exc
    if not isinstance(payload, dict):
        raise CandidateFormatError("Candidate JSON root must be an object.")
    return payload


def _college_identity(directory_id: int, campus_id: int | None, institution_name: str,
                      identity_confirmed: bool) -> dict[str, Any]:
    if isinstance(directory_id, bool) or not isinstance(directory_id, int) or directory_id <= 0:
        raise CandidateFormatError("college directory_id must be a positive integer.")
    if campus_id is not None and (isinstance(campus_id, bool) or not isinstance(campus_id, int) or campus_id <= 0):
        raise CandidateFormatError("campus_id reference must be null or a positive integer.")
    if not isinstance(institution_name, str) or not institution_name.strip():
        raise CandidateFormatError("institution_name is required.")
    return {
        "directory_id": directory_id,
        "campus_id_reference": campus_id,
        "institution_name": institution_name,
        "campus_association_status": "identity_confirmed_for_research" if identity_confirmed else "blocked_pending_human_identity_review",
    }


def _candidate_ref(prefix: str, seed: str) -> str:
    return f"{prefix}:{hashlib.sha256(seed.encode('utf-8')).hexdigest()[:24]}"


def _source_locator(section: Any, page: Any) -> dict[str, Any]:
    locator = {"section": section if isinstance(section, str) else None,
               "page": page if isinstance(page, (str, int)) and not isinstance(page, bool) else None,
               "html_section_id": None}
    return locator


def _make_record(*, candidate_ref: str, record_type: str, wording: str,
                 structured_observation: dict[str, Any], source_url: str | None,
                 source_id: str | None, document_sha256: str | None,
                 source_locator: dict[str, Any], evidence_description: str | None,
                 extraction_timestamp: str | None, extractor_version: str | None,
                 college: dict[str, Any], review_status: str,
                 parent_claim: Any = None, uncertainty: Any = None,
                 original_candidate_ref: str | None = None,
                 original_source_record: dict[str, Any] | None = None,
                 additional_source_evidence: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    if record_type not in RECORD_TYPES:
        raise CandidateFormatError(f"Unsupported canonical record_type {record_type!r}.")
    if not isinstance(wording, str) or not wording:
        raise CandidateFormatError("source_wording must be a non-empty exact source string.")
    if review_status not in ALLOWED_REVIEW_STATUSES:
        raise CandidateFormatError(f"Unsupported review_status {review_status!r}.")
    if source_url is not None and (not isinstance(source_url, str) or not source_url.strip()):
        raise CandidateFormatError("source_url must be a non-empty string or null.")
    if document_sha256 is not None and (not isinstance(document_sha256, str) or not _SHA256.fullmatch(document_sha256)):
        raise CandidateFormatError("document_sha256 must be lowercase SHA-256 or null.")
    if source_id is not None and (not isinstance(source_id, str) or not source_id.strip()):
        raise CandidateFormatError("source_id must be a non-empty string or null.")
    return {
        "candidate_ref": candidate_ref,
        "record_type": record_type,
        "source_wording": wording,
        "structured_observation": copy.deepcopy(structured_observation),
        "college": copy.deepcopy(college),
        "provenance": {
            "source_url": source_url,
            "source_id": source_id,
            "document_sha256": document_sha256,
            "source_locator": copy.deepcopy(source_locator),
            "evidence_description": evidence_description,
            "extraction_timestamp": extraction_timestamp,
            "extractor_version": extractor_version,
            "additional_source_evidence": copy.deepcopy(additional_source_evidence or []),
        },
        "parent_relationship": {
            "source_claim": copy.deepcopy(parent_claim),
            "resolution": "unconfirmed" if parent_claim is not None else "not_stated",
            "application_parent_id": None,
        },
        "review_status": review_status,
        "uncertainty_or_conflict_notes": _as_notes(uncertainty),
        "duplicate_warnings": [],
        "original_candidate_ref": original_candidate_ref,
        "original_source_record": copy.deepcopy(original_source_record),
    }


def _as_notes(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    if isinstance(value, list) and all(isinstance(item, str) for item in value):
        return list(value)
    return [json.dumps(value, ensure_ascii=False, sort_keys=True)]


def validate_candidate(record: Any) -> None:
    if not isinstance(record, dict):
        raise CandidateFormatError("Candidate must be an object.")
    required = {
        "candidate_ref", "record_type", "source_wording", "structured_observation", "college",
        "provenance", "parent_relationship", "review_status", "uncertainty_or_conflict_notes",
        "duplicate_warnings", "original_candidate_ref", "original_source_record",
    }
    if set(record) != required:
        raise CandidateFormatError(f"Candidate keys differ from schema: missing={sorted(required-set(record))}; extra={sorted(set(record)-required)}")
    if not isinstance(record["candidate_ref"], str) or not record["candidate_ref"].strip():
        raise CandidateFormatError("candidate_ref is required.")
    if record["record_type"] not in RECORD_TYPES:
        raise CandidateFormatError("record_type is not in the versioned candidate format.")
    if not isinstance(record["structured_observation"], dict):
        raise CandidateFormatError("structured_observation must be an object.")
    college = record["college"]
    if not isinstance(college, dict) or set(college) != {"directory_id", "campus_id_reference", "institution_name", "campus_association_status"}:
        raise CandidateFormatError("college identity fields are malformed.")
    _college_identity(college["directory_id"], college["campus_id_reference"], college["institution_name"], True)
    if college["campus_association_status"] not in {"identity_confirmed_for_research", "blocked_pending_human_identity_review"}:
        raise CandidateFormatError("Invalid campus association status.")
    if record["review_status"] not in ALLOWED_REVIEW_STATUSES:
        raise CandidateFormatError("review_status is invalid; Verified is never permitted.")
    if not isinstance(record["provenance"], dict) or not isinstance(record["parent_relationship"], dict):
        raise CandidateFormatError("provenance and parent_relationship must be objects.")
    provenance = record["provenance"]
    provenance_keys = {"source_url", "source_id", "document_sha256", "source_locator", "evidence_description",
                       "extraction_timestamp", "extractor_version", "additional_source_evidence"}
    if set(provenance) != provenance_keys:
        raise CandidateFormatError("provenance keys differ from the canonical schema.")
    if provenance.get("source_url") is not None and not (isinstance(provenance["source_url"], str) and provenance["source_url"].startswith("https://")):
        raise CandidateFormatError("source_url must be HTTPS or null when absent in the legacy source.")
    if provenance.get("source_id") is not None and not isinstance(provenance["source_id"], str):
        raise CandidateFormatError("source_id must be text or null.")
    if provenance.get("document_sha256") is not None and not _SHA256.fullmatch(provenance["document_sha256"]):
        raise CandidateFormatError("document_sha256 must be SHA-256 or null.")
    locator = provenance.get("source_locator")
    if not isinstance(locator, dict) or set(locator) != {"section", "page", "html_section_id"}:
        raise CandidateFormatError("source_locator is malformed.")
    if not isinstance(provenance.get("additional_source_evidence"), list):
        raise CandidateFormatError("additional_source_evidence must be an array.")
    parent = record["parent_relationship"]
    if set(parent) != {"source_claim", "resolution", "application_parent_id"} or parent.get("resolution") not in {"unconfirmed", "not_stated"}:
        raise CandidateFormatError("parent_relationship is malformed or over-resolved.")
    if record["parent_relationship"].get("application_parent_id") is not None:
        raise CandidateFormatError("Candidate adapters cannot assign application parent IDs.")
    if not isinstance(record["uncertainty_or_conflict_notes"], list) or not all(isinstance(x, str) for x in record["uncertainty_or_conflict_notes"]):
        raise CandidateFormatError("uncertainty_or_conflict_notes must be an array of strings.")
    if not isinstance(record["duplicate_warnings"], list):
        raise CandidateFormatError("duplicate_warnings must be an array.")
    if record["review_status"] == "Verified":
        raise CandidateFormatError("Verified is not an allowed candidate review status.")


def validate_document(document: Any) -> None:
    if not isinstance(document, dict) or document.get("schema_version") != SCHEMA_VERSION:
        raise CandidateFormatError("Unsupported canonical candidate schema version.")
    if document.get("adapter_version") != ADAPTER_VERSION or document.get("normalizer_version") != NORMALIZER_VERSION:
        raise CandidateFormatError("Adapter or normalizer version is missing/unsupported.")
    provenance = document.get("normalization_provenance")
    if (not isinstance(provenance, dict) or provenance.get("adapter_version") != document["adapter_version"]
            or provenance.get("normalizer_version") != document["normalizer_version"]):
        raise CandidateFormatError("Candidate normalization provenance has missing or mismatched version identifiers.")
    if not isinstance(document.get("batch_id"), str) or not document["batch_id"]:
        raise CandidateFormatError("batch_id is required.")
    if not isinstance(document.get("college"), dict) or not isinstance(document.get("candidates"), list):
        raise CandidateFormatError("college and candidates are required.")
    root_keys = {"schema_version", "adapter_version", "normalizer_version", "batch_id", "college", "normalized_at", "normalization_provenance",
                 "research_report_reference", "candidate_count", "candidates", "input_sha256"}
    if set(document) - root_keys or root_keys - {"input_sha256"} - set(document):
        raise CandidateFormatError("Candidate document keys differ from the canonical schema.")
    if document.get("candidate_count") != len(document["candidates"]):
        raise CandidateFormatError("candidate_count does not match candidates array length.")
    if "input_sha256" in document and (not isinstance(document["input_sha256"], str) or not _SHA256.fullmatch(document["input_sha256"])):
        raise CandidateFormatError("input_sha256 must be lowercase SHA-256.")
    references = []
    for candidate in document["candidates"]:
        validate_candidate(candidate)
        references.append(candidate["candidate_ref"])
        if candidate["college"] != document["college"]:
            raise CandidateFormatError("Candidate college identity differs from its file boundary.")
    if len(references) != len(set(references)):
        raise CandidateFormatError("Candidate references must be unique within a college document.")
    if not isinstance(document.get("normalized_at"), str) or not document["normalized_at"]:
        raise CandidateFormatError("normalized_at is required.")


class LegacyCandidateAdapter:
    """Converts the established, research-only BMSCE and Sir MVIT shapes."""

    def adapt_bmsce(self, source: str | Path | dict[str, Any], *, batch: CollegeBatch, source_registry: SourceRegistry,
                    normalized_at: str | None = None) -> dict[str, Any]:
        directory_id, campus_id = 3, 6
        batch_id = _reviewed_adapter_batch(batch, directory_id, campus_id)
        if not isinstance(source_registry, SourceRegistry) or source_registry.batch_id != batch_id:
            raise CandidateFormatError("Legacy candidates require the matching batch SourceRegistry.")
        payload = _load_json(source)
        institution = payload.get("institution")
        if not isinstance(institution, str) or "college of engineering" not in institution.casefold():
            raise CandidateFormatError("BMSCE adapter requires its matching institution source and directory/campus IDs 3/6.")
        college = _college_identity(directory_id, campus_id, institution, True)
        candidates: list[dict[str, Any]] = []
        category_map = {
            "buildings": ("building_or_location_label", "source_name"),
            "floor_facts": ("floor", "use_or_fact"),
            "room_code_groups": ("room_code_group", "department"),
            "laboratories": ("laboratory_or_named_space", "name"),
            "equipment": (None, "equipment_name_or_type"),
            "ambiguous_location_code_groups": ("source_observation", "department"),
            "source_level_conflicts": ("source_conflict", "topic"),
        }
        for collection, (default_type, wording_key) in category_map.items():
            rows = payload.get(collection, [])
            if not isinstance(rows, list):
                raise CandidateFormatError(f"BMSCE {collection} must be an array.")
            for row_index, row in enumerate(rows):
                if not isinstance(row, dict):
                    raise CandidateFormatError(f"BMSCE {collection}[{row_index}] must be an object.")
                evidence = row.get("evidence", {})
                additional_evidence = []
                if isinstance(evidence, list):
                    if not evidence or not all(isinstance(item, dict) for item in evidence):
                        raise CandidateFormatError(f"BMSCE {collection}[{row_index}] evidence list is malformed.")
                    additional_evidence = copy.deepcopy(evidence[1:])
                    evidence = evidence[0]
                if not isinstance(evidence, dict):
                    raise CandidateFormatError(f"BMSCE {collection}[{row_index}] evidence must be an object.")
                try:
                    source_record = source_registry.require_active_source_for_url(directory_id, evidence.get("source_url"))
                    resolved_additional_evidence = []
                    for additional in additional_evidence:
                        additional_source = source_registry.require_active_source_for_url(
                            directory_id, additional.get("source_url"),
                        )
                        resolved_additional_evidence.append({**additional, "source_id": additional_source["source_id"]})
                except (SourceRecordError, AttributeError, TypeError) as exc:
                    raise CandidateFormatError(f"BMSCE {collection}[{row_index}] source provenance is not active: {exc}") from exc
                record_type = default_type
                if collection == "equipment":
                    kind = str(row.get("equipment_type") or "").casefold()
                    record_type = "software_listing" if "software" in kind else "physical_equipment"
                    if "capacity" in kind or "capacity" in str(row.get("equipment_name_or_type") or "").casefold():
                        record_type = "utility"
                    if str(row.get("equipment_name_or_type") or "").casefold() in {"matlab", "cadence", "ansys", "e-tabs", "etabs"}:
                        record_type = "software_listing"
                wording = row.get(wording_key)
                if not isinstance(wording, str) or not wording:
                    wording = json.dumps(row, ensure_ascii=False, sort_keys=True)
                source_url = evidence.get("source_url")
                if not source_url:
                    raise CandidateFormatError(f"BMSCE {collection}[{row_index}] has no source URL.")
                evidence_text = evidence.get("description")
                if collection == "source_level_conflicts":
                    evidence_text = evidence.get("description") or row.get("review_note")
                seed = f"bmsce\0{collection}\0{row_index}\0{_digest(row)}"
                source_candidate_ref = row.get("candidate_ref")
                candidates.append(_make_record(
                    candidate_ref=_candidate_ref("bmsce", seed),
                    record_type=record_type,
                    wording=wording,
                    structured_observation={"legacy_collection": collection, "source_fields": copy.deepcopy(row)},
                    source_url=source_url, source_id=source_record["source_id"], document_sha256=None,
                    source_locator=_source_locator(evidence.get("source_section"), evidence.get("source_page")),
                    evidence_description=evidence_text, extraction_timestamp=None, extractor_version=None,
                    college=college, review_status=row.get("review_status"),
                    parent_claim=_legacy_parent(row),
                    uncertainty=row.get("review_note"), original_candidate_ref=source_candidate_ref,
                    original_source_record=row, additional_source_evidence=resolved_additional_evidence,
                ))
        return _document(batch_id, college, candidates, normalized_at, payload.get("research_report"))

    def adapt_sirmvit(self, source: str | Path | dict[str, Any], *, batch: CollegeBatch, source_registry: SourceRegistry,
                      normalized_at: str | None = None) -> dict[str, Any]:
        directory_id, campus_id = 1, 11
        batch_id = _reviewed_adapter_batch(batch, directory_id, campus_id)
        if not isinstance(source_registry, SourceRegistry) or source_registry.batch_id != batch_id:
            raise CandidateFormatError("Legacy candidates require the matching batch SourceRegistry.")
        payload = _load_json(source)
        institution = payload.get("institution")
        if not isinstance(institution, str) or "visvesvaraya institute of technology" not in institution.casefold():
            raise CandidateFormatError("Sir MVIT adapter requires its matching institution source and directory/campus IDs 1/11.")
        college = _college_identity(directory_id, campus_id, institution, True)
        rows = payload.get("candidates")
        if not isinstance(rows, list):
            raise CandidateFormatError("Sir MVIT candidates must be an array.")
        candidates = []
        for index, row in enumerate(rows):
            if not isinstance(row, dict):
                raise CandidateFormatError(f"Sir MVIT candidates[{index}] must be an object.")
            source_kind = row.get("record_type")
            record_type = _sir_record_type(source_kind, row)
            source_url = row.get("source_url")
            if not isinstance(source_url, str) or not source_url:
                raise CandidateFormatError(f"Sir MVIT candidates[{index}] has no source URL.")
            try:
                source_record = source_registry.require_active_source_for_url(directory_id, source_url)
            except SourceRecordError as exc:
                raise CandidateFormatError(f"Sir MVIT candidates[{index}] source provenance is not active: {exc}") from exc
            wording = row.get("published_name_or_description")
            if not isinstance(wording, str) or not wording:
                raise CandidateFormatError(f"Sir MVIT candidates[{index}] has no published wording.")
            candidates.append(_make_record(
                candidate_ref=f"sirmvit:{row.get('candidate_ref') or _candidate_ref('row', str(index))}",
                record_type=record_type,
                wording=wording,
                structured_observation={"legacy_record_type": source_kind, "source_fields": copy.deepcopy(row)},
                source_url=source_url, source_id=source_record["source_id"], document_sha256=None,
                source_locator=_source_locator(row.get("source_section"), row.get("source_page")),
                evidence_description=row.get("evidence_description"), extraction_timestamp=None,
                extractor_version=None, college=college, review_status=row.get("review_status"),
                parent_claim=row.get("parent_relationship"),
                uncertainty=row.get("uncertainty_or_conflict_notes"),
                original_candidate_ref=row.get("candidate_ref"), original_source_record=row,
            ))
        return _document(batch_id, college, candidates, normalized_at, payload.get("research_report"))


def _legacy_parent(row: dict[str, Any]) -> Any:
    for key in ("block_name_as_stated", "location_as_stated", "source_block_label", "department"):
        value = row.get(key)
        if value:
            return {"name_as_stated": value, "relationship": "source context only; application parent unresolved"}
    return None


def _sir_record_type(value: Any, row: dict[str, Any]) -> str:
    text = str(value or "").casefold()
    if text == "building_or_location_label":
        return "building_or_location_label"
    if text in {"building", "block"}:
        return "building"
    if text in {"floor_observation", "floor_location_observation", "floor"}:
        return "floor"
    if text in {"classroom", "room", "room_observation"}:
        return "room"
    if text in {"laboratory_or_named_space", "laboratory", "lab"}:
        return "laboratory_or_named_space"
    if text == "software_listing":
        return "software_listing"
    if text.startswith("equipment") or text in {"equipment_group", "physical_equipment"}:
        return "physical_equipment"
    if text.startswith("utility"):
        return "utility"
    if text.startswith("facility_claim"):
        return "facility"
    if text == "facility":
        return "facility"
    if text == "source_conflict":
        return "source_conflict"
    return "source_observation"


def _document(batch_id: str, college: dict[str, Any], candidates: list[dict[str, Any]],
              normalized_at: str | None, research_report: Any = None) -> dict[str, Any]:
    document = {
        "schema_version": SCHEMA_VERSION,
        "adapter_version": ADAPTER_VERSION,
        "normalizer_version": NORMALIZER_VERSION,
        "batch_id": batch_id,
        "college": copy.deepcopy(college),
        "normalized_at": normalized_at or _now(),
        "normalization_provenance": {"adapter_version": ADAPTER_VERSION, "normalizer_version": NORMALIZER_VERSION},
        "research_report_reference": research_report,
        "candidate_count": len(candidates),
        "candidates": candidates,
    }
    add_duplicate_warnings(candidates)
    validate_document(document)
    return document


def _normal_key(value: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def add_duplicate_warnings(candidates: list[dict[str, Any]]) -> None:
    """Flag likely repeated observations without merging or dropping any row."""
    groups: dict[tuple[str, str, str], list[dict[str, Any]]] = {}
    for row in candidates:
        parent = row.get("parent_relationship", {}).get("source_claim")
        key = (row["record_type"], _normal_key(row["source_wording"]), _normal_key(json.dumps(parent, ensure_ascii=False, sort_keys=True) if parent is not None else ""))
        groups.setdefault(key, []).append(row)
    for rows in groups.values():
        if len(rows) < 2:
            continue
        refs = sorted(row["candidate_ref"] for row in rows)
        for row in rows:
            warning = {
                "code": "possible_duplicate_observation",
                "candidate_refs": refs,
                "action": "review_only_no_automatic_merge",
            }
            if warning not in row["duplicate_warnings"]:
                row["duplicate_warnings"].append(warning)


def extraction_artifact_to_candidates(artifact: dict[str, Any], *, college: dict[str, Any],
                                      batch_id: str, source_registry: SourceRegistry | None = None) -> list[dict[str, Any]]:
    provenance = artifact.get("provenance") if isinstance(artifact, dict) else None
    if source_registry is None or source_registry.batch_id != batch_id or not isinstance(provenance, dict):
        raise CandidateFormatError("A matching source registry is required to normalize extraction artifacts.")
    directory_id = provenance.get("college_directory_id")
    source_id = provenance.get("source_registry_record_id")
    try:
        with source_registry.source_operation_lock(directory_id, source_id):
            source_registry.require_active_source(directory_id, source_id)
            return _active_extraction_artifact_to_candidates(
                artifact, college=college, batch_id=batch_id, source_registry=source_registry,
            )
    except CandidateFormatError:
        raise
    except Exception as exc:
        raise CandidateFormatError("Extraction source is quarantined or lacks valid active-state evidence.") from exc


def _active_extraction_artifact_to_candidates(artifact: dict[str, Any], *, college: dict[str, Any],
                                               batch_id: str, source_registry: SourceRegistry) -> list[dict[str, Any]]:
    """Convert one Step 21 artifact into source observations, not inferred facts."""
    if not isinstance(artifact, dict) or artifact.get("schema_version") != "batch_extraction_observation_v1":
        raise CandidateFormatError("Input is not a supported Step 21 extraction artifact.")
    if artifact.get("status") != "succeeded" or not isinstance(artifact.get("extraction"), dict):
        raise CandidateFormatError("Only successful Step 21 extraction artifacts can be normalized.")
    provenance = artifact.get("provenance")
    if not isinstance(provenance, dict) or provenance.get("batch_id") != batch_id:
        raise CandidateFormatError("Extraction artifact batch provenance is missing or mismatched.")
    if provenance.get("college_directory_id") != college["directory_id"]:
        raise CandidateFormatError("Extraction artifact directory ID does not match college workspace.")
    if provenance.get("campus_id") != college["campus_id_reference"]:
        raise CandidateFormatError("Extraction artifact campus ID reference does not match college workspace.")
    if provenance.get("cached_content_sha256") is not None and not _SHA256.fullmatch(provenance["cached_content_sha256"]):
        raise CandidateFormatError("Extraction artifact contains invalid document hash.")
    extraction = artifact["extraction"]
    observations: list[tuple[str, str, dict[str, Any], dict[str, Any], Any, str, list[str]]] = []
    if extraction.get("document_type") == "html":
        for section in extraction.get("sections", []):
            for block_index, text in enumerate(section.get("text_blocks", []), 1):
                if isinstance(text, str) and text:
                    observations.append(("source_observation", text,
                        {"section_id": section.get("section_id"), "heading": section.get("heading"), "text_block_index": block_index},
                        {"section": section.get("heading"), "page": None, "html_section_id": section.get("section_id")},
                        None, "Needs Review", ["Source prose is preserved without inferring a building, floor, room, equipment, or parent relationship."]))
        for table in extraction.get("tables", []):
            rows = table.get("rows", [])
            heading = " / ".join(str(item) for item in table.get("heading_path", []) if item)
            locator = {"section": table.get("caption") or heading or "HTML table", "page": None, "html_section_id": None}
            structured = _structured_table_observations(table, context=heading)
            if structured:
                observations.extend((kind, wording, fields, locator, parent, review_status, notes)
                                    for kind, wording, fields, parent, review_status, notes in structured)
            else:
                wording = _table_wording(rows)
                label = table.get("source_label")
                kind = "software_listing" if label == "software_listing_claim" else (
                    "physical_equipment" if label == "equipment_listing_claim" else "source_observation")
                observations.append((kind, wording, {"table_id": table.get("table_id"), "caption": table.get("caption"), "headers": table.get("headers"), "rows": copy.deepcopy(rows)},
                                     locator, None, "Needs Review", ["Table could not be mapped from explicit headers to a complete infrastructure schema; the source rows remain unclassified observations."]))
    elif extraction.get("document_type") == "pdf":
        for page in extraction.get("pages", []):
            page_number = page.get("page_number")
            text = page.get("text")
            if isinstance(text, str) and text:
                observations.append(("source_observation", text, {"page_number": page_number, "text_status": page.get("text_status")},
                                     {"section": None, "page": page_number, "html_section_id": None}, None, "Needs Review",
                                     ["PDF prose is preserved without inferring infrastructure records or parent relationships."]))
            for table in page.get("tables", []):
                rows = table.get("rows", [])
                heading = " ".join(str(item) for item in (table.get("caption"),))
                locator = {"section": table.get("caption") or "PDF table", "page": page_number, "html_section_id": None}
                structured = _structured_table_observations(table, context=heading)
                if structured:
                    observations.extend((kind, wording, fields, locator, parent, review_status, notes)
                                        for kind, wording, fields, parent, review_status, notes in structured)
                else:
                    wording = _table_wording(rows)
                    label = table.get("source_label")
                    kind = "software_listing" if label == "software_listing_claim" else (
                        "physical_equipment" if label == "equipment_listing_claim" else "source_observation")
                    observations.append((kind, wording, {"table_id": table.get("table_id"), "page_number": page_number, "rows": copy.deepcopy(rows)},
                                         locator, None, "Needs Review", ["PDF table headings are not explicit enough for automatic field mapping; rows remain source observations."]))
    else:
        raise CandidateFormatError("Step 21 artifact has unsupported document_type.")

    results = []
    for index, (record_type, wording, fields, locator, parent_claim, review_status, uncertainty) in enumerate(observations, 1):
        if not wording:
            continue
        seed = f"{provenance['source_registry_record_id']}\0{provenance.get('cached_content_sha256')}\0{locator}\0{index}\0{wording}"
        results.append(_make_record(
            candidate_ref=_candidate_ref("extract", seed), record_type=record_type,
            wording=wording, structured_observation=fields,
            source_url=provenance.get("source_url"), source_id=provenance.get("source_registry_record_id"),
            document_sha256=provenance.get("cached_content_sha256"), source_locator=locator,
            evidence_description="Text/table structure extracted from cached source; content is not independently verified.",
            extraction_timestamp=artifact.get("extracted_at"), extractor_version=artifact.get("extractor_version"),
            college=college, review_status=review_status, parent_claim=parent_claim,
            uncertainty=uncertainty,
        ))
    return results


def _structured_table_observations(table: dict[str, Any], *, context: str) -> list[tuple[str, str, dict[str, Any], Any, str, list[str]]]:
    """Map only explicitly headed infrastructure table columns to candidate facts."""
    if not isinstance(table, dict) or not isinstance(table.get("rows"), list):
        return []
    headers = table.get("headers") or []
    headers = [str(value or "").strip() for value in headers]
    if not any(headers):
        return []
    normalized_headers = [re.sub(r"[^a-z0-9]+", " ", value.casefold()).strip() for value in headers]
    normalized_context = re.sub(r"[^a-z0-9]+", " ", context.casefold()).strip()
    source_context = " ".join(filter(None, (normalized_context, str(table.get("caption") or "").casefold())))

    def column(*patterns: str) -> int | None:
        for index, header in enumerate(normalized_headers):
            if any(re.fullmatch(pattern, header) for pattern in patterns):
                return index
        return None

    building_col = column(r"building", r"building name", r"block", r"block name", r"building block")
    floor_col = column(r"floor", r"floor name", r"floor number", r"floor no", r"level", r"level name", r"level number")
    room_col = column(r"room", r"room name", r"room no", r"room number", r"classroom", r"classroom name", r"laboratory", r"lab", r"lab name", r"space name")
    equipment_col = column(r"equipment", r"equipment name", r"instrument", r"instrument name", r"device", r"device name", r"asset", r"asset name", r"item", r"item name")
    name_col = column(r"name", r"facility name", r"building name", r"block name", r"room name", r"lab name", r"laboratory name", r"equipment name", r"device name", r"asset name", r"item name")
    category_col = column(r"category", r"building category", r"building type", r"block type")
    floor_number_col = column(r"floor number", r"floor no", r"level number", r"level no")
    room_number_col = column(r"room number", r"room no", r"room code", r"classroom number", r"lab number")
    room_type_col = column(r"room type", r"space type", r"facility type")
    equipment_type_col = column(r"equipment type", r"instrument type", r"device type", r"asset type", r"item type")
    quantity_col = column(r"quantity", r"qty", r"number of units", r"count")
    capacity_col = column(r"capacity", r"seating capacity")
    department_col = column(r"department", r"department name", r"department school")
    context_building = bool(re.search(r"\b(building|buildings|block|blocks|campus facilities)\b", source_context))
    context_floor = bool(re.search(r"\b(floor|floors|level|levels)\b", source_context))
    context_room = bool(re.search(r"\b(room|rooms|classroom|classrooms|laboratory|laboratories|labs|spaces)\b", source_context))
    context_equipment = bool(re.search(r"\b(equipment|instruments|devices|assets|inventory)\b", source_context))

    if equipment_col is not None and (context_equipment or equipment_type_col is not None or table.get("source_label") == "equipment_listing_claim"):
        record_type = "physical_equipment"
        item_col = equipment_col
    elif room_col is not None and (context_room or building_col is not None and (floor_col is not None or room_number_col is not None)):
        record_type = "laboratory_or_named_space" if re.search(r"\b(laboratory|laboratories|labs)\b", source_context) else "room"
        item_col = room_col
    elif floor_col is not None and (context_floor or building_col is not None):
        record_type = "floor"
        item_col = floor_col
    elif (building_col is not None or name_col is not None and context_building) and (context_building or building_col is not None):
        record_type = "building"
        item_col = building_col if building_col is not None else name_col
    else:
        return []

    def cell_value(row: dict[str, Any], index: int | None) -> str:
        if index is None or index >= len(row.get("cells", [])):
            return ""
        cell = row["cells"][index]
        if not isinstance(cell, dict):
            return ""
        return str(cell.get("value") or "").strip()

    results = []
    for row in table["rows"]:
        if not isinstance(row, dict):
            continue
        cells = row.get("cells", [])
        if any(cell.get("is_header") for cell in cells if isinstance(cell, dict)):
            continue
        item_name = cell_value(row, item_col)
        if not item_name:
            continue
        values = [str(cell.get("value") or "").strip() for cell in cells if isinstance(cell, dict)]
        header_evidence = "\t".join(headers)
        row_evidence = "\t".join(values)
        wording = f"{header_evidence}\n{row_evidence}" if header_evidence else row_evidence
        parent_claim = {}
        if building_col is not None and item_col != building_col:
            building_value = cell_value(row, building_col)
            if building_value:
                parent_claim["building_name_as_stated"] = building_value
        if floor_col is not None and record_type in {"room", "laboratory_or_named_space", "physical_equipment"} and item_col != floor_col:
            floor_value = cell_value(row, floor_col)
            if floor_value:
                parent_claim["floor_name_or_number_as_stated"] = floor_value
        fields: dict[str, Any] = {
            "table_id": table.get("table_id"),
            "row_number": row.get("row_number"),
            "source_headers": headers,
            "name": item_name,
        }
        if record_type == "building":
            category = cell_value(row, category_col)
            if category:
                fields["category"] = category
        if record_type == "floor":
            if floor_number_col is not None:
                number = cell_value(row, floor_number_col)
                if number:
                    fields["floor_number"] = number
            parent = cell_value(row, building_col)
            if parent:
                parent_claim["building_name_as_stated"] = parent
        if record_type in {"room", "laboratory_or_named_space"}:
            room_number = cell_value(row, room_number_col)
            room_type = cell_value(row, room_type_col)
            department = cell_value(row, department_col)
            capacity = cell_value(row, capacity_col)
            if room_number:
                fields["room_number"] = room_number
            if room_type:
                fields["room_type"] = room_type
            if department:
                fields["department"] = department
            if capacity:
                fields["capacity"] = capacity
        if record_type == "physical_equipment":
            item_type = cell_value(row, equipment_type_col)
            quantity = cell_value(row, quantity_col)
            if item_type:
                fields["equipment_type"] = item_type
            if quantity:
                fields["quantity"] = quantity
        complete = (
            (record_type == "building" and bool(fields.get("name") and fields.get("category")))
            or (record_type == "floor" and bool(fields.get("name") and fields.get("floor_number") and parent_claim.get("building_name_as_stated")))
            or (record_type in {"room", "laboratory_or_named_space"} and bool(fields.get("name") and fields.get("room_number") and fields.get("room_type") and parent_claim.get("building_name_as_stated") and parent_claim.get("floor_name_or_number_as_stated")))
            or (record_type == "physical_equipment" and bool(fields.get("name") and fields.get("equipment_type") and fields.get("quantity") and parent_claim.get("building_name_as_stated") and parent_claim.get("floor_name_or_number_as_stated")))
        )
        results.append((
            record_type,
            wording,
            fields,
            parent_claim or None,
            "Candidate for Import" if complete else "Needs Review",
            ["Fields were copied from explicit source table headers. Parent claims remain unresolved until a human confirms the exact campus/building/floor/room mapping."] if parent_claim else ["Fields were copied from explicit source table headers. No parent relationship was stated in this row."],
        ))
    return results


def _table_wording(rows: Any) -> str:
    if not isinstance(rows, list):
        return ""
    lines = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        cells = row.get("cells", [])
        values = [cell.get("value", "") for cell in cells if isinstance(cell, dict)] if isinstance(cells, list) else []
        lines.append("\t".join(str(value) for value in values))
    return "\n".join(lines)


class InfrastructureCandidateNormalizer:
    """Normalize a batch into isolated per-college candidate files."""

    def __init__(self, batch: Any, *, normalized_at: str | None = None):
        self.batch = batch
        self.normalized_at = normalized_at or _now()

    def run_batch(self, *, legacy_candidate_paths: dict[int, str | Path] | None = None) -> dict[str, Any]:
        manifest = self.batch.manifest
        if len(manifest.get("colleges", [])) != 24:
            raise CandidateFormatError("Candidate normalization requires the complete 24-college batch.")
        legacy_candidate_paths = legacy_candidate_paths or {}
        results = []
        for college_entry in manifest["colleges"]:
            directory_id = college_entry["directory_id"]
            result = self._normalize_college(college_entry, legacy_candidate_paths.get(directory_id))
            results.append(result)
        summary = {
            "schema_version": "candidate_batch_summary_v1",
            "batch_id": manifest["batch_id"],
            "snapshot_hash": manifest["snapshot_hash"],
            "normalizer_version": NORMALIZER_VERSION,
            "normalized_at": self.normalized_at,
            "college_count": 24,
            "summary": {
                "succeeded": sum(row["status"] == "succeeded" for row in results),
                "partial": sum(row["status"] == "partial" for row in results),
                "failed": sum(row["status"] == "failed" for row in results),
                "blocked_campus_association": sum(row["campus_association_status"] == "blocked_pending_human_identity_review" for row in results),
                "candidate_count": sum(row["candidate_count"] for row in results),
            },
            "colleges": results,
        }
        _write_versioned_summary(
            self.batch.directory,
            "candidate_batch_summary",
            _canonical(summary) + b"\n",
        )
        return summary

    def _normalize_college(self, entry: dict[str, Any], legacy_path: str | Path | None) -> dict[str, Any]:
        directory_id = entry["directory_id"]
        confirmed = bool((entry.get("identity_resolution") or {}).get("decision") == "confirmed_for_research"
                         and (entry.get("identity_resolution") or {}).get("confirmed_campus_id") == entry.get("campus_id"))
        college = _college_identity(directory_id, entry.get("campus_id"), entry.get("institution_name") or "Unknown institution", confirmed)
        rows: list[dict[str, Any]] = []
        input_hashes: dict[str, str] = {"directory_snapshot": self.batch.manifest["snapshot_hash"]}
        errors = []
        try:
            require_campus_identity_review(self.batch, directory_id, entry.get("campus_id"))
            if legacy_path is not None:
                adapter = LegacyCandidateAdapter()
                legacy_registry = SourceRegistry(self.batch)
                if directory_id == 3:
                    if entry.get("campus_id") != 6:
                        raise CandidateFormatError("BMSCE candidate source is only bound to directory ID 3 / campus ID 6.")
                    document = adapter.adapt_bmsce(legacy_path, batch=self.batch, source_registry=legacy_registry,
                        normalized_at=self.normalized_at)
                elif directory_id == 1:
                    if entry.get("campus_id") != 11:
                        raise CandidateFormatError("Sir MVIT candidate source is only bound to directory ID 1 / campus ID 11.")
                    document = adapter.adapt_sirmvit(legacy_path, batch=self.batch, source_registry=legacy_registry,
                        normalized_at=self.normalized_at)
                else:
                    raise CandidateFormatError("Legacy adapters are currently defined only for BMSCE and Sir MVIT directory IDs.")
                rows.extend(document["candidates"])
                input_hashes[f"legacy:{directory_id}"] = hashlib.sha256(Path(legacy_path).read_bytes()).hexdigest()
            extraction_dir = self.batch.directory / Path(entry["workspace"]) / "extractions"
            extraction_artifacts = sorted(extraction_dir.glob("*.json")) if extraction_dir.exists() else []
            extraction_registry = SourceRegistry(self.batch) if extraction_artifacts else None
            active_source_ids = {
                source["source_id"] for source in extraction_registry.list_active_sources(directory_id)
            } if extraction_registry is not None else set()
            for artifact_path in extraction_artifacts:
                raw = artifact_path.read_bytes()
                try:
                    artifact = json.loads(raw.decode("utf-8"))
                    provenance = artifact.get("provenance") if isinstance(artifact, dict) else None
                    source_id = provenance.get("source_registry_record_id") if isinstance(provenance, dict) else None
                    if not isinstance(source_id, str) or source_id not in active_source_ids:
                        # Historical, missing-state, and quarantined source artifacts are never normalized.
                        continue
                    input_hashes[f"extraction:{artifact_path.name}"] = hashlib.sha256(raw).hexdigest()
                    rows.extend(extraction_artifact_to_candidates(
                        artifact, college=college, batch_id=self.batch.batch_id,
                        source_registry=extraction_registry,
                    ))
                except Exception as exc:
                    errors.append({"artifact": artifact_path.name, "error": str(exc)})
            # Legacy adapter files carry the same stable campus-reference shape; update the identity gate from live batch state.
            for candidate in rows:
                candidate["college"] = copy.deepcopy(college)
            add_duplicate_warnings(rows)
            document = _document(self.batch.batch_id, college, rows, self.normalized_at)
            input_hashes["identity_gate"] = _digest({
                "campus_id_reference": college["campus_id_reference"],
                "campus_association_status": college["campus_association_status"],
            })
            input_hashes["adapter_version"] = _digest(ADAPTER_VERSION)
            input_hashes["normalizer_version"] = _digest(NORMALIZER_VERSION)
            input_digest = _digest(input_hashes)
            document["input_sha256"] = input_digest
            document["normalization_provenance"] = {
                "adapter_version": ADAPTER_VERSION,
                "normalizer_version": NORMALIZER_VERSION,
                "input_sha256": input_digest,
                "input_hashes": input_hashes,
            }
            validate_document(document)
            destination = self.batch.directory / Path(entry["workspace"]) / f"candidates_{input_digest[:16]}.json"
            if destination.exists():
                existing = json.loads(destination.read_text(encoding="utf-8"))
                validate_document(existing)
                if (existing.get("input_sha256") != input_digest
                        or existing.get("adapter_version") != ADAPTER_VERSION
                        or existing.get("normalizer_version") != NORMALIZER_VERSION
                        or existing.get("normalization_provenance", {}).get("input_sha256") != input_digest):
                    raise CandidateFormatError("Existing versioned candidate output does not match its input digest.")
                document = existing
            else:
                _atomic_create(destination, _canonical(document) + b"\n")
            status = "partial" if errors else "succeeded"
            refs = [row["candidate_ref"] for row in document["candidates"]]
            checkpoint_id = _digest({"directory_id": directory_id, "inputs": input_hashes, "normalizer": NORMALIZER_VERSION})
            if entry.get("state") != "identity_blocked":
                try:
                    current = self.batch.college(directory_id).get("checkpoint")
                    if not current or current.get("checkpoint_id") != checkpoint_id:
                        self.batch.record_checkpoint(directory_id, checkpoint_id=checkpoint_id,
                            stage="candidate_normalization", completed_units=refs,
                            input_hashes=input_hashes, metadata={"status": status, "candidate_count": len(refs), "normalizer_version": NORMALIZER_VERSION})
                except Exception as exc:
                    errors.append({"error": "checkpoint_error", "details": str(exc)})
                    status = "partial"
            return {"directory_id": directory_id, "campus_id_reference": entry.get("campus_id"),
                    "campus_association_status": college["campus_association_status"], "status": status,
                    "candidate_count": len(document["candidates"]), "candidate_file": destination.relative_to(self.batch.directory).as_posix(),
                    "input_sha256": input_digest, "errors": errors}
        except Exception as exc:
            return {"directory_id": directory_id, "campus_id_reference": entry.get("campus_id"),
                    "campus_association_status": college["campus_association_status"], "status": "failed",
                    "candidate_count": 0, "candidate_file": None, "input_sha256": None,
                    "errors": [{"error": type(exc).__name__, "details": str(exc)}]}


def _atomic_create(path: Path, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{hashlib.sha256(content).hexdigest()[:12]}.tmp")
    try:
        with temporary.open("xb") as stream:
            stream.write(content)
            stream.flush()
        try:
            os.link(temporary, path)
        except FileExistsError:
            raise CandidateFormatError(f"Output already exists: {path}")
    finally:
        try:
            temporary.unlink()
        except OSError:
            pass


def _write_versioned_summary(directory: Path, stem: str, content: bytes) -> Path:
    digest = hashlib.sha256(content).hexdigest()
    path = directory / f"{stem}_{digest}.json"
    try:
        _atomic_create(path, content)
    except CandidateFormatError as exc:
        if not path.is_file() or path.read_bytes() != content:
            raise
    return path
