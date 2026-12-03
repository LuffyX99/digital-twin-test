import ast
import hashlib
import json
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path
from datetime import datetime, timezone

from services.college_batch_state import create_batch
from services.college_directory_snapshot import snapshot_hash
from services.infrastructure_candidate_format import (
    ADAPTER_VERSION,
    ALLOWED_REVIEW_STATUSES,
    SCHEMA_VERSION,
    CandidateFormatError,
    InfrastructureCandidateNormalizer,
    LegacyCandidateAdapter,
    _structured_table_observations,
    add_duplicate_warnings,
    extraction_artifact_to_candidates,
    validate_candidate,
    validate_document,
)
from services.source_registry import SourceRegistry


PROJECT = Path(__file__).resolve().parents[1]
BMSCE_PATH = PROJECT / "data/candidates/bmsce_infrastructure_candidates.json"
SIRMVIT_PATH = PROJECT / "data/candidates/sirmvit_infrastructure_candidates.json"


def make_snapshot():
    entries = [{
        "directory_id": directory_id,
        "campus_id": 11 if directory_id == 1 else 6 if directory_id == 3 else 200 + directory_id,
        "institution_name": f"College {directory_id}",
        "category": "Engineering",
        "campus_name": f"Campus {directory_id}",
        "campus_identity_status": "Unverified",
        "campus_identity_classification": "unverified_directory",
        "mapping_status": "resolved",
        "issues": ["campus_identity_unverified"],
    } for directory_id in range(1, 25)]
    value = {"schema_version": "college_directory_snapshot_v1", "generated_at": "2026-11-28T10:00:00Z",
             "expected_directory_count": 24, "observed_directory_count": 24, "entries": entries, "issues": []}
    value["sha256"] = snapshot_hash(value)
    return value


def evidence(url="https://example.edu/report.pdf"):
    return {"source_url": url, "source_section": "Annexure 1", "source_page": "PDF page 4",
            "description": "The source explicitly lists the observation."}


def seed_legacy_registry(batch, directory_paths):
    registry = SourceRegistry(batch)
    registry.initialize()
    for directory_id, path in directory_paths.items():
        payload = json.loads(Path(path).read_text(encoding="utf-8")) if not isinstance(path, dict) else path
        urls = set()
        def visit(value):
            if isinstance(value, dict):
                url = value.get("source_url")
                if isinstance(url, str) and url:
                    urls.add(url)
                for child in value.values():
                    visit(child)
            elif isinstance(value, list):
                for child in value:
                    visit(child)
        visit(payload)
        for url in sorted(urls):
            registry.register_source(directory_id, url, source_type_claim="website", discovery_method="test fixture registry provenance")
    return registry


