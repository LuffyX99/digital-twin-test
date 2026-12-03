# Step 24.2B — Independent Quarantine Security Audit

**Result: FAIL.** A critical quarantine bypass exists in a public fetch method. A second source-to-candidate path bypasses registry quarantine, and the CLI performs database API work before reaching the importer’s apply guard. Per instruction, the audit stopped after confirming the critical bypass. No tests or importer/database operations were run during this audit. No implementation changes were made.

## Scope and method

Read-only inspection covered the requested services, tests, documentation, and related batch/source registry interfaces. The requested prior implementation test outcomes are noted separately below; they are not independent reruns in this audit. The sole file created by this audit is this report.

## Files and functions inspected

- `services/source_registry.py`: `SafeFetcher.fetch_url`, `fetch_source`, `_fetch_source_locked`, `SourceRegistry._load`, `_validate_source`, `_validate_conflicts`, `list_active_sources`, `require_active_source`, `register_source`, `_record_conflict_locked`, `record_metadata_conflict`, `record_retrieval`, and local file-lock/atomic-save helpers.
- `services/batch_content_extractor.py`: `extract_html_document`, `extract_pdf_document`, `_process_college`, `extract_source`, and `_extract_source_locked`.
- `services/infrastructure_candidate_format.py`: `LegacyCandidateAdapter.adapt_bmsce`, `adapt_sirmvit`, `extraction_artifact_to_candidates`, `_active_extraction_artifact_to_candidates`, `InfrastructureCandidateNormalizer.run_batch`, and `_normalize_college`.
- `services/infrastructure_importer.py`: `InfrastructureImporter.run` and its write/read call sites.
- `scripts/import_infrastructure.py`: module imports, `main`, and `import_indexes_ready`.
- `services/college_batch_state.py`: `CollegeBatch` manifest/workspace checks and persistence boundaries.
- `tests/test_step24_quarantine.py`, modified source registry/extractor/candidate tests, and `tests/test_infrastructure_importer.py`.
- `docs/step24_quarantine_only.md`, `docs/24_college_batch_pipeline_plan.md`, and `docs/infrastructure-candidate-format.md`.

## Enforcement path review

| Operation | Intended guarded path | Audit result |
|---|---|---|
| Active selection | `SourceRegistry.list_active_sources` loads the strict registry; legacy registries return no active sources; source status and conflict log are validated. | PASS for this API under internally consistent current local files. A full old-workspace restore can replay a formerly active state; see rollback limits. |
| Registered-source fetch | `SafeFetcher.fetch_source` takes a per-source lock; `_fetch_source_locked` calls `require_active_source` before cache reuse or network fetching. | PASS for this entry point. |
| Arbitrary URL fetch | `SafeFetcher.fetch_url(url)` directly calls `_request_redirects` and returns content. It accepts no registry, source ID, batch, or quarantine context. | **FAIL — critical bypass.** A caller can fetch a quarantined source URL directly, bypassing `fetch_source`. The URL allowlist/SSRF checks do not establish source quarantine status. |
| Registered cached extraction | `BatchContentExtractor.extract_source` takes the source lock; `_extract_source_locked` requires active state before reading cached bytes or reusing/creating extraction artifacts. Batch extraction iterates only `list_active_sources`. | PASS for these entry points. |
| Raw HTML/PDF parsing | `extract_html_document(content)` and `extract_pdf_document(content)` are callable independently and have no registry/source parameter. | **FAIL as a universal quarantine guarantee.** They are low-level parsers and cannot establish whether arbitrary bytes belong to a quarantined source. They are safe only when reached through the guarded extractor. |
| Extraction-artifact candidate conversion | `extraction_artifact_to_candidates` checks matching registry/batch and active status under the source lock. The batch normalizer filters extraction artifacts by active source IDs and rechecks through the conversion function. | PASS for extraction artifacts on this path, subject to rollback caveat. |
| Legacy candidate normalization | `_normalize_college` calls legacy adapters before the guarded extraction-artifact loop. `LegacyCandidateAdapter` reads the supplied legacy candidate file and converts rows without checking source IDs against `SourceRegistry`. | **FAIL — high severity bypass.** Legacy candidate evidence can be normalized without quarantine lookup; these rows do not necessarily retain registry source IDs usable for filtering. |
| Resume/retry | Batch extraction recalculates active sources; direct extraction and fetching recheck status; source-specific lock serializes same-source conflict update with these guarded operations. | PASS for normal restart against the current registry. Not safe against undetected full-workspace rollback. |
| Import apply via service method | `InfrastructureImporter.run` checks `if not dry_run` at method entry and returns a blocked report before its own `database.find`/`database.insert` paths. No caller-settable enable parameter exists. | PASS within this method, by code inspection only. It was not invoked. |
| Import apply via public CLI | `scripts/import_infrastructure.py` imports `database` at module load and calls `import_indexes_ready(database)` inside `main` before `InfrastructureImporter.run`. That helper calls `index_information()`. | **FAIL — high severity guard-scope gap.** `--apply` reaches database/client initialization and index reads before the service guard. No insert is evident before the guard, but the claim that the guard runs before every database API call is false for the CLI. |

