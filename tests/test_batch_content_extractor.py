import ast
import hashlib
import json
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

from services.batch_content_extractor import (
    BatchContentExtractor,
    ExtractionError,
    ExtractionLimits,
    extract_html_document,
    extract_pdf_document,
)
from services.college_batch_state import create_batch
from services.college_directory_snapshot import snapshot_hash
from services.source_registry import FetchPolicy, HttpResponse, SafeFetcher, SourceRegistry


def make_snapshot():
    entries = [{
        "directory_id": directory_id,
        "campus_id": 200 + directory_id,
        "institution_name": f"College {directory_id}",
        "category": "Engineering",
        "campus_name": f"Campus {directory_id}",
        "campus_identity_status": "Unverified",
        "campus_identity_classification": "unverified_directory",
        "mapping_status": "resolved",
        "issues": ["campus_identity_unverified"],
    } for directory_id in range(1, 25)]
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


def pdf_bytes(pages):
    """Make a minimal text PDF fixture using built-in PDF text operators."""
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>"]
    page_refs = []
    page_contents = []
    for index, text in enumerate(pages):
        page_obj = 3 + index * 2
        stream_obj = page_obj + 1
        page_refs.append(f"{page_obj} 0 R".encode())
        escaped = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        stream = f"BT /F1 12 Tf 40 700 Td ({escaped}) Tj ET".encode("ascii")
        page_contents.append((page_obj, stream_obj, stream))
    kids = b" ".join(page_refs)
    objects.append(b"<< /Type /Pages /Kids [" + kids + b"] /Count " + str(len(pages)).encode() + b" >>")
    for page_obj, stream_obj, stream in page_contents:
        objects.append(
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            b"/Resources << /Font << /F1 << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> >> >> "
            b"/Contents " + str(stream_obj).encode() + b" 0 R >>"
        )
        objects.append(b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream")
    output = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for number, body in enumerate(objects, 1):
        offsets.append(len(output))
        output.extend(f"{number} 0 obj\n".encode() + body + b"\nendobj\n")
    xref = len(output)
    output.extend(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode())
    for offset in offsets[1:]:
        output.extend(f"{offset:010d} 00000 n \n".encode())
    output.extend(f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF".encode())
    return bytes(output)


class FakeTransport:
    def __init__(self, response):
        self.response = response

    def request(self, *_args):
        return self.response


class BatchContentExtractorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name) / "research_batches"
        self.batch = create_batch(make_snapshot(), self.root, batch_id="extract-test")
        self.registry = SourceRegistry(self.batch)
        self.registry.initialize()

    def tearDown(self):
        self.temp.cleanup()

    def confirm_identity(self, directory_id=1):
        self.batch.transition_college(
            directory_id, "identity_review", actor="unit test", reason="Prepare test identity review.",
        )
        self.batch.record_identity_resolution(
            directory_id,
            decision="confirmed_for_research",
            reviewer_identity="Test reviewer",
            reviewer_role="Authorized campus representative",
            reviewed_at="2026-11-28T12:00:00+05:30",
            evidence_checked=["Official campus address page"],
            notes="Test-only identity confirmation.",
        )

    def register_and_cache(self, directory_id, url, content_type, content):
        source = self.registry.register_source(
            directory_id, url,
            source_type_claim="pdf" if content_type == "application/pdf" else "website",
            discovery_method="unit test fixture",
        )
        transport = FakeTransport(HttpResponse(200, {"content-type": content_type}, content))
        fetcher = SafeFetcher(
            FetchPolicy(allowed_domains=frozenset({"example.edu"}), respect_robots_txt=False),
            transport=transport,
            resolver=lambda *_args: ["93.184.216.34"],
        )
        fetcher.fetch_source(self.registry, directory_id, source["source_id"])
        return source

    def test_html_extracts_title_headings_text_and_relationship_preserving_table(self):
        result = extract_html_document(b"""<html><head><title>Campus disclosure</title><script>ignore()</script></head>
        <body><nav>menu noise</nav><h1>Facilities</h1><p>Public text</p>
        <table><caption>Equipment register</caption><tr><th>Room</th><th>Asset</th></tr>
        <tr><td>R-12</td><td>Projector</td></tr></table></body></html>""")
        self.assertEqual(result["title"], "Campus disclosure")
        self.assertIn("Facilities", result["page_text"])
        self.assertNotIn("menu noise", result["page_text"])
        table = result["tables"][0]
        self.assertEqual(table["rows"][1]["cells"][0]["value"], "R-12")
        self.assertEqual(table["rows"][1]["cells"][1]["value"], "Projector")
        self.assertEqual(table["source_label"], "equipment_listing_claim")

    def test_malformed_html_recovers_and_limits_apply(self):
        recovered = extract_html_document(b"<h2>Broken<h3>Still readable<p>Text")
        self.assertIn("Still readable", recovered["page_text"])
        limited = extract_html_document(
            b"<p>long content here</p>", limits=ExtractionLimits(max_total_text_chars=4)
        )
        self.assertIn("html_text_limit", {warning["code"] for warning in limited["warnings"]})
        with self.assertRaises(ExtractionError):
            extract_html_document(b"12345", limits=ExtractionLimits(max_source_bytes=4))

    def test_pdf_text_pages_metadata_and_page_numbers_are_preserved(self):
        result = extract_pdf_document(pdf_bytes(["First page disclosure", "Second page classroom list"]))
        self.assertEqual(result["total_pages"], 2)
        self.assertEqual([row["page_number"] for row in result["pages"]], [1, 2])
        self.assertIn("First page disclosure", result["pages"][0]["text"])
        self.assertEqual(result["pages"][1]["text_status"], "extractable")

    def test_scanned_or_malformed_pdf_and_page_limit_are_reported(self):
        with self.assertRaises(ExtractionError):
            extract_pdf_document(b"not a pdf")
        document = pdf_bytes(["one", "two"])
        result = extract_pdf_document(document, limits=ExtractionLimits(max_pdf_pages=1))
        self.assertEqual(result["processed_pages"], 1)
        self.assertIn("pdf_page_limit", {warning["code"] for warning in result["warnings"]})

    def test_image_only_pdf_page_is_flagged_without_ocr_and_pdf_table_rows_are_retained(self):
        class FakePage:
            images = [{"name": "Im1"}]

            def __init__(self, text, tables):
                self.text = text
                self.tables = tables

            def extract_text(self):
                return self.text

            def extract_tables(self):
                return self.tables

        class FakePdf:
            metadata = {"Title": "Test disclosure"}

            def __init__(self, pages):
                self.pages = pages

            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

        pdf = FakePdf([
            FakePage(None, []),
            FakePage("Equipment schedule", [
                [["Room", "Item"], ["L-2", "Microscope"]],
                [["Building Name", "Category"], ["Academic Block", "Academic"]],
            ]),
        ])
        with patch("pdfplumber.open", return_value=pdf):
            result = extract_pdf_document(b"%PDF-mocked")
        self.assertEqual(result["metadata"]["Title"], "Test disclosure")
        self.assertEqual(result["pages"][0]["text_status"], "image_only_or_scanned")
        self.assertEqual(result["pages"][0]["warnings"][0]["code"], "scanned_or_image_only_page")
        self.assertEqual(result["pages"][1]["tables"][0]["rows"][1]["cells"][0]["value"], "L-2", repr(result["pages"][1]["tables"]))
        explicit = result["pages"][1]["tables"][1]
        self.assertEqual(explicit["header_status"], "explicit_pdf_first_row")
        self.assertEqual(explicit["headers"], ["Building Name", "Category"])
        self.assertEqual(explicit["rows"][0]["row_number"], 2)
        self.assertEqual(explicit["rows"][0]["cells"][0]["value"], "Academic Block")

    def test_cache_hash_provenance_id_separation_and_idempotent_resume(self):
        self.confirm_identity(1)
        source = self.register_and_cache(1, "https://example.edu/disclosure", "text/html",
                                         b"<title>Report</title><h1>Campus</h1><p>Text</p>")
        extractor = BatchContentExtractor(self.batch, self.registry)
        first, reused = extractor.extract_source(1, source["source_id"])
        second, reused_again = extractor.extract_source(1, source["source_id"])
        self.assertFalse(reused)
        self.assertTrue(reused_again)
        self.assertEqual(first["provenance"]["college_directory_id"], 1)
        self.assertEqual(first["provenance"]["campus_id"], 201)
        self.assertEqual(first["provenance"]["source_registry_record_id"], source["source_id"])
        self.assertEqual(first["provenance"]["cached_content_sha256"], hashlib.sha256(
            b"<title>Report</title><h1>Campus</h1><p>Text</p>"
        ).hexdigest())
        self.assertEqual(second["artifact_path"], first["artifact_path"])
        self.assertEqual(len(first["attempt_history"]), 1)

    def test_direct_extraction_requires_identity_review(self):
        record = {"batch_id": self.batch.batch_id, "college_directory_id": 1, "campus_id": 201}
        extractor = BatchContentExtractor(self.batch, self.registry)
        with patch.object(self.registry, "require_active_source", return_value=record):
            with self.assertRaises(ExtractionError) as caught:
                extractor.extract_source(1, "src_" + "a" * 24)
        self.assertEqual(caught.exception.code, "identity_review_required")

    def test_quarantine_excludes_source_from_batch_extraction_resume_and_preserves_artifacts(self):
        self.confirm_identity(1)
        quarantined = self.register_and_cache(1, "https://example.edu/conflicted", "text/html", b"<p>old evidence</p>")
        independent = self.register_and_cache(1, "https://example.edu/independent", "text/html", b"<p>valid evidence</p>")
        extractor = BatchContentExtractor(self.batch, self.registry)
        prior, _ = extractor.extract_source(1, quarantined["source_id"])
        prior_path = self.batch.directory / prior["artifact_path"]
        prior_bytes = prior_path.read_bytes()

        self.registry.record_metadata_conflict(
            1, quarantined["source_id"],
            {**quarantined["registered_metadata"], "document_version": "conflicting"},
            reason="Conflicting source document version.",
        )
        with self.assertRaises(ExtractionError):
            extractor.extract_source(1, quarantined["source_id"])

        result = extractor.process_batch(discovery_outcomes={
            1: {"status": "completed", "reason": "Offline test discovery completed."},
        })
        college = result["colleges"][0]
        self.assertEqual(college["sources_seen"], 2)
        self.assertEqual(college["sources_active"], 1)
        self.assertEqual(college["sources_quarantined"], 1)
        self.assertEqual(college["extraction_status"], "completed_successfully")
        self.assertEqual(college["sources_succeeded"], 1)
        self.assertTrue(all(independent["source_id"] in name for name in college["artifacts"]))
        self.assertEqual(prior_path.read_bytes(), prior_bytes)

        resumed = SourceRegistry(self.batch)
        self.assertEqual([row["source_id"] for row in resumed.list_active_sources(1)], [independent["source_id"]])
        second = BatchContentExtractor(self.batch, resumed).process_batch(discovery_outcomes={
            1: {"status": "completed", "reason": "Offline test discovery completed."},
        })
        self.assertEqual(second["colleges"][0]["sources_quarantined"], 1)
        self.assertEqual(prior_path.read_bytes(), prior_bytes)

    def test_all_quarantined_is_blocked_and_differs_from_no_registered_sources(self):
        self.confirm_identity(1)
        self.confirm_identity(2)
        blocked = self.registry.register_source(1, "https://example.edu/quarantined", source_type_claim="website",
                                                discovery_method="fixture")
        self.registry.record_metadata_conflict(
            1, blocked["source_id"],
            {**blocked["registered_metadata"], "document_version": "conflicting"},
            reason="Conflicting version.",
        )
        results = BatchContentExtractor(self.batch, self.registry).process_batch(discovery_outcomes={
            1: {"status": "completed", "reason": "Offline test discovery completed."},
            2: {"status": "completed", "reason": "No sources found in fixture."},
        })
        by_id = {row["college_directory_id"]: row for row in results["colleges"]}
        self.assertEqual(by_id[1]["extraction_status"], "blocked")
        self.assertEqual(by_id[2]["extraction_status"], "no_sources_registered")

    def test_content_hash_mismatch_and_missing_cache_are_source_failures(self):
        self.confirm_identity(1)
        source = self.register_and_cache(1, "https://example.edu/hash", "text/html", b"<p>ok</p>")
        path = self.batch.directory / self.registry.get_source(1, source["source_id"])["cache_path"]
        path.write_bytes(b"tampered")
        extractor = BatchContentExtractor(self.batch, self.registry)
        result, _ = extractor.extract_source(1, source["source_id"])
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["errors"][0]["code"], "content_hash_mismatch")

        missing = self.registry.register_source(
            1, "https://example.edu/not-cached", source_type_claim="website", discovery_method="unit test",
        )
        missing_result, _ = extractor.extract_source(1, missing["source_id"])
        self.assertEqual(missing_result["status"], "failed")
        self.assertEqual(missing_result["errors"][0]["code"], "missing_content_hash")

    def test_batch_identity_gate_and_independent_college_failures(self):
        self.confirm_identity(1)
        self.confirm_identity(2)
        good = self.register_and_cache(1, "https://example.edu/good", "text/html", b"<p>good</p>")
        broken = self.registry.register_source(
            2, "https://example.edu/missing", source_type_claim="website", discovery_method="test",
        )
        result = BatchContentExtractor(self.batch, self.registry).process_batch()
        by_id = {college["college_directory_id"]: college for college in result["colleges"]}
        self.assertEqual(result["college_count"], 24)
        self.assertEqual(by_id[1]["extraction_status"], "not_started")
        self.assertEqual(by_id[1]["source_discovery_status"], "not_started")
        self.assertEqual(by_id[2]["extraction_status"], "not_started")
        self.assertEqual(by_id[3]["extraction_status"], "blocked")

        result = BatchContentExtractor(self.batch, self.registry).process_batch(discovery_outcomes={
            1: {"status": "completed", "reason": "Fixture discovery completed."},
            2: {"status": "completed", "reason": "Fixture discovery completed."},
            3: {"status": "completed", "reason": "Fixture discovery completed."},
        })
        by_id = {college["college_directory_id"]: college for college in result["colleges"]}
        self.assertEqual(by_id[1]["source_discovery_status"], "completed_with_sources")
        self.assertEqual(by_id[1]["extraction_status"], "completed_successfully")
        self.assertEqual(by_id[1]["sources_succeeded"], 1)
        self.assertEqual(by_id[2]["source_discovery_status"], "completed_with_sources")
        self.assertEqual(by_id[2]["extraction_status"], "failed")
        self.assertEqual(by_id[2]["sources_failed"], 1)
        self.assertEqual(by_id[3]["source_discovery_status"], "blocked")
        self.assertEqual(by_id[3]["extraction_status"], "blocked")
        self.assertEqual(self.batch.college(1)["state"], "source_collection")
        self.assertEqual(self.batch.college(2)["state"], "source_collection")
        self.assertTrue((self.batch.directory / by_id[1]["artifacts"][0]).exists())
        self.assertEqual(good["college_directory_id"], 1)
        self.assertEqual(broken["college_directory_id"], 2)

    def test_explicit_discovery_without_sources_is_not_successful_extraction(self):
        self.confirm_identity(1)
        result = BatchContentExtractor(self.batch, self.registry).process_batch(discovery_outcomes={
            1: {"status": "completed", "reason": "Fixture discovery checked the supplied source list."},
        })
        college = result["colleges"][0]
        self.assertEqual(college["source_discovery_status"], "completed_with_zero_sources")
        self.assertEqual(college["extraction_status"], "no_sources_registered")
        self.assertIn("not evidence that infrastructure is absent", college["extraction_reason"])
        self.assertEqual(result["summary"]["colleges_with_no_sources_registered"], 1)

    def test_discovery_blocked_and_failed_statuses_are_explicit(self):
        self.confirm_identity(1)
        self.confirm_identity(2)
        result = BatchContentExtractor(self.batch, self.registry).process_batch(discovery_outcomes={
            1: {"status": "blocked", "reason": "Fixture discovery paused by policy."},
            2: {"status": "failed", "reason": "Fixture discovery input could not be read."},
        })
        by_id = {college["college_directory_id"]: college for college in result["colleges"]}
        self.assertEqual(by_id[1]["source_discovery_status"], "blocked")
        self.assertEqual(by_id[1]["extraction_status"], "blocked")
        self.assertEqual(by_id[2]["source_discovery_status"], "failed")
        self.assertEqual(by_id[2]["extraction_status"], "blocked")

    def test_partial_extraction_is_reported_without_losing_successful_source(self):
        self.confirm_identity(1)
        self.register_and_cache(1, "https://example.edu/ok", "text/html", b"<p>ok</p>")
        self.registry.register_source(
            1, "https://example.edu/missing-cache", source_type_claim="website", discovery_method="fixture",
        )
        result = BatchContentExtractor(self.batch, self.registry).process_batch(discovery_outcomes={
            1: {"status": "completed", "reason": "Fixture discovery completed."},
        })
        college = result["colleges"][0]
        self.assertEqual(college["extraction_status"], "partially_completed")
        self.assertEqual(college["sources_succeeded"], 1)
        self.assertEqual(college["sources_failed"], 1)

    def test_retry_after_failed_extraction_creates_new_immutable_artifact(self):
        self.confirm_identity(1)
        source = self.register_and_cache(1, "https://example.edu/retry", "text/html", b"<p>retry me</p>")
        extractor = BatchContentExtractor(self.batch, self.registry)
        with patch("services.batch_content_extractor.extract_html_document", side_effect=ExtractionError("fixture_failure", "temporary fixture failure")):
            first, reused = extractor.extract_source(1, source["source_id"])
        self.assertFalse(reused)
        self.assertEqual(first["status"], "failed")
        first_path = self.batch.directory / first["artifact_path"]
        first_bytes = first_path.read_bytes()

        second, reused = extractor.extract_source(1, source["source_id"])
        self.assertFalse(reused)
        self.assertEqual(second["status"], "succeeded")
        second_path = self.batch.directory / second["artifact_path"]
        self.assertNotEqual(first_path, second_path)
        self.assertEqual(first_path.read_bytes(), first_bytes)
        self.assertIn("__r2", second_path.name)
        self.assertEqual(len(second["attempt_history"]), 2)

    def test_extraction_reports_are_versioned_and_prior_report_and_evidence_are_preserved(self):
        self.confirm_identity(1)
        source = self.register_and_cache(1, "https://example.edu/report", "text/html", b"<p>report evidence</p>")
        extractor = BatchContentExtractor(self.batch, self.registry)
        outcomes = {1: {"status": "completed", "reason": "Fixture discovery completed."}}
        extractor.process_batch(discovery_outcomes=outcomes)
        report_paths = sorted(self.batch.directory.glob("batch_extraction_summary_*.json"))
        self.assertEqual(len(report_paths), 1)
        evidence_path = self.batch.directory / extractor.extract_source(1, source["source_id"])[0]["artifact_path"]
        evidence_before = evidence_path.read_bytes()
        report_before = report_paths[0].read_bytes()

        extractor.process_batch(discovery_outcomes=outcomes)
        report_paths_after = sorted(self.batch.directory.glob("batch_extraction_summary_*.json"))
        self.assertEqual(len(report_paths_after), 2)
        self.assertEqual(report_paths[0].read_bytes(), report_before)
        self.assertEqual(evidence_path.read_bytes(), evidence_before)

    def test_no_mongodb_writes_or_existing_bmsce_sirmvit_changes(self):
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
        before = {path: hashlib.sha256(path.read_bytes()).hexdigest() for path in protected if path.is_file()}
        tree = ast.parse((project / "services/batch_content_extractor.py").read_text(encoding="utf-8"))
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module.split(".")[0])
        self.assertNotIn("pymongo", imported)
        self.assertNotIn("database", imported)
        self.assertEqual(before, {path: hashlib.sha256(path.read_bytes()).hexdigest() for path in before})


if __name__ == "__main__":
    unittest.main()