class CandidateFormatTests(unittest.TestCase):
    def setUp(self):
        self.bms_before = hashlib.sha256(BMSCE_PATH.read_bytes()).hexdigest()
        self.sir_before = hashlib.sha256(SIRMVIT_PATH.read_bytes()).hexdigest()
        self.adapter = LegacyCandidateAdapter()
        self.temp = tempfile.TemporaryDirectory()
        self.batch = create_batch(make_snapshot(), Path(self.temp.name) / "research_batches", batch_id="adapter-test-batch")
        for directory_id in (1, 3):
            self.batch.transition_college(directory_id, "identity_review", actor="test", reason="Test fixture review")
            self.batch.record_identity_resolution(
                directory_id, decision="confirmed_for_research", reviewer_identity="Test reviewer",
                reviewer_role="Test fixture", reviewed_at=datetime.now(timezone.utc).isoformat(),
                evidence_checked=["Test fixture evidence"], notes="Test fixture only",
            )
        self.registry = SourceRegistry(self.batch)
        self.registry.initialize()

    def tearDown(self):
        self.assertEqual(hashlib.sha256(BMSCE_PATH.read_bytes()).hexdigest(), self.bms_before)
        self.assertEqual(hashlib.sha256(SIRMVIT_PATH.read_bytes()).hexdigest(), self.sir_before)
        self.temp.cleanup()

    def test_direct_adapters_require_a_matching_reviewed_batch(self):
        with self.assertRaises(TypeError):
            self.adapter.adapt_sirmvit(
                SIRMVIT_PATH, batch_id=self.batch.batch_id, identity_confirmed=True,
            )

        unreviewed = create_batch(make_snapshot(), Path(self.temp.name) / "unreviewed", batch_id="adapter-unreviewed")
        with self.assertRaises(CandidateFormatError):
            self.adapter.adapt_sirmvit(SIRMVIT_PATH, batch=unreviewed, source_registry=SourceRegistry(unreviewed))

        changed = make_snapshot()
        changed["entries"][0]["campus_id"] = 999
        changed["sha256"] = snapshot_hash(changed)
        mismatched = create_batch(changed, Path(self.temp.name) / "mismatched", batch_id="adapter-mismatched")
        mismatched.transition_college(1, "identity_review", actor="test", reason="Test fixture review")
        mismatched.record_identity_resolution(
            1, decision="confirmed_for_research", reviewer_identity="Test reviewer",
            reviewer_role="Test fixture", reviewed_at=datetime.now(timezone.utc).isoformat(),
            evidence_checked=["Test fixture evidence"], notes="Test fixture only",
        )
        with self.assertRaises(CandidateFormatError):
            self.adapter.adapt_sirmvit(SIRMVIT_PATH, batch=mismatched, source_registry=SourceRegistry(mismatched))

    def test_normalization_requires_review_and_keeps_other_colleges_isolated(self):
        with tempfile.TemporaryDirectory() as tmp:
            batch = create_batch(make_snapshot(), Path(tmp) / "research_batches", batch_id="unreviewed-normalizer")
            batch.transition_college(1, "identity_review", actor="test", reason="Test fixture review")
            batch.record_identity_resolution(
                1, decision="confirmed_for_research", reviewer_identity="Test reviewer",
                reviewer_role="Test fixture", reviewed_at="2026-11-28T12:00:00Z",
                evidence_checked=["Test fixture evidence"], notes="Test fixture only",
            )
            result = InfrastructureCandidateNormalizer(batch).run_batch()
            rows = {row["directory_id"]: row for row in result["colleges"]}
            self.assertEqual(rows[1]["status"], "succeeded")
            self.assertEqual(rows[2]["status"], "failed")
            self.assertEqual(rows[2]["candidate_file"], None)
            self.assertEqual(batch.college(2)["state"], "pending")

    def test_stale_candidate_output_is_rejected_without_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            batch = create_batch(make_snapshot(), Path(tmp) / "research_batches", batch_id="stale-output")
            batch.transition_college(1, "identity_review", actor="test", reason="Test fixture review")
            batch.record_identity_resolution(
                1, decision="confirmed_for_research", reviewer_identity="Test reviewer",
                reviewer_role="Test fixture", reviewed_at="2026-11-28T12:00:00Z",
                evidence_checked=["Test fixture evidence"], notes="Test fixture only",
            )
            normalizer = InfrastructureCandidateNormalizer(batch, normalized_at="2026-11-28T10:00:00Z")
            first = normalizer.run_batch()
            path = batch.directory / first["colleges"][0]["candidate_file"]
            stale = json.loads(path.read_text(encoding="utf-8"))
            stale["normalization_provenance"]["input_sha256"] = "0" * 64
            path.write_text(json.dumps(stale), encoding="utf-8")
            before = path.read_bytes()
            second = normalizer.run_batch()
            self.assertEqual(second["colleges"][0]["status"], "failed")
            self.assertEqual(path.read_bytes(), before)

    def test_canonical_schema_and_forbidden_verified_status(self):
        document = self.adapter.adapt_sirmvit({
            "institution": "Sir M. Visvesvaraya Institute of Technology (Sir MVIT), Bengaluru", "candidates": [{
                "candidate_ref": "building_or_location_label:001", "record_type": "building_or_location_label",
                "published_name_or_description": "MAIN BLOCK", "source_url": "https://example.edu/report.pdf",
                "source_section": "Disclosure", "source_page": "PDF page 1", "evidence_description": "Names a block.",
                "review_status": "Needs Review", "parent_relationship": None, "uncertainty_or_conflict_notes": [],
            }],
        }, batch=self.batch, source_registry=seed_legacy_registry(self.batch, {1: {
            "institution": "Sir M. Visvesvaraya Institute of Technology (Sir MVIT), Bengaluru", "candidates": [{
                "source_url": "https://example.edu/report.pdf"}]}}),
            normalized_at="2026-11-28T10:00:00Z")
        validate_document(document)
        self.assertEqual(document["schema_version"], SCHEMA_VERSION)
        self.assertEqual(document["adapter_version"], ADAPTER_VERSION)
        self.assertEqual(document["college"]["directory_id"], 1)
        self.assertEqual(document["college"]["campus_id_reference"], 11)
        self.assertEqual(document["college"]["campus_association_status"], "identity_confirmed_for_research")
        self.assertEqual(document["candidates"][0]["review_status"], "Needs Review")
        self.assertRegex(document["candidates"][0]["provenance"]["source_id"], r"^src_[a-f0-9]{24}$")
        self.assertEqual(ALLOWED_REVIEW_STATUSES, {"Needs Review", "Parent Relationship Unconfirmed", "Source Conflict", "Candidate for Import"})
        invalid = json.loads(json.dumps(document))
        invalid["candidates"][0]["review_status"] = "Verified"
        with self.assertRaises(CandidateFormatError):
            validate_document(invalid)

    def test_bmsce_legacy_artifact_without_current_registry_provenance_stays_blocked(self):
        before = BMSCE_PATH.read_bytes()
        with self.assertRaises(CandidateFormatError):
            self.adapter.adapt_bmsce(BMSCE_PATH, batch=self.batch, source_registry=self.registry,
                normalized_at="2026-11-28T10:00:00Z")
        self.assertEqual(BMSCE_PATH.read_bytes(), before)

    def test_legacy_adapter_rejects_quarantined_and_unregistered_source_provenance(self):
        payload = {
            "institution": "Sir M. Visvesvaraya Institute of Technology (Sir MVIT), Bengaluru",
            "candidates": [{"record_type": "building", "published_name_or_description": "Block A",
                            "source_url": "https://example.edu/legacy.pdf"}],
        }
        registry = SourceRegistry(self.batch)
        registry.initialize()
        source = registry.register_source(1, payload["candidates"][0]["source_url"],
            source_type_claim="website", discovery_method="test fixture")
        with self.assertRaises(CandidateFormatError):
            self.adapter.adapt_sirmvit(payload, batch=self.batch, source_registry=registry)
        registry.record_metadata_conflict(1, source["source_id"],
            {**source["registered_metadata"], "document_version": "conflicting"}, reason="test conflict")
        with self.assertRaises(CandidateFormatError):
            self.adapter.adapt_sirmvit(payload, batch=self.batch, source_registry=registry)

    def test_sirmvit_legacy_artifact_without_current_registry_provenance_stays_blocked(self):
        before = SIRMVIT_PATH.read_bytes()
        with self.assertRaises(CandidateFormatError):
            self.adapter.adapt_sirmvit(SIRMVIT_PATH, batch=self.batch, source_registry=self.registry,
                normalized_at="2026-11-28T10:00:00Z")
        self.assertEqual(SIRMVIT_PATH.read_bytes(), before)

    def test_extraction_artifacts_convert_without_invented_parents_and_keep_provenance(self):
        self.batch.transition_college(4, "identity_review", actor="test", reason="Test fixture review")
        self.batch.record_identity_resolution(
            4, decision="confirmed_for_research", reviewer_identity="Test reviewer",
            reviewer_role="Test fixture", reviewed_at=datetime.now(timezone.utc).isoformat(),
            evidence_checked=["Test fixture evidence"], notes="Test fixture only",
        )
        registry = SourceRegistry(self.batch)
        registry.initialize()
        source = registry.register_source(
            4, "https://example.edu/facilities", source_type_claim="website", discovery_method="test fixture",
        )
        college = {"directory_id": 4, "campus_id_reference": 204, "institution_name": "College 4",
                   "campus_association_status": "blocked_pending_human_identity_review"}
        artifact = {
            "schema_version": "batch_extraction_observation_v1", "status": "succeeded",
            "extractor_version": "html_pdf_extractor_v1.0.0", "extracted_at": "2026-11-28T10:00:00Z",
            "provenance": {"batch_id": self.batch.batch_id, "college_directory_id": 4, "campus_id": 204,
                "institution_name": "College 4", "source_registry_record_id": source["source_id"],
                "source_url": "https://example.edu/facilities", "cached_content_sha256": "b" * 64},
            "extraction": {"document_type": "html", "sections": [{"section_id": "section-1", "heading": "Facilities",
                "text_blocks": ["Block C has a library."]}], "tables": [{"table_id": "html-table-1", "caption": "Software",
                "source_label": "software_listing_claim", "headers": ["Name"], "rows": [{"row_number": 1,
                    "cells": [{"value": "MATLAB", "column_index": 0}]}]}]},
        }
        records = extraction_artifact_to_candidates(
            artifact, college=college, batch_id=self.batch.batch_id, source_registry=registry,
        )
        self.assertEqual([row["record_type"] for row in records], ["source_observation", "software_listing"])
        self.assertEqual(records[0]["source_wording"], "Block C has a library.")
        self.assertEqual(records[0]["college"]["campus_id_reference"], 204)
        self.assertEqual(records[0]["college"]["campus_association_status"], "blocked_pending_human_identity_review")
        self.assertEqual(records[0]["provenance"]["source_id"], source["source_id"])
        self.assertEqual(records[0]["provenance"]["document_sha256"], "b" * 64)
        self.assertIsNone(records[0]["parent_relationship"]["source_claim"])
        self.assertEqual(records[1]["source_wording"], "MATLAB")
        registry.record_metadata_conflict(
            4, source["source_id"],
            {**source["registered_metadata"], "document_version": "conflicting"},
            reason="Test-only conflict.",
        )
        with self.assertRaises(CandidateFormatError):
            extraction_artifact_to_candidates(
                artifact, college=college, batch_id=self.batch.batch_id, source_registry=registry,
            )

    def test_explicit_infrastructure_table_headers_preserve_unresolved_parent_claims(self):
        rows = _structured_table_observations({
            "table_id": "table-1",
            "headers": ["Building", "Floor", "Floor Number"],
            "rows": [{"row_number": 2, "cells": [
                {"value": "Academic Block", "column_index": 0},
                {"value": "Ground Floor", "column_index": 1},
                {"value": "0", "column_index": 2},
            ]}],
        }, context="Floor schedule")
        self.assertEqual(len(rows), 1)
        record_type, wording, fields, parent_claim, status, _ = rows[0]
        self.assertEqual(record_type, "floor")
        self.assertEqual(fields["name"], "Ground Floor")
        self.assertEqual(fields["floor_number"], "0")
        self.assertEqual(parent_claim, {"building_name_as_stated": "Academic Block"})
        self.assertEqual(status, "Candidate for Import")
        self.assertEqual(wording, "Building\tFloor\tFloor Number\nAcademic Block\tGround Floor\t0")

    def test_duplicate_warning_does_not_merge_or_discard_observations(self):
        registry = seed_legacy_registry(self.batch, {1: {"institution": "Sir M. Visvesvaraya Institute of Technology (Sir MVIT), Bengaluru", "candidates": [{"source_url": "https://example.edu/test"}]}})
        document = self.adapter.adapt_sirmvit({"institution": "Sir M. Visvesvaraya Institute of Technology (Sir MVIT), Bengaluru", "candidates": [{"record_type": "building", "published_name_or_description": "BLOCK A", "source_url": "https://example.edu/test", "review_status": "Needs Review"}]}, batch=self.batch, source_registry=registry, normalized_at="2026-11-28T10:00:00Z")
        sample = document["candidates"][0]
        duplicate = json.loads(json.dumps(sample))
        duplicate["candidate_ref"] = "synthetic-test-copy"
        rows = [sample, duplicate]
        add_duplicate_warnings(rows)
        self.assertEqual(len(rows), 2)
        self.assertEqual(len(rows[0]["duplicate_warnings"]), 1)
        self.assertEqual(rows[0]["duplicate_warnings"][0]["action"], "review_only_no_automatic_merge")

    def test_repeat_normalization_is_deterministic(self):
        payload = {"institution": "Sir M. Visvesvaraya Institute of Technology (Sir MVIT), Bengaluru", "candidates": [{"record_type": "building", "published_name_or_description": "BLOCK A", "source_url": "https://example.edu/test", "review_status": "Needs Review"}]}
        registry = seed_legacy_registry(self.batch, {1: payload})
        first = self.adapter.adapt_sirmvit(payload, batch=self.batch, source_registry=registry, normalized_at="2026-11-28T10:00:00Z")
        second = self.adapter.adapt_sirmvit(payload, batch=self.batch, source_registry=registry, normalized_at="2026-11-28T10:00:00Z")
        self.assertEqual(first, second)
        refs = [row["candidate_ref"] for row in first["candidates"]]
        self.assertEqual(len(refs), len(set(refs)))

    def test_batch_processes_all_24_with_independent_failure_resume_and_no_mongo(self):
        before = {path: hashlib.sha256(path.read_bytes()).hexdigest() for path in (BMSCE_PATH, SIRMVIT_PATH)}
        with tempfile.TemporaryDirectory() as tmp:
            batch = create_batch(make_snapshot(), Path(tmp) / "research_batches", batch_id="normalizer-batch")
            for directory_id in range(1, 25):
                batch.transition_college(directory_id, "identity_review", actor="test", reason="Test fixture review")
                batch.record_identity_resolution(
                    directory_id, decision="confirmed_for_research", reviewer_identity="Test reviewer",
                    reviewer_role="Test fixture", reviewed_at="2026-11-28T12:00:00Z",
                    evidence_checked=["Test fixture evidence"], notes="Test fixture only",
                )
            # An extraction artifact whose source is quarantined must not normalize.
            registry = SourceRegistry(batch)
            registry.initialize()
            source = registry.register_source(
                4, "https://example.edu/page", source_type_claim="website", discovery_method="test fixture",
            )
            registry.record_metadata_conflict(
                4, source["source_id"],
                {**source["registered_metadata"], "document_version": "conflicting"},
                reason="Test conflict.",
            )
            # A deliberately invalid legacy candidate input fails only its own college.
            invalid = Path(tmp) / "invalid.json"
            invalid.write_text(json.dumps({"institution": "Broken", "candidates": "not-an-array"}), encoding="utf-8")
            fourth = batch.manifest["colleges"][3]
            extraction_dir = batch.directory / fourth["workspace"] / "extractions"
            extraction_dir.mkdir(parents=True, exist_ok=True)
            extraction = {
                "schema_version": "batch_extraction_observation_v1", "status": "succeeded",
                "extractor_version": "html_pdf_extractor_v1.0.0", "extracted_at": "2026-11-28T10:00:00Z",
                "provenance": {"batch_id": batch.batch_id, "college_directory_id": 4, "campus_id": 204,
                    "institution_name": "College 4", "source_registry_record_id": source["source_id"],
                    "source_url": "https://example.edu/page", "cached_content_sha256": "d" * 64},
                "extraction": {"document_type": "html", "sections": [{"section_id": "section-1", "heading": "Facilities",
                    "text_blocks": ["A library is listed."]}], "tables": []},
            }
            (extraction_dir / "sample.json").write_text(json.dumps(extraction), encoding="utf-8")
            normalizer = InfrastructureCandidateNormalizer(batch, normalized_at="2026-11-28T10:00:00Z")
            first = normalizer.run_batch(legacy_candidate_paths={2: invalid})
            self.assertEqual(first["college_count"], 24)
            self.assertEqual(first["summary"]["succeeded"], 23, repr(first["colleges"][:4]))
            self.assertEqual(first["summary"]["failed"], 1)
            self.assertEqual(first["summary"]["blocked_campus_association"], 0)
            self.assertEqual(first["summary"]["candidate_count"], 0)
            self.assertEqual(batch.college(1)["state"], "source_collection")
            self.assertTrue((batch.directory / first["colleges"][0]["candidate_file"]).exists())
            fourth_document = json.loads((batch.directory / first["colleges"][3]["candidate_file"]).read_text(encoding="utf-8"))
            self.assertEqual(fourth_document["candidates"], [])
            second = normalizer.run_batch(legacy_candidate_paths={2: invalid})
            self.assertEqual(first["summary"]["candidate_count"], second["summary"]["candidate_count"])
            self.assertEqual(first["colleges"][0]["candidate_file"], second["colleges"][0]["candidate_file"])
            first_path = batch.directory / first["colleges"][0]["candidate_file"]
            first_bytes = first_path.read_bytes()
            first_document = json.loads(first_path.read_text(encoding="utf-8"))
            checkpoint_before_versions = batch.college(1)["checkpoint"]["checkpoint_id"]
            self.assertEqual(first_document["normalization_provenance"]["adapter_version"], ADAPTER_VERSION)
            self.assertEqual(first_document["normalization_provenance"]["normalizer_version"], first_document["normalizer_version"])

            with patch("services.infrastructure_candidate_format.ADAPTER_VERSION", "college_adapter_test_v2"):
                adapter_changed = normalizer.run_batch(legacy_candidate_paths={2: invalid})
            adapter_path = batch.directory / adapter_changed["colleges"][0]["candidate_file"]
            adapter_document = json.loads(adapter_path.read_text(encoding="utf-8"))
            checkpoint_after_adapter = batch.college(1)["checkpoint"]["checkpoint_id"]
            self.assertNotEqual(first["colleges"][0]["candidate_file"], adapter_changed["colleges"][0]["candidate_file"])
            self.assertNotEqual(first_document["input_sha256"], adapter_document["input_sha256"])
            self.assertEqual(adapter_document["adapter_version"], "college_adapter_test_v2")
            self.assertEqual(adapter_document["normalization_provenance"]["adapter_version"], "college_adapter_test_v2")
            self.assertNotEqual(checkpoint_before_versions, checkpoint_after_adapter)
            self.assertEqual(first_path.read_bytes(), first_bytes)

            with patch("services.infrastructure_candidate_format.NORMALIZER_VERSION", "candidate_normalizer_test_v2"):
                normalizer_changed = normalizer.run_batch(legacy_candidate_paths={2: invalid})
            new_path = batch.directory / normalizer_changed["colleges"][0]["candidate_file"]
            new_document = json.loads(new_path.read_text(encoding="utf-8"))
            checkpoint_after_normalizer = batch.college(1)["checkpoint"]["checkpoint_id"]
            self.assertNotEqual(adapter_changed["colleges"][0]["candidate_file"], normalizer_changed["colleges"][0]["candidate_file"])
            self.assertEqual(new_document["normalizer_version"], "candidate_normalizer_test_v2")
            self.assertEqual(new_document["normalization_provenance"]["normalizer_version"], "candidate_normalizer_test_v2")
            self.assertNotEqual(adapter_document["input_sha256"], new_document["input_sha256"])
            self.assertNotEqual(checkpoint_after_adapter, checkpoint_after_normalizer)
            self.assertEqual(first_path.read_bytes(), first_bytes)
            self.assertTrue(adapter_path.exists())
            self.assertEqual(hashlib.sha256(BMSCE_PATH.read_bytes()).hexdigest(), before[BMSCE_PATH])
            self.assertEqual(hashlib.sha256(SIRMVIT_PATH.read_bytes()).hexdigest(), before[SIRMVIT_PATH])
        source = (PROJECT / "services/infrastructure_candidate_format.py").read_text(encoding="utf-8")
        tree = ast.parse(source)
        imported = {alias.name.split(".")[0] for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names}
        imported.update(node.module.split(".")[0] for node in ast.walk(tree) if isinstance(node, ast.ImportFrom) and node.module)
        self.assertNotIn("pymongo", imported)
        self.assertNotIn("database", imported)

    def test_validator_rejects_parent_application_ids_and_malformed_source(self):
        payload = {"institution": "Sir M. Visvesvaraya Institute of Technology (Sir MVIT), Bengaluru", "candidates": [{"record_type": "building", "published_name_or_description": "BLOCK A", "source_url": "https://example.edu/test", "review_status": "Needs Review"}]}
        registry = seed_legacy_registry(self.batch, {1: payload})
        doc = self.adapter.adapt_sirmvit(payload, batch=self.batch, source_registry=registry, normalized_at="2026-11-28T10:00:00Z")
        candidate = json.loads(json.dumps(doc["candidates"][0]))
        candidate["parent_relationship"]["application_parent_id"] = 8
        with self.assertRaises(CandidateFormatError):
            validate_candidate(candidate)

    def test_stale_adapter_and_normalizer_version_outputs_are_not_reused_or_overwritten(self):
        with tempfile.TemporaryDirectory() as tmp:
            batch = create_batch(make_snapshot(), Path(tmp) / "research_batches", batch_id="stale-version-output")
            batch.transition_college(1, "identity_review", actor="test", reason="Test fixture review")
            batch.record_identity_resolution(
                1, decision="confirmed_for_research", reviewer_identity="Test reviewer",
                reviewer_role="Test fixture", reviewed_at=datetime.now(timezone.utc).isoformat(),
                evidence_checked=["Test fixture evidence"], notes="Test fixture only",
            )
            normalizer = InfrastructureCandidateNormalizer(batch, normalized_at="2026-11-28T10:00:00Z")
            version_cases = (
                ("ADAPTER_VERSION", "college_adapter_stale_test_v2", "adapter_version"),
                ("NORMALIZER_VERSION", "candidate_normalizer_stale_test_v2", "normalizer_version"),
            )
            for constant_name, changed_version, document_field in version_cases:
                with self.subTest(version=document_field):
                    patch_target = f"services.infrastructure_candidate_format.{constant_name}"
                    with patch(patch_target, changed_version):
                        first = normalizer.run_batch()
                        self.assertEqual(first["colleges"][0]["status"], "succeeded")
                        path = batch.directory / first["colleges"][0]["candidate_file"]
                        stale = json.loads(path.read_text(encoding="utf-8"))
                        stale[document_field] = ADAPTER_VERSION if document_field == "adapter_version" else "candidate_normalizer_old"
                        path.write_text(json.dumps(stale), encoding="utf-8")
                        before = path.read_bytes()
                        second = normalizer.run_batch()
                        self.assertEqual(second["colleges"][0]["status"], "failed")
                        self.assertEqual(path.read_bytes(), before)

    def test_candidate_batch_summaries_are_content_addressed_and_never_overwritten(self):
        with tempfile.TemporaryDirectory() as tmp:
            batch = create_batch(make_snapshot(), Path(tmp) / "research_batches", batch_id="summary-preservation")
            first_normalizer = InfrastructureCandidateNormalizer(batch, normalized_at="2026-11-28T10:00:00Z")
            first_normalizer.run_batch()
            summaries = sorted(batch.directory.glob("candidate_batch_summary_*.json"))
            self.assertEqual(len(summaries), 1)
            first_path = summaries[0]
            first_bytes = first_path.read_bytes()

            first_normalizer.run_batch()
            self.assertEqual(sorted(batch.directory.glob("candidate_batch_summary_*.json")), [first_path])
            self.assertEqual(first_path.read_bytes(), first_bytes)

            InfrastructureCandidateNormalizer(batch, normalized_at="2026-11-28T11:00:00Z").run_batch()
            summaries_after = sorted(batch.directory.glob("candidate_batch_summary_*.json"))
            self.assertEqual(len(summaries_after), 2)
            self.assertEqual(first_path.read_bytes(), first_bytes)


if __name__ == "__main__":
    unittest.main()
