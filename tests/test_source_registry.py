import ast
import hashlib
import json
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

from services.college_batch_state import create_batch
from services.college_directory_snapshot import snapshot_hash
from services.source_registry import (
    CacheIntegrityError,
    FetchError,
    FetchPolicy,
    HttpResponse,
    SafeFetcher,
    SourcePolicyError,
    SourceRecordError,
    SourceRegistry,
)


def make_snapshot():
    entries = []
    for directory_id in range(1, 25):
        entries.append({
            "directory_id": directory_id,
            "campus_id": 200 + directory_id,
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


class FakeTransport:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def request(self, url, address, timeout, max_bytes, user_agent):
        self.calls.append({"url": url, "address": address, "timeout": timeout,
                           "max_bytes": max_bytes, "user_agent": user_agent})
        if not self.responses:
            raise AssertionError(f"Unexpected HTTP request: {url}")
        response = self.responses.pop(0)
        if isinstance(response, BaseException):
            raise response
        return response


def html(body=b"<html><title>Example</title></html>", status=200, headers=None):
    return HttpResponse(status, {"content-type": "text/html", **(headers or {})}, body)


class SourceRegistryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name) / "research_batches"
        self.batch = create_batch(make_snapshot(), self.root, batch_id="sources-test")
        for directory_id in range(1, 25):
            self.batch.transition_college(directory_id, "identity_review", actor="test", reason="Test fixture review")
            self.batch.record_identity_resolution(
                directory_id, decision="confirmed_for_research", reviewer_identity="Test reviewer",
                reviewer_role="Test fixture", reviewed_at="2026-11-28T12:00:00Z",
                evidence_checked=["Test fixture evidence"], notes="Test fixture only",
            )
        self.registry = SourceRegistry(self.batch)
        self.registry.initialize()

    def tearDown(self):
        self.temp.cleanup()

    def register(self, directory_id=1, url="https://example.edu/info", **kwargs):
        return self.registry.register_source(
            directory_id,
            url,
            source_type_claim=kwargs.pop("source_type_claim", "website"),
            discovery_method=kwargs.pop("discovery_method", "official site link"),
            **kwargs,
        )

    def fetcher(self, responses, *, max_size=1024, max_retries=0, interval=0,
                robots=False, sleeper=None, clock=None, resolver=None, allowlist=None):
        return SafeFetcher(
            FetchPolicy(
                allowed_domains=frozenset(allowlist or {"example.edu", "files.example.edu"}),
                max_response_bytes=max_size,
                max_retries=max_retries,
                min_interval_per_domain=interval,
                backoff_base_seconds=0.25,
                backoff_max_seconds=2,
                respect_robots_txt=robots,
            ),
            resolver=resolver or (lambda _host, _port: ["93.184.216.34"]),
            transport=FakeTransport(responses),
            sleeper=sleeper or (lambda _seconds: None),
            clock=clock or (lambda: 0.0),
        )

    def test_unreviewed_registration_and_direct_fetch_are_rejected(self):
        unresolved = create_batch(make_snapshot(), self.root, batch_id="unreviewed-source")
        registry = SourceRegistry(unresolved)
        registry.initialize()
        with self.assertRaises(SourceRecordError):
            registry.register_source(1, "https://example.edu/new", source_type_claim="website", discovery_method="test")
        record = {"source_id": "src_" + "a" * 24, "batch_id": unresolved.batch_id,
                  "college_directory_id": 1, "campus_id": 201, "source_url": "https://example.edu/old"}
        fetcher = self.fetcher([html()])
        with patch.object(registry, "get_source", return_value=record):
            with self.assertRaises(SourceRecordError):
                fetcher.fetch_source(registry, 1, record["source_id"])
        self.assertEqual(fetcher.transport.calls, [])

    def test_registers_sources_for_all_24_colleges_with_distinct_ids(self):
        for directory_id in range(1, 25):
            self.register(directory_id, f"https://example.edu/college/{directory_id}")

        files = list(self.root.joinpath("sources-test", "colleges").rglob("source_registry.json"))
        self.assertEqual(len(files), 24)
        for directory_id in range(1, 25):
            record = self.registry.list_sources(directory_id)[0]
            self.assertEqual(record["college_directory_id"], directory_id)
            self.assertEqual(record["campus_id"], 200 + directory_id)
            self.assertNotEqual(record["college_directory_id"], record["campus_id"])
            self.assertEqual(record["retrieval_status"], "not_retrieved")
            self.assertEqual(record["domain_review_status"], "unreviewed")
        source_id_from_first_college = self.registry.list_sources(1)[0]["source_id"]
        with self.assertRaises(SourceRecordError):
            self.registry.get_source(2, source_id_from_first_college)
        source_id_from_first_college = self.registry.list_sources(1)[0]["source_id"]
        with self.assertRaises(SourceRecordError):
            self.registry.get_source(2, source_id_from_first_college)

    def test_duplicate_source_registration_is_idempotent_and_retains_discovery_history(self):
        first = self.register(url="https://example.edu/info#section", discovered_at="2026-11-28T12:00:00Z")
        duplicate = self.register(
            url="https://example.edu/info", discovery_method="annual report link",
            discovered_at="2026-11-28T13:00:00Z",
        )

        rows = self.registry.list_sources(1)
        self.assertEqual(first["source_id"], duplicate["source_id"])
        self.assertEqual(len(rows), 1)
        self.assertEqual(len(rows[0]["discovery_history"]), 2)
        self.assertEqual(rows[0]["source_type_claim"], "website")

    def test_registry_records_provenance_claims_without_auto_approving_domain(self):
        source = self.register(
            source_type_claim="government_disclosure",
            domain_relationship_claim="authoritative_external_claim",
            classification_evidence="Claim supplied by a discovery reviewer.",
            publication_date="2025-07-01",
            last_modified_date="2025-08-02",
            document_version="2025 revision",
        )

        self.assertEqual(source["source_domain"], "example.edu")
        self.assertEqual(source["domain_relationship_claim"], "authoritative_external_claim")
        self.assertEqual(source["domain_review_status"], "unreviewed")
        self.assertEqual(source["publication_date"], "2025-07-01")
        self.assertEqual(source["document_version"], "2025 revision")

    def test_metadata_conflict_quarantines_persists_and_preserves_original_evidence(self):
        original = self.register(url="https://example.edu/disclosure", document_version="2024")
        independent = self.register(url="https://example.edu/independent")
        other_college = self.register(2, "https://example.edu/college-two")

        changed = self.register(
            url="https://example.edu/disclosure", document_version="2025",
            discovery_method="conflicting metadata observation",
        )
        self.assertEqual(changed["source_status"], "quarantined")
        conflicts = self.registry.list_conflicts(1)
        self.assertEqual(len(conflicts), 1)
        conflict = conflicts[0]
        self.assertEqual(conflict["batch_id"], self.batch.batch_id)
        self.assertEqual(conflict["college_directory_id"], 1)
        self.assertEqual(conflict["source_id"], original["source_id"])
        self.assertEqual(conflict["canonical_url"], original["canonical_url"])
        self.assertEqual(conflict["original_metadata_sha256"], original["metadata_sha256"])
        self.assertEqual(conflict["proposed_metadata"]["document_version"], "2025")
        self.assertEqual(conflict["status"], "quarantined")
        self.assertEqual([event["state"] for event in conflict["state_history"]], ["detected", "quarantined"])
        self.assertEqual(changed["registered_metadata"]["document_version"], "2024")
        self.assertEqual(len(changed["discovery_history"]), 2)

        duplicate = self.registry.record_metadata_conflict(
            1, original["source_id"], conflict["proposed_metadata"], reason=conflict["conflict_reason"],
        )
        self.assertEqual(duplicate["conflict_id"], conflict["conflict_id"])
        self.assertEqual(len(self.registry.list_conflicts(1)), 1)
        with self.assertRaises(TypeError):
            self.registry.record_metadata_conflict(
                1, original["source_id"], conflict["proposed_metadata"],
                reason=conflict["conflict_reason"], authorized=True,
            )

        resumed = SourceRegistry(self.batch)
        self.assertEqual([row["source_id"] for row in resumed.list_active_sources(1)], [independent["source_id"]])
        self.assertEqual([row["source_id"] for row in resumed.list_active_sources(2)], [other_college["source_id"]])

    def test_quarantined_source_is_rejected_before_fetch_and_unrelated_source_can_fetch(self):
        quarantined = self.register(url="https://example.edu/conflict")
        independent = self.register(url="https://example.edu/valid")
        self.registry.record_metadata_conflict(
            1, quarantined["source_id"],
            {**quarantined["registered_metadata"], "document_version": "conflicting-version"},
            reason="Conflicting publication version.",
        )
        transport = FakeTransport([html()])
        fetcher = SafeFetcher(
            FetchPolicy(allowed_domains=frozenset({"example.edu"}), respect_robots_txt=False),
            transport=transport, resolver=lambda *_args: ["93.184.216.34"],
        )
        with self.assertRaises(SourceRecordError):
            fetcher.fetch_url(self.registry, 1, quarantined["source_id"])
        fetched = fetcher.fetch_url(self.registry, 1, independent["source_id"])
        self.assertEqual(fetched.source_id, independent["source_id"])
        self.assertEqual(len(transport.calls), 1)

    def test_public_url_only_fetch_entry_is_disabled_and_active_source_uses_registry_path(self):
        source = self.register(url="https://example.edu/public-gate")
        transport = FakeTransport([html()])
        fetcher = SafeFetcher(
            FetchPolicy(allowed_domains=frozenset({"example.edu"}), respect_robots_txt=False),
            transport=transport, resolver=lambda *_args: ["93.184.216.34"],
        )
        with self.assertRaises(TypeError):
            fetcher.fetch_url("https://example.edu/public-gate")
        self.assertEqual(transport.calls, [])
        fetched = fetcher.fetch_url(self.registry, 1, source["source_id"])
        self.assertEqual(fetched.source_id, source["source_id"])
        self.assertEqual(len(transport.calls), 1)

    def test_public_fetch_fails_closed_for_unknown_source_and_registry_object(self):
        fetcher = self.fetcher([html()])
        with self.assertRaises(SourceRecordError):
            fetcher.fetch_url(self.registry, 1, "src_" + "0" * 24)
        with self.assertRaises(SourceRecordError):
            fetcher.fetch_url(object(), 1, "src_" + "0" * 24)
        self.assertEqual(fetcher.transport.calls, [])

    def test_missing_or_corrupt_quarantine_state_fails_closed(self):
        source = self.register()
        path = self.registry._path(1)
        value = json.loads(path.read_text(encoding="utf-8"))
        del value["conflicts"]
        path.write_text(json.dumps(value), encoding="utf-8")
        with self.assertRaises(SourceRecordError):
            self.registry.list_active_sources(1)
        fetcher = self.fetcher([html()])
        with self.assertRaises(SourceRecordError):
            fetcher.fetch_url(self.registry, 1, source["source_id"])
        self.assertEqual(fetcher.transport.calls, [])

    def test_missing_conflict_event_is_detected_by_retained_local_head(self):
        source = self.register()
        self.registry.record_metadata_conflict(
            1, source["source_id"],
            {**source["registered_metadata"], "document_version": "conflicting"},
            reason="Test conflict.",
        )
        path = self.registry._path(1)
        value = json.loads(path.read_text(encoding="utf-8"))
        value["conflicts"] = []
        path.write_text(json.dumps(value), encoding="utf-8")
        with self.assertRaises(SourceRecordError):
            self.registry.list_active_sources(1)

    def test_legacy_registry_sources_are_inactive_after_quarantine_state_upgrade(self):
        source = self.register(url="https://example.edu/legacy")
        path = self.registry._path(1)
        value = json.loads(path.read_text(encoding="utf-8"))
        value.pop("quarantine_schema_version")
        value.pop("conflicts")
        value.pop("conflict_head_sha256")
        for row in value["sources"]:
            for key in ("source_status", "registered_metadata", "metadata_version", "metadata_sha256"):
                row.pop(key)
        path.write_text(json.dumps(value), encoding="utf-8")
        self.assertEqual(self.registry.list_active_sources(1), [])
        added = self.register(url="https://example.edu/new-valid")
        self.assertEqual(added["source_status"], "active")
        self.assertEqual(self.registry.get_source(1, source["source_id"])["source_status"], "quarantined")
        self.assertEqual([row["source_id"] for row in self.registry.list_active_sources(1)], [added["source_id"]])

    def test_unallowlisted_domain_and_http_are_rejected_before_transport(self):
        fetcher = self.fetcher([], allowlist={"example.edu"})
        with self.assertRaises(SourcePolicyError):
            fetcher._fetch_url_after_authorization("https://example.edu.attacker.test/path")
        with self.assertRaises(SourcePolicyError):
            fetcher._fetch_url_after_authorization("http://example.edu/path")

    def test_redirect_destination_is_validated_before_second_request(self):
        transport = FakeTransport([HttpResponse(
            302, {"location": "https://not-allowed.test/private"}, b"",
        )])
        fetcher = SafeFetcher(
            FetchPolicy(allowed_domains=frozenset({"example.edu"}), respect_robots_txt=False, max_retries=0),
            transport=transport,
            resolver=lambda *_args: ["93.184.216.34"],
        )

        with self.assertRaises(SourcePolicyError):
            fetcher._fetch_url_after_authorization("https://example.edu/start")
        self.assertEqual(len(transport.calls), 1)

    def test_private_reserved_and_local_destinations_are_rejected(self):
        fetcher = self.fetcher([], resolver=lambda *_args: ["127.0.0.1"])
        with self.assertRaises(SourcePolicyError):
            fetcher._fetch_url_after_authorization("https://example.edu/metadata")
        self.assertEqual(fetcher.transport.calls, [])
        with self.assertRaises(SourcePolicyError):
            fetcher._fetch_url_after_authorization("https://localhost/admin")

    def test_timeout_and_response_size_limits_are_enforced(self):
        timeout_fetcher = self.fetcher([TimeoutError("simulated timeout")])
        with self.assertRaises(FetchError) as caught:
            timeout_fetcher._fetch_url_after_authorization("https://example.edu/page")
        self.assertEqual(caught.exception.code, "timeout")

        size_fetcher = self.fetcher([html(b"x" * 9)], max_size=8)
        with self.assertRaises(FetchError) as caught:
            size_fetcher._fetch_url_after_authorization("https://example.edu/page")
        self.assertEqual(caught.exception.code, "response_too_large")

    def test_only_html_and_pdf_content_types_and_pdf_signature_are_accepted(self):
        wrong_type = self.fetcher([HttpResponse(200, {"content-type": "application/zip"}, b"zip")])
        with self.assertRaises(FetchError) as caught:
            wrong_type._fetch_url_after_authorization("https://example.edu/page")
        self.assertEqual(caught.exception.code, "unsupported_content_type")

        bad_pdf = self.fetcher([HttpResponse(200, {"content-type": "application/pdf"}, b"not a pdf")])
        with self.assertRaises(FetchError) as caught:
            bad_pdf._fetch_url_after_authorization("https://example.edu/file.pdf")
        self.assertEqual(caught.exception.code, "invalid_pdf_signature")

    def test_rate_limiting_and_bounded_retry_after(self):
        now = [0.0]
        sleeps = []

        def sleep(seconds):
            sleeps.append(seconds)
            now[0] += seconds

        fetcher = self.fetcher(
            [HttpResponse(503, {"retry-after": "9"}, b""), html(), html()],
            max_retries=1, interval=1, sleeper=sleep, clock=lambda: now[0],
        )
        fetcher._fetch_url_after_authorization("https://example.edu/first")
        # A second call on the same host must wait at least one configured interval.
        fetcher._fetch_url_after_authorization("https://example.edu/second")

        self.assertIn(2, sleeps)  # Retry-After is capped to backoff_max_seconds.
        self.assertIn(1, sleeps)  # Per-domain pacing applies between HTTP requests.

    def test_robots_txt_is_respected_and_fails_closed_when_disallowed(self):
        transport = FakeTransport([
            HttpResponse(200, {"content-type": "text/plain"}, b"User-agent: *\nDisallow: /private\n"),
        ])
        fetcher = SafeFetcher(
            FetchPolicy(allowed_domains=frozenset({"example.edu"}), respect_robots_txt=True),
            transport=transport,
            resolver=lambda *_args: ["93.184.216.34"],
        )

        with self.assertRaises(FetchError) as caught:
            fetcher._fetch_url_after_authorization("https://example.edu/private/page")
        self.assertEqual(caught.exception.code, "robots_denied")
        self.assertEqual(len(transport.calls), 1)
        self.assertTrue(transport.calls[0]["url"].endswith("/robots.txt"))

    def test_robots_crawl_delay_is_added_to_domain_rate_limit(self):
        now = [0.0]
        sleeps = []

        def sleep(seconds):
            sleeps.append(seconds)
            now[0] += seconds

        transport = FakeTransport([
            HttpResponse(200, {"content-type": "text/plain"}, b"User-agent: *\nCrawl-delay: 2\n"),
            html(),
        ])
        fetcher = SafeFetcher(
            FetchPolicy(allowed_domains=frozenset({"example.edu"}), respect_robots_txt=True),
            transport=transport,
            resolver=lambda *_args: ["93.184.216.34"],
            clock=lambda: now[0],
            sleeper=sleep,
        )

        fetcher._fetch_url_after_authorization("https://example.edu/public")

        self.assertEqual(sleeps, [2.0])

    def test_html_and_pdf_are_cached_by_hash_and_success_is_not_refetched(self):
        html_bytes = b"<html>campus</html>"
        pdf_bytes = b"%PDF-1.7\ncontent"
        transport = FakeTransport([
            html(html_bytes),
            HttpResponse(200, {"content-type": "application/pdf"}, pdf_bytes),
        ])
        fetcher = SafeFetcher(
            FetchPolicy(allowed_domains=frozenset({"example.edu"}), respect_robots_txt=False),
            transport=transport,
            resolver=lambda *_args: ["93.184.216.34"],
        )
        html_source = self.register(url="https://example.edu/page")
        pdf_source = self.register(url="https://example.edu/disclosure.pdf", source_type_claim="pdf")

        html_result = fetcher.fetch_source(self.registry, 1, html_source["source_id"])
        cached_result = fetcher.fetch_source(self.registry, 1, html_source["source_id"])
        pdf_result = fetcher.fetch_source(self.registry, 1, pdf_source["source_id"])

        self.assertEqual(hashlib.sha256(html_bytes).hexdigest(), html_result.content_sha256)
        self.assertTrue(cached_result.cached)
        self.assertEqual(len(transport.calls), 2)
        self.assertTrue((self.batch.directory / html_result.cache_path).read_bytes() == html_bytes)
        self.assertTrue(html_result.cache_path.endswith(".html"))
        self.assertTrue(pdf_result.cache_path.endswith(".pdf"))
        self.assertEqual(self.registry.get_source(1, pdf_source["source_id"])["content_type"], "application/pdf")

    def test_hash_changed_force_fetch_preserves_old_cached_bytes_and_attempt_history(self):
        transport = FakeTransport([html(b"version one"), html(b"version two")])
        fetcher = SafeFetcher(
            FetchPolicy(allowed_domains=frozenset({"example.edu"}), respect_robots_txt=False),
            transport=transport,
            resolver=lambda *_args: ["93.184.216.34"],
        )
        source = self.register()
        first = fetcher.fetch_source(self.registry, 1, source["source_id"])
        old_path = self.batch.directory / first.cache_path
        second = fetcher.fetch_source(self.registry, 1, source["source_id"], force=True)
        record = self.registry.get_source(1, source["source_id"])

        self.assertNotEqual(first.content_sha256, second.content_sha256)
        self.assertEqual(old_path.read_bytes(), b"version one")
        self.assertEqual((self.batch.directory / second.cache_path).read_bytes(), b"version two")
        self.assertEqual(len(record["retrieval_attempts"]), 2)

    def test_failed_retrieval_can_be_retried_without_duplicate_source_record(self):
        transport = FakeTransport([TimeoutError("first failure"), html(b"recovered")])
        fetcher = SafeFetcher(
            FetchPolicy(allowed_domains=frozenset({"example.edu"}), respect_robots_txt=False, max_retries=0),
            transport=transport,
            resolver=lambda *_args: ["93.184.216.34"],
        )
        source = self.register()
        with self.assertRaises(FetchError):
            fetcher.fetch_source(self.registry, 1, source["source_id"])
        failed = self.registry.get_source(1, source["source_id"])
        self.assertEqual(failed["retrieval_status"], "failed")
        result = fetcher.fetch_source(self.registry, 1, source["source_id"])
        recovered = self.registry.list_sources(1)

        self.assertEqual(len(recovered), 1)
        self.assertEqual(len(recovered[0]["retrieval_attempts"]), 2)
        self.assertEqual(recovered[0]["retrieval_status"], "succeeded")
        self.assertEqual((self.batch.directory / result.cache_path).read_bytes(), b"recovered")

    def test_malformed_source_records_and_approved_claims_are_rejected(self):
        source = self.register()
        path = self.registry._path(1)
        data = json.loads(path.read_text(encoding="utf-8"))
        data["sources"][0]["domain_review_status"] = "approved"
        path.write_text(json.dumps(data), encoding="utf-8")
        with self.assertRaises(SourceRecordError):
            self.registry.list_sources(1)

        # A malformed cross-college source record is rejected at read time too.
        data["sources"][0]["domain_review_status"] = "unreviewed"
        data["sources"][0]["campus_id"] = 999
        path.write_text(json.dumps(data), encoding="utf-8")
        with self.assertRaises(SourceRecordError):
            self.registry.list_sources(1)

    def test_cache_tampering_is_detected(self):
        fetcher = self.fetcher([html(b"immutable")])
        source = self.register()
        result = fetcher.fetch_source(self.registry, 1, source["source_id"])
        path = self.batch.directory / result.cache_path
        path.write_bytes(b"changed")

        with self.assertRaises(CacheIntegrityError):
            fetcher.fetch_source(self.registry, 1, source["source_id"])

    def test_no_mongodb_access_or_changes_to_existing_bmsce_sirmvit_files(self):
        project = Path(__file__).resolve().parents[1]
        source_path = project / "services" / "source_registry.py"
        tree = ast.parse(source_path.read_text(encoding="utf-8"))
        imports = set()
        calls = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imports.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imports.add(node.module.split(".")[0])
            elif isinstance(node, ast.Call):
                if isinstance(node.func, ast.Name):
                    calls.add(node.func.id)
                elif isinstance(node.func, ast.Attribute):
                    calls.add(node.func.attr)
        self.assertFalse({"app", "database", "pymongo"}.intersection(imports))
        self.assertFalse({"insert_one", "update_one", "update_many", "delete_one", "delete_many",
                          "create_index", "drop_index", "init_db"}.intersection(calls))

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
        before = {path: hashlib.sha256(path.read_bytes()).hexdigest() for path in existing}
        batch_manifest_before = self.batch.manifest_path.read_bytes()
        source = self.register()
        fetcher = self.fetcher([html(b"test only")])
        fetcher.fetch_source(self.registry, 1, source["source_id"])
        after = {path: hashlib.sha256(path.read_bytes()).hexdigest() for path in existing}
        self.assertEqual(before, after)
        self.assertEqual(self.batch.manifest_path.read_bytes(), batch_manifest_before)


if __name__ == "__main__":
    unittest.main()
