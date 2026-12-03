# Step 24 — Independent Audit of Quarantine Bypass Remediation

**Audit result: FAIL. Keep Step 24 OPEN and NO-GO.** The importer CLI apply gate is correctly placed by source inspection, and the public registry-bound fetch API and legacy adapters have materially improved. However, fetch authorization remains a convention around callable internal network methods, extraction-artifact provenance is not bound back to the current source record, and local registry quarantine can be removed by rewriting the same local files that contain its hash chain. Candidate authorization also has workspace identity and publication race gaps.

This was a read-only audit except for this deliverable and test-created temporary directories/files. No implementation file, prior report, research artifact, snapshot, candidate artifact, or approval record was edited.

## Scope and files/functions inspected

- `services/source_registry.py`: `_PinnedHttpTransport._request`, `SafeFetcher.__init__`, `_request_redirects`, `_fetch_url_after_authorization`, `fetch_url`, `fetch_source`, `_fetch_source_locked`, `_validate_content`, `SourceRegistry.__init__`, `_load`, `_validate_conflicts`, `_conflict_id`, `require_active_source`, `require_active_source_for_url`, `record_metadata_conflict`, `record_retrieval`, and source-operation locking.
- `services/batch_content_extractor.py`: `BatchContentExtractor.extract_source`, `_extract_source_locked`, batch source selection, and raw HTML/PDF parsing entry points.
- `services/infrastructure_candidate_format.py`: `LegacyCandidateAdapter.adapt_bmsce`, `adapt_sirmvit`, `extraction_artifact_to_candidates`, `_active_extraction_artifact_to_candidates`, `InfrastructureCandidateNormalizer.run_batch`, and `_normalize_college`.
- `services/infrastructure_importer.py`: `InfrastructureImporter.__init__`, `run`, database read helpers, and database insert branches.
- `scripts/import_infrastructure.py`: `import_indexes_ready` and `main` including argument parsing and lazy `database` import.
- Tests: `tests/test_source_registry.py`, `tests/test_infrastructure_candidate_format.py`, `tests/test_step24_quarantine.py`, and `tests/test_batch_content_extractor.py`.
- Documentation: `docs/step24_quarantine_bypass_remediation_report.md` and `docs/step24_quarantine_only.md`.

Repository searches found no other production call sites of `SafeFetcher.fetch_url`, `fetch_source`, the two legacy adapters, or `InfrastructureImporter.run`. The normalizer is the production caller of the legacy adapters. The importer CLI is the only repository CLI apply route found.

## Finding 1 — Critical: callable internal fetch paths still bypass authorization

**Original finding 1: NOT GENUINELY CLOSED.**

**Evidence:** The public `SafeFetcher.fetch_url(registry, directory_id, source_id)` delegates to `fetch_source`, which checks `isinstance(SourceRegistry)`, takes a source lock, calls `require_active_source`, and only then reaches the request path. URL-only public invocation is rejected. However, `SafeFetcher._fetch_url_after_authorization(url)` directly calls `_request_redirects(url)` and performs transport requests without registry, directory ID, source ID, or an authorization capability. `SafeFetcher._request_redirects` itself is callable and calls `self.transport.request` or `self.transport._request`. The default transport object is exposed as the public `SafeFetcher.transport` attribute, and its `_request(url, address, ...)` method performs the connection. These names are private by Python convention only; no runtime gate prevents calling them. Existing tests themselves directly invoke `_fetch_url_after_authorization` for URL policy tests (`tests/test_source_registry.py`, around lines 304–407), confirming the method is an ordinary callable route. Also, `isinstance(registry, SourceRegistry)` accepts subclasses that can override `require_active_source`; no test verifies a subclass cannot report an actually quarantined record as active.

**Impact:** Any repository caller or extension that invokes the internal helper or exposed transport can make a network request without source authorization. Allowlist, SSRF and robots controls do not establish that the source is active. This means the assertion “authorization occurs before every network/transport operation” is false for the callable internal APIs.

**Correction required:** Make the network transport unreachable except through an authorization-bearing operation. Pass an unforgeable per-fetch authorization context/capability into all lower-level network helpers and validate it before transport; do not expose the transport object on the public fetcher. Keep robots retrieval explicitly scoped as a policy request issued only by an authorized fetch. Add fake-transport tests that directly invoke every callable lower-level route and prove zero calls without valid context. Merely prefixing methods/classes with `_` is insufficient for this stated guarantee.

### Public fetch policy review

Within the supported public route, source ID lookup, registry schema validation, active status, campus identity review, batch ID, and per-source lock precede both cache reuse and network access. Source URL is taken from the validated record and is canonicalized/allowlisted by `_validated_url` before transport. Redirect targets are revalidated. This part passes for ordinary `SourceRegistry` instances and current local files. It does not repair the internal-entry bypass above or full-workspace rollback.

## Finding 2 — High: extraction artifact source provenance is not cross-bound to registry data

**New finding.**

