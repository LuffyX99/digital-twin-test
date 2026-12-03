import ast
import hashlib
import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from services.college_directory_snapshot import snapshot_hash
from services.college_batch_state import (
    BatchAlreadyExists,
    CollegeBatch,
    InvalidTransition,
    ManifestValidationError,
    SnapshotHashMismatch,
    _derive_batch_state,
    _validate_snapshot,
    create_batch,
    resume_batch,
    require_campus_identity_review,
)


def make_snapshot():
    entries = []
    for directory_id in range(1, 25):
        campus_id = 100 + directory_id
        entries.append({
            "directory_id": directory_id,
            "campus_id": campus_id,
            "institution_name": f"College {directory_id}",
            "category": "Engineering" if directory_id <= 14 else "University/Degree",
            "campus_name": f"Campus {directory_id}",
            "campus_identity_status": "Unverified",
            "campus_identity_classification": "unverified_directory",
            "mapping_status": "resolved",
            "issues": ["campus_identity_unverified"],
        })
    snapshot = {
        "schema_version": "college_directory_snapshot_v1",
        "generated_at": "2026-11-28T10:00:00Z",
        "expected_directory_count": 24,
        "observed_directory_count": 24,
        "entries": entries,
        "issues": [],
    }
    snapshot["sha256"] = snapshot_hash(snapshot)
    return snapshot


def human_identity(batch, directory_id=1, decision="confirmed_for_research"):
    if batch.college(directory_id)["state"] == "pending":
        batch.transition_college(directory_id, "identity_review", actor="test", reason="Begin test identity review")
    return batch.record_identity_resolution(
        directory_id,
        decision=decision,
        reviewer_identity="Reviewer Example",
        reviewer_role="Authorized campus representative",
        reviewed_at="2026-11-28T12:00:00+05:30",
        evidence_checked=["Official campus address page", "Institution contact page"],
        notes="Confirmed the campus link for research association only.",
    )


def fresh_snapshot(snapshot):
    value = json.loads(json.dumps(snapshot))
    value["generated_at"] = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    value["sha256"] = snapshot_hash(value)
    return value