## Security findings

### Critical — public `fetch_url` bypasses quarantine

**Evidence:** `SafeFetcher.fetch_url` (`services/source_registry.py`, around line 561) accepts only a URL and calls `_request_redirects`; `fetch_source` is the separate path that checks active state. There is no repository-level call restriction preventing code from calling `fetch_url` directly.

**Impact:** A caller with a quarantined source URL can retrieve its content without `require_active_source`. This violates the required “never fetched” boundary. Existing allowlist and SSRF protections control destination safety, not authorization to use this source.

**Required correction:** Remove/privatize the public arbitrary-source fetch route or require it to accept and validate a registry, directory ID, and source ID before any network or cache operation. Keep robots retrieval as an internal URL request path that cannot be confused with source-content fetch. Add a regression test proving a quarantined source cannot be fetched through every public fetch API. Do not implement during this audit.

### High — legacy adapter path bypasses quarantine during normalization

**Evidence:** `InfrastructureCandidateNormalizer._normalize_college` adapts `legacy_candidate_paths` before it reads the registry active set for extraction files. `LegacyCandidateAdapter.adapt_bmsce` and `adapt_sirmvit` require a reviewed batch identity but do not require active registry source records or reject quarantined source evidence.

**Impact:** Legacy candidate artifacts can enter normalized candidate outputs without proving that their source remains active. Since legacy rows may identify sources by URL/evidence text rather than current `source_id`, the normalizer may be unable to match those rows to quarantine records.

**Required correction:** Define a deterministic source-to-registry mapping for legacy evidence and filter/stop when it is absent or quarantined, or keep legacy normalization outside any workflow that claims quarantine enforcement. Preserve source files. Add cases for a legacy row whose URL maps to a quarantined source and one unrelated active row. Do not silently treat missing source IDs as active.

### High — importer apply guard is not ahead of CLI database access

**Evidence:** The method-level guard at `services/infrastructure_importer.py` around line 90 is first in `run`; however, `scripts/import_infrastructure.py` imports `database` at module scope and `main` calls `import_indexes_ready(database)` before `run`. The index helper calls database collection `index_information()`.

**Impact:** The service method prevents its own apply-time `find`/`insert` logic from running, but the public `--apply` command can initialize the database client and issue read operations before the guard. The audit did not execute this path. The documentation overstates the guard as preceding “any database API use” unless limited to direct calls to `InfrastructureImporter.run`.

**Required correction:** Put an apply-disabled gate at the CLI entry before importing/initializing the database module or calling `import_indexes_ready`; retain the service-level guard as defense in depth. Runtime testing should use a database spy that fails on every API call and verify apply returns blocked with zero calls. Do not weaken the guard.

### High — conflict evidence is not cross-checked against the source baseline

**Evidence:** `_validate_conflicts` validates the conflict’s `original_metadata` against its own declared digest/version and checks that the linked source is quarantined. It does not compare that original metadata/version/digest to the source record’s `registered_metadata`, `metadata_version`, and `metadata_sha256`.