**Evidence:** `extraction_artifact_to_candidates` locks and calls `require_active_source(directory_id, source_id)`, but discards the returned source record. `_active_extraction_artifact_to_candidates` validates batch/directory/campus fields and that `cached_content_sha256` has SHA-256 syntax. It does not compare the artifact’s `source_url` to the active record’s `source_url`/`canonical_url`, nor compare the claimed cached-content digest/path to the source record’s registered retrieval digest/cache record. Candidate records are then built from artifact-supplied URL and digest.

**Impact:** An artifact can name an active source ID while substituting another URL or an unrelated but well-formed content digest. The resulting candidate appears to have active-source provenance although those provenance fields are not established by the registry. This is a source attribution/evidence substitution path. The candidate input hash only hashes the artifact as supplied; it does not authenticate it.

**Correction required:** Retain the `require_active_source` record and require its directory, campus, canonical URL, retrieval status, content digest, and cache path to match the artifact. Verify cached bytes against the registry digest before conversion, or restrict candidate conversion to a registry-bound immutable extraction record. Add tests mutating URL, digest, cache path, campus ID and source ID independently.

## Finding 3 — High: candidate registry identity is checked by batch ID string only

**New finding.**

**Evidence:** Both legacy adapters check `source_registry.batch_id == batch_id`; extraction conversion checks the same batch ID string. `SourceRegistry` stores its actual `batch` and `batch_directory`, but candidate APIs do not verify that the registry and the `CollegeBatch`/candidate workspace are the same object or the same canonical workspace/manifest snapshot. A separately constructed workspace can reuse the same caller-selected batch ID. Legacy source URL resolution then reads the other registry’s directory 1 or 3 record and emits that source ID into the first batch’s candidate output.

**Impact:** Same-name batch workspaces can be substituted across candidate conversion boundaries. Batch ID equality alone is not workspace authenticity, and the API accepts a registry from a distinct source of state.

**Correction required:** Bind registry identity to the exact `CollegeBatch` workspace and immutable manifest snapshot (at minimum canonical resolved batch directory plus manifest snapshot hash and directory/campus tuple). Check that binding in both legacy and extraction conversion APIs. Add a regression fixture with two separate temp workspaces sharing the same batch ID but having different registry contents; the wrong registry must be rejected.

## Finding 4 — High: legacy active-source check has a revocation race

**New finding.**

**Evidence:** `require_active_source_for_url` loads the registry and returns an active source without acquiring that source’s `source_operation_lock`. Legacy adapters call it for each row and continue constructing a candidate document; `InfrastructureCandidateNormalizer._normalize_college` later publishes the candidate file. Unlike `extraction_artifact_to_candidates`, this legacy path does not hold the source lock through candidate publication or perform a final active-state revalidation immediately before publication.

**Impact:** A concurrent metadata conflict can quarantine a source after its URL was checked but before a candidate file is published. A newly published candidate can therefore use a source that is quarantined by publication time.

**Correction required:** Resolve and lock all source IDs in deterministic sorted order, revalidate their active records while locks are held, and retain locks until the candidate artifact is atomically published; alternatively stage and revalidate immediately before publish under an equivalent serialization protocol. Add a deterministic concurrency test that pauses between authorization and publication while another operation records a conflict.

## Finding 5 — High: local conflict state can be rewritten to reactivate a source

**Original finding 4: baseline linkage is improved; anti-tamper/quarantine persistence is not established.**

**Evidence:** `_validate_conflicts` now compares conflict original metadata/version/digest to the linked source baseline and validates the local event chain/head. These checks detect ordinary corruption and inconsistent edits. The chain and head are stored in the same local JSON registry as source status and conflicts, and SHA-256 is unkeyed. A writer able to edit that file can change the source status to `active`, remove the conflict record(s), and set the conflict list/head to a self-consistent empty state. Similarly, a full older workspace restore returns a consistent active state. There is no external anchor or independently protected state to reject either history.

**Impact:** If local workspace modification or restoration is in the threat model, quarantine can be cleared without authorization. Current behavior only detects internal inconsistencies, not maliciously recomputed local state or complete rollback.

**Correction required:** If local file writers/restoration are in scope, source activation must depend on an external, independently protected monotonic checkpoint or authenticated registry state, with restore detection and fail-closed recovery. Otherwise explicitly limit the threat model and keep any workspace with suspected local edit/restore blocked. A local hash chain must not be described as tamper-proof history.

**Rollback conclusion:** No code evidence establishes protection against editing the local JSON with recomputed hashes or restoring a complete older workspace. This is a known architectural limitation, not a test failure.

## Original finding 3 — importer CLI apply ordering

**Result: CLOSED for the repository CLI and service method by code inspection; independent runtime test intentionally not run.**

`main` parses arguments, rejects the contradictory `--dry-run --apply` combination, and for `--apply` returns a blocked report before loading input files, importing `database`, calling `import_indexes_ready`, constructing `InfrastructureImporter`, or calling database APIs. The apply route writes only the optional report file. Dry-run reaches lazy `import database`, checks indexes, and calls `run(dry_run=True)`; that is a database read path. `InfrastructureImporter.run` has the unconditional `if not dry_run` block as its first executable statement, before its own database access. The remaining database `insert` branch is conditional on `dry_run` being false and is unreachable through the guarded method in the current code.