class CollegeBatchStateTests(unittest.TestCase):
    def setUp(self):
        self.snapshot = make_snapshot()
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name) / "research_batches"

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_snapshot_mapping_status_and_campus_id_validation(self):
        invalid_cases = [
            ("unknown status", "unmapped", 101),
            ("empty status", "", 101),
            ("non-string status", None, 101),
            ("resolved without campus", "resolved", None),
            ("missing link with campus", "missing_campus_link", 101),
            ("ambiguous without campus", "ambiguous", None),
            ("record not found without campus", "campus_record_not_found", None),
        ]
        for label, status, campus_id in invalid_cases:
            with self.subTest(label=label):
                snapshot = json.loads(json.dumps(self.snapshot))
                snapshot["entries"][0]["mapping_status"] = status
                snapshot["entries"][0]["campus_id"] = campus_id
                snapshot["sha256"] = snapshot_hash(snapshot)
                manifest_before = list(self.root.rglob("batch_manifest.json")) if self.root.exists() else []

                with self.assertRaises(ManifestValidationError):
                    create_batch(snapshot, self.root, batch_id="invalid-snapshot")

                manifest_after = list(self.root.rglob("batch_manifest.json")) if self.root.exists() else []
                self.assertEqual(manifest_after, manifest_before)
                self.assertFalse(self.root.exists())

    def test_snapshot_accepts_each_valid_mapping_status(self):
        cases = [
            ("resolved", 101),
            ("ambiguous", 101),
            ("missing_campus_link", None),
            ("campus_record_not_found", 101),
        ]
        for status, campus_id in cases:
            with self.subTest(status=status):
                snapshot = json.loads(json.dumps(self.snapshot))
                snapshot["entries"][0]["mapping_status"] = status
                snapshot["entries"][0]["campus_id"] = campus_id
                snapshot["sha256"] = snapshot_hash(snapshot)
                self.assertEqual(_validate_snapshot(snapshot)["entries"][0]["mapping_status"], status)

    def test_duplicate_campus_entries_must_all_be_ambiguous(self):
        snapshot = json.loads(json.dumps(self.snapshot))
        snapshot["entries"][1]["campus_id"] = snapshot["entries"][0]["campus_id"]
        snapshot["entries"][0]["mapping_status"] = "ambiguous"
        snapshot["entries"][1]["mapping_status"] = "resolved"
        snapshot["sha256"] = snapshot_hash(snapshot)

        with self.assertRaises(ManifestValidationError):
            _validate_snapshot(snapshot)

        snapshot["entries"][1]["mapping_status"] = "ambiguous"
        snapshot["sha256"] = snapshot_hash(snapshot)
        self.assertEqual(len(_validate_snapshot(snapshot)["entries"]), 24)

    def test_creates_batch_for_all_24_and_separates_directory_and_campus_ids(self):
        batch = create_batch(self.snapshot, self.root, batch_id="batch-test-24")
        manifest = batch.manifest

        self.assertEqual(len(manifest["colleges"]), 24)
        self.assertEqual(manifest["expected_college_count"], 24)
        self.assertEqual(manifest["colleges"][0]["directory_id"], 1)
        self.assertEqual(manifest["colleges"][0]["campus_id"], 101)
        self.assertNotEqual(manifest["colleges"][0]["directory_id"], manifest["colleges"][0]["campus_id"])
        self.assertEqual(manifest["snapshot_hash"], self.snapshot["sha256"])
        self.assertTrue((batch.directory / manifest["colleges"][0]["workspace"]).is_dir())
        self.assertTrue(all(
            not any((batch.directory / row["workspace"]).iterdir())
            for row in manifest["colleges"]
        ))

    def test_generated_batch_ids_are_unique(self):
        first = create_batch(self.snapshot, self.root)
        second = create_batch(self.snapshot, self.root)

        self.assertNotEqual(first.batch_id, second.batch_id)
        self.assertTrue(first.manifest_path.exists())
        self.assertTrue(second.manifest_path.exists())

    def test_existing_batch_is_never_overwritten(self):
        first = create_batch(self.snapshot, self.root, batch_id="same-id")
        before = first.manifest_path.read_bytes()

        with self.assertRaises(BatchAlreadyExists):
            create_batch(self.snapshot, self.root, batch_id="same-id")

        self.assertEqual(first.manifest_path.read_bytes(), before)

    def test_valid_identity_and_research_state_transitions(self):
        batch = create_batch(self.snapshot, self.root, batch_id="transitions")
        batch.transition_college(1, "identity_review", actor="review-queue", reason="Begin campus identity review")
        with self.assertRaises(InvalidTransition):
            batch.transition_college(1, "source_collection", actor="worker", reason="Skip identity review")

        human_identity(batch)
        batch.transition_college(1, "extraction", actor="worker", reason="Collect source text")
        batch.transition_college(1, "candidate_validation", actor="worker", reason="Validate extracted observations")
        batch.transition_college(1, "review_package_ready", actor="worker", reason="Prepare review package")
        college = batch.transition_college(1, "completed", actor="operator", reason="Complete research preparation")

        self.assertEqual(college["state"], "completed")
        self.assertEqual(college["identity_resolution"]["status"], "human_review_recorded")
        self.assertNotIn("verification_status", college)
        self.assertEqual(college["identity_resolution"]["confirmed_campus_id"], 101)

    def test_identity_gate_requires_matching_directory_and_campus(self):
        batch = create_batch(self.snapshot, self.root, batch_id="identity-gate")
        human_identity(batch, directory_id=1)
        self.assertEqual(require_campus_identity_review(batch, 1, 101)["directory_id"], 1)
        with self.assertRaises(InvalidTransition):
            require_campus_identity_review(batch, 2, 101)
        with self.assertRaises(InvalidTransition):
            require_campus_identity_review(batch, 1, 999)

    def test_resume_requires_fresh_snapshot(self):
        batch = create_batch(self.snapshot, self.root, batch_id="fresh-required")
        with self.assertRaises(ManifestValidationError):
            resume_batch(batch.directory)
        with self.assertRaises(SnapshotHashMismatch):
            resume_batch(batch.directory, current_snapshot=self.snapshot)

    def test_resume_rejects_new_snapshot_with_ambiguous_mapping(self):
        batch = create_batch(self.snapshot, self.root, batch_id="ambiguous-refresh")
        changed = fresh_snapshot(self.snapshot)
        changed["entries"][0]["mapping_status"] = "ambiguous"
        changed["sha256"] = snapshot_hash(changed)
        with self.assertRaises(SnapshotHashMismatch):
            resume_batch(batch.directory, current_snapshot=changed)

    def test_resume_rejects_ambiguous_mapping_already_in_original_snapshot(self):
        ambiguous = json.loads(json.dumps(self.snapshot))
        for row in ambiguous["entries"][:2]:
            row["campus_id"] = 101
            row["mapping_status"] = "ambiguous"
            row["issues"] = ["duplicate_campus_mapping"]
        ambiguous["sha256"] = snapshot_hash(ambiguous)
        batch = create_batch(ambiguous, self.root, batch_id="original-ambiguous")
        workspace = batch.directory / batch.college(1)["workspace"]
        sentinel = workspace / "candidate_sentinel.json"
        sentinel.write_text('{"sentinel":true}', encoding="utf-8")
        manifest_before = batch.manifest_path.read_bytes()

        with self.assertRaises(SnapshotHashMismatch):
            resume_batch(batch.directory, current_snapshot=fresh_snapshot(ambiguous))

        self.assertEqual(batch.manifest_path.read_bytes(), manifest_before)
        self.assertEqual(sentinel.read_text(encoding="utf-8"), '{"sentinel":true}')

    def test_resume_rejects_missing_current_mapping_before_workspace_processing(self):
        batch = create_batch(self.snapshot, self.root, batch_id="missing-current-mapping")
        changed = fresh_snapshot(self.snapshot)
        changed["entries"][0]["campus_id"] = None
        changed["entries"][0]["mapping_status"] = "missing_campus_link"
        changed["entries"][0]["issues"] = ["missing_campus_link"]
        changed["sha256"] = snapshot_hash(changed)
        manifest_before = batch.manifest_path.read_bytes()

        with self.assertRaises(SnapshotHashMismatch):
            resume_batch(batch.directory, current_snapshot=changed)

        self.assertEqual(batch.manifest_path.read_bytes(), manifest_before)
    def test_ambiguous_campus_starts_blocked_and_needs_human_resolution(self):
        snapshot = make_snapshot()
        row = snapshot["entries"][4]
        row["mapping_status"] = "ambiguous"
        row["issues"] = ["duplicate_campus_mapping"]
        snapshot["sha256"] = snapshot_hash(snapshot)
        batch = create_batch(snapshot, self.root, batch_id="ambiguous")

        college = batch.college(5)
        self.assertEqual(college["state"], "identity_blocked")
        self.assertEqual(college["campus_id"], 105)
        self.assertIn("duplicate_campus_mapping", college["snapshot_issues"])
        human_identity(batch, directory_id=5)
        self.assertEqual(batch.college(5)["state"], "source_collection")

    def test_duplicate_campus_id_links_remain_ambiguous_and_blocked(self):
        snapshot = make_snapshot()
        for index in (0, 1):
            snapshot["entries"][index]["campus_id"] = 101
            snapshot["entries"][index]["mapping_status"] = "ambiguous"
            snapshot["entries"][index]["issues"] = ["duplicate_campus_mapping"]
        snapshot["sha256"] = snapshot_hash(snapshot)
        batch = create_batch(snapshot, self.root, batch_id="duplicate-campus-links")

        self.assertEqual(batch.college(1)["state"], "identity_blocked")
        self.assertEqual(batch.college(2)["state"], "identity_blocked")
        self.assertEqual(batch.college(1)["campus_id"], batch.college(2)["campus_id"])

    def test_existing_verified_identity_is_copied_but_not_advanced_or_promoted(self):
        snapshot = make_snapshot()
        snapshot["entries"][0]["campus_identity_status"] = "Verified"
        snapshot["entries"][0]["campus_identity_classification"] = "institution_identity_only"
        snapshot["sha256"] = snapshot_hash(snapshot)
        batch = create_batch(snapshot, self.root, batch_id="identity-only")
        college = batch.college(1)

        self.assertEqual(college["campus_identity_status"], "Verified")
        self.assertEqual(college["campus_identity_classification"], "institution_identity_only")
        self.assertEqual(college["state"], "pending")
        self.assertIsNone(college["identity_resolution"])

    def test_missing_or_structurally_ambiguous_links_cannot_be_confirmed(self):
        snapshot = make_snapshot()
        row = snapshot["entries"][0]
        row["mapping_status"] = "campus_record_not_found"
        row["campus_id"] = 101
        row["issues"] = ["campus_record_not_found"]
        snapshot["sha256"] = snapshot_hash(snapshot)
        batch = create_batch(snapshot, self.root, batch_id="missing-campus")

        with self.assertRaises(InvalidTransition):
            human_identity(batch)
        self.assertEqual(batch.college(1)["state"], "identity_blocked")

    def test_progress_is_independent_per_college_and_batch_state_is_derived(self):
        batch = create_batch(self.snapshot, self.root, batch_id="independent")
        batch.transition_college(1, "identity_review", actor="reviewer", reason="Start first college")

        self.assertEqual(batch.college(1)["state"], "identity_review")
        self.assertEqual(batch.college(2)["state"], "pending")
        self.assertEqual(batch.manifest["batch_state"], "in_progress")
        self.assertEqual(_derive_batch_state([{"state": "pending"}] * 24), "pending")
        self.assertEqual(_derive_batch_state([{"state": "completed"}] * 24), "completed")
        self.assertEqual(_derive_batch_state([{"state": "identity_blocked"}] * 24), "identity_blocked")
        self.assertEqual(_derive_batch_state([{"state": "failed"}] * 24), "failed")

    def test_failure_and_checkpoint_history_survive_resume(self):
        batch = create_batch(self.snapshot, self.root, batch_id="resume")
        batch.transition_college(
            1, "failed", actor="worker", reason="Temporary read failure",
            error="Source timeout", retryable=True,
        )
        batch.transition_college(1, "pending", actor="operator", reason="Retry after interruption")
        batch.transition_college(1, "identity_review", actor="reviewer", reason="Resume identity stage")
        digest = hashlib.sha256(b"snapshot input").hexdigest()
        batch.record_checkpoint(
            1, checkpoint_id="checkpoint-1", stage="identity_review",
            completed_units=["directory identity evidence"],
            input_hashes={"snapshot": digest}, metadata={"attempt": 2},
        )

        resumed = resume_batch(batch.directory, current_snapshot=fresh_snapshot(self.snapshot))
        college = resumed.college(1)
        self.assertEqual(college["state"], "identity_review")
        self.assertEqual(college["checkpoint"]["checkpoint_id"], "checkpoint-1")
        self.assertEqual(len(college["errors"]), 1)
        self.assertEqual(len(college["history"]), 4)
        self.assertEqual(len(college["checkpoint_history"]), 1)

    def test_current_snapshot_hash_mismatch_blocks_resume(self):
        batch = create_batch(self.snapshot, self.root, batch_id="hash-mismatch")
        changed_snapshot = json.loads(json.dumps(self.snapshot))
        changed_snapshot["entries"][0]["campus_name"] = "Changed campus"
        changed_snapshot["sha256"] = snapshot_hash(changed_snapshot)

        with self.assertRaises(SnapshotHashMismatch):
            changed_snapshot["generated_at"] = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
            changed_snapshot["sha256"] = snapshot_hash(changed_snapshot)
            resume_batch(batch.directory, current_snapshot=changed_snapshot)

    def test_malformed_manifest_and_embedded_hash_mismatch_are_rejected(self):
        batch = create_batch(self.snapshot, self.root, batch_id="malformed")
        original = batch.manifest_path.read_text(encoding="utf-8")
        batch.manifest_path.write_text("{not json", encoding="utf-8")
        with self.assertRaises(ManifestValidationError):
            resume_batch(batch.directory, current_snapshot=fresh_snapshot(self.snapshot))
        batch.manifest_path.write_text(original, encoding="utf-8")
        corrupted = json.loads(original)
        corrupted["source_snapshot"]["entries"][0]["campus_id"] = 999
        batch.manifest_path.write_text(json.dumps(corrupted), encoding="utf-8")
        with self.assertRaises(SnapshotHashMismatch):
            resume_batch(batch.directory, current_snapshot=fresh_snapshot(self.snapshot))

    def test_unknown_and_duplicate_college_ids_are_rejected(self):
        batch = create_batch(self.snapshot, self.root, batch_id="unknown-id")
        original = batch.manifest_path.read_text(encoding="utf-8")
        unknown = json.loads(original)
        unknown["colleges"][0]["directory_id"] = 99
        batch.manifest_path.write_text(json.dumps(unknown), encoding="utf-8")
        with self.assertRaises(ManifestValidationError):
            resume_batch(batch.directory, current_snapshot=fresh_snapshot(self.snapshot))
        duplicate = json.loads(original)
        duplicate["colleges"][1]["directory_id"] = duplicate["colleges"][0]["directory_id"]
        batch.manifest_path.write_text(json.dumps(duplicate), encoding="utf-8")
        with self.assertRaises(ManifestValidationError):
            resume_batch(batch.directory, current_snapshot=fresh_snapshot(self.snapshot))

    def test_invalid_transition_and_unknown_college_are_rejected(self):
        batch = create_batch(self.snapshot, self.root, batch_id="invalid-transition")
        with self.assertRaises(InvalidTransition):
            batch.transition_college(1, "extraction", actor="worker", reason="Skip required stages")
        with self.assertRaises(ManifestValidationError):
            batch.transition_college(999, "identity_review", actor="worker", reason="Unknown college")
        self.assertEqual(batch.college(1)["state"], "pending")

    def test_transition_history_hash_chain_detects_edit(self):
        batch = create_batch(self.snapshot, self.root, batch_id="history-tamper")
        manifest = batch.manifest
        manifest["colleges"][0]["history"][0]["reason"] = "edited"
        batch.manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

        with self.assertRaises(ManifestValidationError):
            resume_batch(batch.directory, current_snapshot=fresh_snapshot(self.snapshot))

    def test_state_engine_has_no_mongodb_write_or_app_startup_dependency(self):
        source_path = Path(__file__).resolve().parents[1] / "services" / "college_batch_state.py"
        tree = ast.parse(source_path.read_text(encoding="utf-8"))
        imported_roots = set()
        called_names = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported_roots.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported_roots.add(node.module.split(".")[0])
            elif isinstance(node, ast.Call):
                if isinstance(node.func, ast.Name):
                    called_names.add(node.func.id)
                elif isinstance(node.func, ast.Attribute):
                    called_names.add(node.func.attr)
        self.assertFalse({"app", "database", "pymongo"}.intersection(imported_roots))
        self.assertFalse({"insert", "insert_one", "update_one", "update_many", "delete_one",
                          "delete_many", "create_index", "drop_index", "init_db"}.intersection(called_names))
        batch = create_batch(self.snapshot, self.root, batch_id="filesystem-only")
        self.assertTrue(batch.manifest_path.exists())

    def test_existing_bmsce_and_sirmvit_research_files_are_unchanged(self):
        project = Path(__file__).resolve().parents[1]
        protected = [
            project / "data/candidates/bmsce_infrastructure_candidates.json",
            project / "docs/bmsce_candidate_review.md",
            project / "docs/bmsce_infrastructure_research.md",
            project / "data/candidates/sirmvit_infrastructure_candidates.json",
            project / "docs/sirmvit_candidate_review.md",
            project / "docs/sirmvit_infrastructure_research.md",
            project / "docs/sirmvit_human_review_package.md",
        ]
        existing = [path for path in protected if path.is_file()]
        self.assertGreaterEqual(len(existing), 6)
        before = {path: hashlib.sha256(path.read_bytes()).hexdigest() for path in existing}
        create_batch(self.snapshot, self.root, batch_id="protected-files")
        after = {path: hashlib.sha256(path.read_bytes()).hexdigest() for path in existing}
        self.assertEqual(before, after)


if __name__ == "__main__":
    unittest.main()
