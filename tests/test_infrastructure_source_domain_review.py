import hashlib
import tempfile
import unittest
from pathlib import Path

from services.college_batch_state import create_batch
from services.college_directory_snapshot import snapshot_hash
from services.infrastructure_import_workflow import (
    WorkflowFileError,
    approved_import_package,
    require_verified_official_source,
    save_candidate_review,
    save_source_domain_review,
    save_versioned_json,
)
from services.source_registry import SourceRegistry


def snapshot():
    entries = [{
        "directory_id": i,
        "campus_id": 100 + i,
        "institution_name": f"College {i}",
        "category": "Engineering",
        "campus_name": f"Campus {i}",
        "campus_identity_status": "Unverified",
        "campus_identity_classification": "unverified_directory",
        "mapping_status": "resolved",
        "issues": ["campus_identity_unverified"],
    } for i in range(1, 25)]
    body = {
        "schema_version": "college_directory_snapshot_v1",
        "generated_at": "2026-11-28T10:00:00Z",
        "expected_directory_count": 24,
        "observed_directory_count": 24,
        "entries": entries,
        "issues": [],
    }
    body["sha256"] = snapshot_hash(body)
    return body


class SourceDomainReviewTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.batch = create_batch(snapshot(), Path(self.temp.name) / "batches", batch_id="review-test")
        self.batch.transition_college(1, "identity_review", actor="admin", reason="Review identity")
        self.batch.record_identity_resolution(
            1, decision="confirmed_for_research", reviewer_identity="admin",
            reviewer_role="Administrator", reviewed_at="2026-11-28T10:00:00Z",
            evidence_checked=["Official college page"], notes="Resolved for research only.",
        )
        self.registry = SourceRegistry(self.batch)
        self.source = self.registry.register_source(
            1, "https://official.example.edu/facilities", source_type_claim="website",
            discovery_method="administrator-entered lead",
        )
        self.registry.record_retrieval(
            1, self.source["source_id"],
            {"attempted_at": "2026-11-28T10:30:00Z", "status": "succeeded", "attempts": 1},
            retrieval_status="succeeded",
            last_checked_at="2026-11-28T10:30:00Z",
            content_type="text/html",
            content_sha256="a" * 64,
            cache_path=f"cache/{'a' * 64}.html",
            final_url=self.source["source_url"],
            http_status=200,
        )

    def tearDown(self):
        self.temp.cleanup()

    def test_unreviewed_source_cannot_be_used_as_official_evidence(self):
        with self.assertRaisesRegex(WorkflowFileError, "Official-domain review is required"):
            require_verified_official_source(self.batch, 1, self.source["source_id"])

    def test_domain_review_requires_admin_and_rejects_wikidata_evidence(self):
        common = dict(
            decision="verified_official", reviewer_identity="admin",
            evidence_checked=["https://college.example.edu/about"],
            review_note="Checked the college's published domain references.",
            domain_control_attested=True,
        )
        with self.assertRaisesRegex(WorkflowFileError, "Administrator"):
            save_source_domain_review(self.batch, 1, self.source["source_id"],
                                      reviewer_role="Faculty", **common)
        with self.assertRaisesRegex(WorkflowFileError, "Wikidata"):
            save_source_domain_review(
                self.batch, 1, self.source["source_id"], reviewer_role="Administrator",
                **{**common, "evidence_checked": ["https://www.wikidata.org/wiki/Q1"]},
            )

    def test_verified_review_is_explicit_scoped_and_required_for_candidate_approval(self):
        review = save_source_domain_review(
            self.batch, 1, self.source["source_id"], decision="verified_official",
            reviewer_identity="admin", reviewer_role="Administrator",
            evidence_checked=["https://official.example.edu/about"],
            review_note="The college's published documents identify this domain.",
            domain_control_attested=True, reviewed_at="2026-11-28T11:00:00Z",
        )
        self.assertEqual(review["decision"], "verified_official")
        authorized = require_verified_official_source(self.batch, 1, self.source["source_id"])
        self.assertEqual(authorized["domain_review"]["reviewer_role"], "Administrator")
        self.batch.transition_college(2, "identity_review", actor="admin", reason="Review identity")
        self.batch.record_identity_resolution(
            2, decision="confirmed_for_research", reviewer_identity="admin",
            reviewer_role="Administrator", reviewed_at="2026-11-28T10:00:00Z",
            evidence_checked=["Official college page"], notes="Resolved for research only.",
        )
        other_college_source = self.registry.register_source(
            2, "https://other.example.edu/facilities", source_type_claim="website",
            discovery_method="administrator-entered lead",
        )
        with self.assertRaisesRegex(WorkflowFileError, "Official-domain review is required"):
            require_verified_official_source(self.batch, 2, other_college_source["source_id"])

        workspace = self.batch.directory / self.batch.college(1)["workspace"]
        candidate = {
            "candidate_ref": "candidate-1",
            "college": {"campus_id_reference": 101},
            "source_wording": "Academic Block",
            "provenance": {
                "source_id": self.source["source_id"],
                "source_url": self.source["source_url"],
                "document_sha256": "a" * 64,
                "extraction_timestamp": "2026-11-28T10:30:00Z",
                "source_locator": {"page": 1},
                "evidence_description": "Official document names the block.",
            },
        }
        save_versioned_json(workspace / "candidates_test.json", {
            "batch_id": self.batch.batch_id,
            "candidates": [candidate],
        })
        decision = save_candidate_review(
            self.batch, 1, "candidate-1", decision="approved_for_import",
            reviewer_identity="admin", reviewer_role="Administrator",
            review_note="Checked source text and location.",
            approved_record={"record_type": "building", "fields": {
                "name": "Academic Block", "category": "Academic",
            }},
            verification_method="official_documentation", reviewer_independent=True,
            reviewed_at="2026-11-28T11:30:00Z",
        )
        self.assertEqual(decision["decision"], "approved_for_import")
        package = approved_import_package(self.batch, 1)
        self.assertEqual(package["college_id"], 101)
        self.assertEqual(package["records"][0]["source_domain_review"]["decision"], "verified_official")


if __name__ == "__main__":
    unittest.main()
