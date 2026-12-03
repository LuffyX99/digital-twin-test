# Step 24.2B — Quarantine Bypass Remediation Report

**Status: the three audited bypasses are closed in the reviewed entry points; implementation remains quarantine-only. Cryptographic conflict activation remains disabled. This is not Step 24 completion or security approval.**

## Executive assessment

The public URL-only fetch method now requires a real `SourceRegistry` and stable source identity. Legacy candidate adapters require each evidence URL to resolve unambiguously to a current active record in the same batch and college. The importer CLI blocks `--apply` before database-module import, input reads, index inspection, or database API use; the service method retains its unconditional first-operation apply guard.

The remediation also links conflict original metadata/version/digest to the preserved source baseline. It does not address full-workspace rollback, privileged local edits, trusted registry freshness, or cryptographic activation. Legacy research artifacts whose URL provenance is absent from the current registry remain blocked. Their source files were not modified.

## Root causes and corrections

### 1. SafeFetcher bypass — closed

**Root cause:** `SafeFetcher.fetch_url(url)` called redirect/request logic directly and had no batch, source ID, or registry context. The allowlist constrained destination safety, not source quarantine authorization.

**Correction:** Public `fetch_url(registry, directory_id, source_id, force=False)` delegates to `fetch_source`. `fetch_source` requires an actual `SourceRegistry` instance, takes the source operation lock, and reaches `require_active_source` before cache reuse or network access. The URL-only call now raises `TypeError`. The internal URL request routine is underscored/private and only called by the already-authorized source path; robots retrieval uses the internal request loop as fetch policy. The default pinned transport type is private. Existing URL validation, redirect checks, robots rules, response bounds, content-type checks, cache checks, and hash-addressed cache behavior remain.

**Tripwire evidence:** `test_public_url_only_fetch_entry_is_disabled_and_active_source_uses_registry_path` asserts URL-only access raises before fake transport use, then proves the same active source fetches through the registry-bound path. Quarantined, unknown, and invalid registry-state tests assert no fake transport calls.

### 2. Legacy candidate adapter bypass — closed for active conversion

**Root cause:** adapters consumed `source_url` text from legacy files and emitted candidate records without consulting current quarantine state or retaining a registry source ID.

**Correction:** `LegacyCandidateAdapter.adapt_bmsce` and `adapt_sirmvit` now require the batch-matching `SourceRegistry`. Every primary source URL (and BMSCE additional evidence URL) must map to exactly one source record in the bound directory and that record must be active. The normalized candidate carries the primary source ID; BMSCE additional evidence entries carry their own resolved source IDs. An absent mapping, quarantined record, malformed registry, or wrong registry batch rejects conversion. Normalization catches the rejection as a failed college result; it does not silently activate the artifact or modify the historical JSON. Synthetic test fixtures verify active URL-to-ID mapping. Existing BMSCE/Sir MVIT artifacts without sufficient current registry provenance are verified to remain blocked and byte-preserved.

### 3. Importer CLI apply guard — closed for repository entry points

**Root cause:** the CLI imported `database` at module load and ran `import_indexes_ready(database)` before `InfrastructureImporter.run(..., dry_run=False)` reached its method guard.

**Correction:** `scripts.import_infrastructure.main` returns the unconditional blocked report immediately after argument parsing when `--apply` is present. This occurs before reading input/review files, importing `database`, inspecting indexes, constructing `InfrastructureImporter`, or invoking a database method. Dry-run imports the database module later and retains existing read-only/preflight behavior. `InfrastructureImporter.run` still checks `not dry_run` as its first executable statement and returns before any database API use. No authorization flag was added.

**Tripwire evidence:** `test_cli_apply_is_blocked_before_database_import_or_index_metadata` replaces Python's import function with a database-import tripwire and index helper with a failure tripwire; both remain untouched. `test_programmatic_apply_guard_precedes_any_database_api_call` uses an object that raises on every attribute access and receives zero accesses.

### Additional registry consistency correction

Conflict load validation now requires conflict `original_metadata`, `original_metadata_version`, and `original_metadata_sha256` to match the linked source's preserved `registered_metadata`, `metadata_version`, and `metadata_sha256`; proposed digest must differ. This rejects self-consistent but source-mismatched conflict contents when normal validation loads the current workspace. Local hashes remain consistency checks, not trusted history.

## Entry points and callers traced

### Fetch and source use