**Impact:** A self-consistent but mismatched conflict record can pass ordinary schema validation if its event/hash fields are updated along with the record. Privileged local edits are outside the claimed protection, but this missing linkage also weakens consistency validation and auditability.

**Required correction:** Require original metadata, version, and digest in each conflict record to equal the source’s immutable registered metadata snapshot and stored metadata version/digest. Reject a proposed metadata digest equal to the original when validating loaded records. Add positive and negative consistency tests.

### Medium — duplicate conflict identity includes free-form reason

**Evidence:** `_conflict_id` hashes the reason in addition to batch/source/metadata identities. Repeating identical proposed metadata with different reason wording creates a second event rather than deduplicating the same underlying metadata conflict.

**Impact:** Duplicate detection is deterministic for identical reason strings (as in the current test), but not semantic across wording variations. This can create redundant conflict records and unstable conflict IDs for equivalent proposals.

**Required correction:** Decide whether reason is identity or event annotation. If metadata identity defines a duplicate, derive the stable ID from batch/directory/source/canonical URL and original/proposed digests; preserve separate reason observations without duplicating the underlying conflict.

### Low — registration adds sources to the active set immediately

**Evidence:** A newly registered source is stored with `source_status: "active"`; there is no separate source selection operation. Discovery/domain claims remain `unreviewed`.

**Impact:** The API treats source registration itself as selection for fetch/extraction. If “active sources explicitly selected” requires a distinct selection decision, that requirement is not met. This does not create a quarantine-release transition, but it makes registration a broad eligibility decision.

**Required correction:** Clarify that registration is the explicit selection event, or introduce a separate reviewed selection state without any path to reactivate quarantined entries. Add a test distinguishing discovered-only from selected active sources.

## Fail-closed and integrity attack results from inspection

| Attack | Detection/result | Limit |
|---|---|---|
| Missing quarantine schema/lifecycle | Legacy registry produces no active set; an attempt to upgrade marks legacy entries quarantined. | Full older workspace restore remains undetectable. |
| Missing top-level conflict list/head | Strict root-key/schema/head validation raises; source use blocks. | Applies to current workspace contents only. |
| Corrupted JSON / duplicate JSON keys | `json.load(object_pairs_hook=...)` rejects duplicate keys; parsing/schema errors propagate as registry errors. | No external immutable copy to compare against. |
| Wrong metadata digest/version | Source and conflict self-hashes are recomputed; mismatches reject. | Conflict original metadata is not compared to the linked source baseline (High finding). |
| Truncated/reordered conflict log | Sequence, predecessor hash and retained `conflict_head_sha256` mismatch reject. | Restoring the entire old file, including old head, is not detected. |
| Duplicate conflict record | Duplicate conflict ID check rejects duplicate IDs; recording the exact same ID is idempotent. | Different reason strings produce different IDs for otherwise same metadata (Medium finding). |
| Conflicting metadata version | Re-registering same canonical URL with changed registered metadata calls `_record_conflict_locked`, preserves original snapshot/history, and sets source quarantined. | No general cross-URL/cross-source semantic conflict detector was found. |
| Invalid source ID | `source_operation_lock` validates the `src_<24 hex>` form; source lookup also fails unknown IDs. | `fetch_url(url)` bypasses source IDs entirely. |
| Cross-batch/college substitution | Registry identity, source batch/college, stable source ID and conflict linkage are checked; workspace path is derived from the batch manifest. | Local privileged file rewriting/whole-workspace rollback is not covered. |
| Missing individual conflict with source still quarantined | Conflict-head mismatch detects deletion while retaining the newer head. | If an old consistent workspace is restored, deleted conflict and old head disappear together. |
| Stale workspace restoration/full rollback | **Not detected.** The local chain/head are stored in the same restorable workspace. | Explicitly not external anti-rollback protection; after suspected restore the batch must remain blocked pending human incident review. |

## Importer guard assessment

For direct `InfrastructureImporter.run(..., dry_run=False)`, the guard is first in the method and returns before its own database reads/writes. Its argument list contains no `authorized=True` override. Dry-run follows a separate branch and can perform database reads for preflight; it does not insert. The CLI path is different: `database` is imported and index metadata read before the method guard. Thus apply writes are blocked inside the service, but the CLI is not a “no database API before block” path. No importer or database operation was performed during this audit.