`InfrastructureImporter` accepts a caller-supplied database object, so it cannot prevent a caller from initializing a client before calling the method. No alternate repository apply flag or call path was found. `import_indexes_ready` remains directly callable and reads index metadata, but it is a read-only helper and is not called on CLI apply.

The `tests/test_step24_quarantine.py` tests include a programmatic call to `InfrastructureImporter.run` with a database tripwire and a CLI `main --apply` tripwire test. That suite was **not run** because the audit instruction prohibited invoking the importer. The guard is therefore source-inspected, not independently runtime-verified here. No database module/client/API was imported or used by this audit.

## Conflict baseline and malformed record assessment

- Mismatched original metadata/version/digest against the linked source is rejected by `_validate_conflicts`.
- Missing/malformed conflict schema, invalid event hash, wrong predecessor/sequence, duplicate conflict ID, and a conflict linked to a non-quarantined source are rejected when the current registry is loaded.
- Duplicate JSON object keys are rejected by the registry parser.
- Recomputed, internally consistent edits and whole-workspace rollback are not rejected because there is no independent keyed or external anchor.
- Existing tests cover ordinary missing/corrupt conflict state and baseline-independent conflict lifecycle behavior. They do **not** cover a malicious editor recomputing the local chain/head while reactivating a source, or restoring a whole previous workspace.

## Regression test review and results

The new tests are meaningful for the specific public-route assertions, but coverage is incomplete:

- `test_public_url_only_fetch_entry_is_disabled_and_active_source_uses_registry_path` proves URL-only `fetch_url` raises and an active source can use the public registry route. It does not exercise `_fetch_url_after_authorization` or direct access through `fetcher.transport` as a forbidden no-auth path; several existing policy tests deliberately call that private helper with fake transport.
- Registry tests prove quarantined/unknown/corrupt current registry state prevents a public registry-bound fetch before fake transport calls. They do not test subclassed `SourceRegistry` overrides, stale complete workspace rollback, or maliciously recomputed conflict state.
- Legacy tests prove an unregistered URL and a quarantined source are rejected, and historical project files remain byte-identical. They do not test same-batch-ID/different-workspace registry substitution, wrong directory records, additional-source mismatch, or a revoke-between-check-and-publish race.
- Extraction artifact tests prove active source ID acceptance and later quarantine rejection. They do not mutate source URL/content digest while retaining an active source ID, or test workspace identity mismatch.
- `test_cli_apply_is_blocked_before_database_import_or_index_metadata` has database-import and index-helper tripwires; `test_programmatic_apply_guard_precedes_any_database_api_call` uses a database attribute tripwire. Both were inspected but not executed in this audit because running the programmatic test invokes importer code, which the audit explicitly forbids.
- Dry-run no-write behavior is supported by the current branch conditions in source, but the importer test suite was not run under this audit’s restriction. It is not runtime-verified here.

### Commands run

| Command | Exact result |
|---|---|
| `python -m unittest tests.test_source_registry` | **25 tests passed** in 64.767 seconds. Tests use the suite’s fake HTTP transport and temporary workspaces; no live network request was made. |
| `python -m unittest tests.test_infrastructure_candidate_format` | **14 tests passed** in 25.736 seconds. Uses temporary batch workspaces and local files; no app/database/importer is imported or run. |

### Not run

- `tests.test_step24_quarantine`: not run because it invokes `InfrastructureImporter.run` in a tripwire test; the user prohibited running the importer.
- `tests.test_infrastructure_importer`: not run because it exercises importer behavior and database-facing dry-run paths.
- `tests.test_batch_content_extractor`: not run in this audit; it is not needed to establish the identified bypasses, and the suite has previously reported unavailable `pdfplumber` cases. No missing dependency was installed.
- No app startup, MongoDB connection/API, real importer apply, or external network service was used.

## Severity summary

| Severity | Finding | Status |
|---|---|---|
| Critical | Callable internal SafeFetcher request/helper paths have no registry authorization | Open; original bypass 1 remains reachable outside the supported public method |
| High | Extraction artifact URL/content digest are not bound to active registry record | Open; new provenance substitution gap |
| High | Candidate APIs validate batch ID string, not exact workspace/manifest identity | Open; same-ID workspace substitution not rejected |
| High | Legacy authorization is not serialized through candidate publication | Open; quarantine-to-publication race |
| High | Local quarantine can be erased/replayed by rewriting or restoring self-consistent local registry state | Open; known local rollback/tampering limit |
| Closed by inspection | CLI `--apply` reaches no DB import/read/write before returning blocked; service guard first | No implementation bypass found; runtime tests omitted by restriction |

## Final recommendation

**NO-GO. Keep Step 24 OPEN.** The public fetch method and CLI apply path are improved, but a critical fetch route remains callable without authorization, candidate provenance is not fully bound to registry evidence, and local rollback/tampering can restore activation. The candidate publication race and workspace identity check also need correction and regression coverage. Do not enable cryptographic activation or importer apply. The importer and database pathways were not executed during this audit.