Repository-wide Python search found production fetch callers only in `SafeFetcher` itself; batch extraction calls `fetch_source`, which reaches `require_active_source` before cache/network use. New public `fetch_url` routes to the same `fetch_source` path. The transport request is reached only from `_request_redirects`; the default transport is now a private implementation class. `BatchContentExtractor.extract_source` separately rechecks active status before cached extraction. Candidate extraction conversion separately checks active registry provenance. Low-level HTML/PDF parser functions accept bytes and remain internal parsing helpers without authorization context; they do not fetch or select sources.

### Candidate conversion

The production legacy conversion callers are `InfrastructureCandidateNormalizer._normalize_college` → `LegacyCandidateAdapter.adapt_bmsce` or `adapt_sirmvit`. Both pass a `SourceRegistry(self.batch)` and the adapter resolves every row's URL against that directory's active sources. Extraction artifacts still pass the active source ID filter and `extraction_artifact_to_candidates` check. No other production caller of the legacy adapters was found. The legacy files and candidate/research documents were read-only during tests.

### Importer

The only production apply route found is `scripts.import_infrastructure.main` → `InfrastructureImporter.run`. CLI `--apply` stops before database import/index helper. Programmatic `InfrastructureImporter.run(..., dry_run=False)` stops at its first statement. `import_indexes_ready(database_api)` remains a callable metadata-read helper used by dry-run; it is not an apply route, and `main --apply` no longer calls it. The importer service accepts a caller-provided database object, so it cannot undo a connection that external caller code created before invoking the method; it makes no method-level database call on the blocked apply route. No database object was created in remediation tests.

## Files modified

- `services/source_registry.py`
- `services/infrastructure_candidate_format.py`
- `scripts/import_infrastructure.py`
- `tests/test_source_registry.py`
- `tests/test_infrastructure_candidate_format.py`
- `tests/test_step24_quarantine.py`
- `docs/step24_quarantine_only.md`

Created this report: `docs/step24_quarantine_bypass_remediation_report.md`.

No prior report, research file, snapshot, approval, or candidate artifact was modified or deleted.

## Verification

Exact focused test commands executed during this remediation:

| Command | Result |
|---|---|
| `python -m unittest tests.test_source_registry` | **25 tests passed** in 64.453 seconds (final source-fetch run). |
| `python -m unittest tests.test_infrastructure_candidate_format tests.test_step24_quarantine` | **17 tests passed** in 29.709 seconds (final candidate, CLI and service guard run). |

A preliminary candidate-only run (`python -m unittest tests.test_infrastructure_candidate_format`) ran 14 tests and reported five errors because legacy tests assumed unregistered historical artifacts could normalize; the tests were revised to assert those artifacts remain blocked and preserved, and to use synthetic registry-backed provenance for positive conversion. The final combined rerun above passed.

No dependency installation occurred. The `pdfplumber`-dependent extractor suite was not run during this remediation. The database-dependent historical importer suite was not run. No app, real importer apply, database client/API, live website, TSA, OCSP/CRL, or witness service was used. Test transport was fake; importer tests used tripwire objects.

## Remaining risks and boundaries

- Python underscore naming is a convention, not access control. Direct callers that deliberately invoke `_fetch_url_after_authorization` or internal parser/transport details can bypass public API design; repository production call sites were searched and no such alternate source fetch caller was found. Keep internal methods out of public exports and require code review for new call sites.
- Local registry hashes and atomic file replacement do not detect restoration of a complete older workspace or privileged local modification. Suspected rollback must remain blocked for incident review.
- The registry is local and has no externally witnessed freshness. This remediation does not establish global or cross-machine currentness.
- The legacy adapters fail the whole legacy conversion for a college when any required source is unknown/quarantined. That safely blocks uncertain rows but can also block other legacy rows in that same artifact. Other college workspaces and independently processed active sources remain isolated.
- The existing legacy research artifacts mostly lack explicit registry IDs. URL-to-record matching proves only a current local URL association, not that the historical artifact was originally produced from those exact bytes. Such artifacts need separate human review and must not be treated as newly verified evidence.
- Import apply remains impossible. Dry-run can still import the database module and perform existing metadata/preflight reads. The guard does not prevent a third-party caller from opening a database connection before passing it to the service.
- Cryptographic reviewer signatures, authorization, timestamp validation, external journal anchoring, and conflict resolution/activation remain unimplemented.

## Final result

**PASS for closure of the three audited repository bypasses based on the final focused test runs above.** Quarantine-only behavior remains bounded and local; privileged rollback, external freshness, and cryptographic activation are not solved. Step 24 remains incomplete, import activation remains blocked, and no human security decision has been approved.