## Test quality and exact test status

**This audit ran no tests.** After identifying the critical `fetch_url` bypass, the stop instruction prohibited proceeding with runtime tests. No package was installed, and no test command was issued in this audit.

The prior implementation handoff recorded these results (not independently rerun here):

| Command / suite | Recorded result | Audit assessment |
|---|---|---|
| `python -m unittest tests.test_source_registry` | 23 tests passed | Covers registry lifecycle, conflict persistence, local corruption/head checks, and offline fake transport; does not cover public `fetch_url` bypass. |
| `python -m unittest tests.test_batch_content_extractor` | 17 tests; 3 errors from missing `pdfplumber` | Missing dependency is environment-only. The PDF extraction suite remains unverified here; the errors do not show quarantine regression. |
| `python -m unittest tests.test_infrastructure_candidate_format` | 13 tests passed | Includes extraction-artifact quarantine filtering; does not cover legacy-adapter quarantine bypass. |
| `python -m unittest tests.test_college_batch_state` | 25 tests passed | Batch-state tests; no external freshness/rollback proof. |
| `python -m unittest tests.test_step24_quarantine` | 1 test passed | Static AST check only: verifies the first statement tests `not dry_run` and no `authorized` parameter. It does not inspect the guard body, CLI ordering, or assert zero DB calls. |
| `python -m unittest tests.test_college_batch_state tests.test_infrastructure_importer.InfrastructureImporterTests.test_step24_import_activation_is_disabled` | 25 passed; test module failed to import because `pymongo` was missing | Environment limitation, plus a test isolation gap: importer tests import `scripts.import_infrastructure`, which imports `database.py` at module load. The audit did not import that CLI or create a Mongo client. Existing apply tests in `test_infrastructure_importer.py` also assert historical apply behavior and need reconciliation with the new unconditional block. |

The three `pdfplumber` errors are explained by the absent package at the PDF parser import site; no dependency was installed. The `pymongo` failure is explained by module-level imports in the importer test/CLI path; it prevented test collection before importer tests executed. It is environment-related, but exposes that these tests are not cleanly isolated from the DB module and could initialize a client when dependencies are present.

## Rollback limits

The conflict chain and retained head detect internal inconsistency, reordering, and truncation when the newer head remains present. They do not prove that the local registry is the newest version. Restoring an older complete workspace can restore a pre-conflict `active` status and matching old empty conflict chain. This is an acknowledged design limitation, not a detected attack. Do not describe local hashes as external anchoring or anti-rollback protection.

## Required corrections before accepting quarantine-only status

1. Close the `SafeFetcher.fetch_url` bypass and add a regression test across all public fetch entry points.
2. Ensure legacy candidate adaptation cannot normalize evidence from a source quarantined in the current registry; missing source mapping must not be treated as active.
3. Move an apply-disabled check ahead of database import/initialization and index inspection in the CLI; preserve the method guard.
4. Bind each conflict’s original metadata/version/digest back to the source’s registered metadata snapshot during load validation.
5. Clarify and test the active-source selection semantics; determine whether registration itself is sufficient explicit selection.
6. Decide duplicate identity semantics independent of free-form conflict reason, or document that reason changes create distinct conflict events.
7. Keep workspace restore/recovery blocked because no external anti-rollback mechanism exists; do not silently resume a restored workspace.
8. Replace or supplement the AST-only importer test with safe tests that verify zero database API calls without invoking a live CLI or MongoDB. Update obsolete apply tests. Run PDF-dependent tests only in an already provisioned offline test environment.

## Final decision

**FAIL — quarantine-only implementation does not yet meet the mandatory enforcement boundary.** `SafeFetcher.fetch_url` permits fetching a quarantined URL without registry state; legacy candidate adaptation can bypass registry quarantine; and the CLI reaches database API/index inspection before the method-level apply guard. The local chain remains vulnerable to full-workspace rollback, as documented. The audit did not fix these findings. Cryptographic activation remains disabled, and Step 24 is not complete.
