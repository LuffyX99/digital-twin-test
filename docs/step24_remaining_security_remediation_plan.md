# Step 24 — Remaining Security Remediation Plan

**Decision: NO-GO. Keep Step 24 OPEN and quarantine-only.** This plan is based on the existing `docs/step24_quarantine_bypass_independent_reaudit.md` and a read-only inspection of the named implementation/test paths. It is a plan, not approval to implement. Cryptographic conflict activation and importer apply remain disabled.

## Scope and current boundary

The independent re-audit found the CLI `--apply` gate correctly positioned by source inspection. The public registry-bound fetch route and legacy URL checks are improvements, but the full enforcement boundary is not met. The most important blockers are callable internal fetch paths, incomplete extraction provenance binding, insufficient batch/workspace identity checks, a legacy authorization race, and no independent anti-rollback state.

The remedies below are split between changes possible in the local codebase and properties that need an external trust boundary or a human threat-model decision. This repository currently has no independently witnessed registry head or external freshness service; do not imply one exists.

## Finding 1 — Unauthenticated internal fetch path

**Severity:** Critical. **Locally fixable.**

**Files and functions:** `services/source_registry.py`: `_PinnedHttpTransport._request`, `SafeFetcher.__init__`, `_request_redirects`, `_fetch_url_after_authorization`, `fetch_url`, `fetch_source`, and `_fetch_source_locked`; callers/tests in `services/batch_content_extractor.py` and `tests/test_source_registry.py`.

**Root cause:** The public URL-only `fetch_url` overload was removed, but `_fetch_url_after_authorization(url)` still initiates requests with no registry context. `_request_redirects` is callable, `SafeFetcher.transport` exposes the underlying transport object, and Python underscore naming does not prevent calls. `isinstance(registry, SourceRegistry)` also accepts subclasses that can override authorization methods.

**Required fix:** Route all source-content transport requests through one operation that obtains and validates active-source authorization before cache access and network use. Do not expose a raw transport object or URL-only request helper as an independently callable fetch route. If internal decomposition remains, require a non-caller-constructible authorization context issued after validating the exact batch, directory, source ID, canonical URL and active registry record; validate that context at every transport boundary. Reject or seal authorization-overriding registry subclasses. Keep robots retrieval as an internal subrequest of an already-authorized source fetch, with explicit tests of its special case.

**Negative tests:**

- Call the internal URL helper directly without context; a fake transport tripwire must record zero calls.
- Access the fetcher’s configured transport and attempt its request path without authorization; zero calls.
- Pass a `SourceRegistry` subclass overriding `require_active_source`; quarantined source remains rejected before transport.
- Exercise unknown ID, malformed/missing registry, wrong directory, quarantined source, URL mismatch and redirect-to-disallowed-host cases.
- Exercise authorized active-source fetch and assert the exact registered canonical URL is the initial target.

**Dependencies:** Existing Python and fake transport only. No new package or service is required for closing callable local code paths.

**Acceptance criteria:** No callable repository fetch path can reach transport without a validated authorization context; tests demonstrate zero transport calls for all invalid cases. Network and cache activity occur only after active-source authorization while the same-source operation lock is held.

## Finding 2 — Candidate provenance validation

**Severity:** High. **Locally fixable.**

**Files and functions:** `services/infrastructure_candidate_format.py`: `extraction_artifact_to_candidates`, `_active_extraction_artifact_to_candidates`, `LegacyCandidateAdapter.adapt_bmsce`, `adapt_sirmvit`; `services/source_registry.py`: `require_active_source`, `require_active_source_for_url`; relevant tests in `tests/test_infrastructure_candidate_format.py`.

**Root cause:** Extraction conversion checks an active source ID but discards the returned source record. It validates the extraction’s URL as a string/provenance field and its digest as 64 hex characters, but does not bind URL, cache path or digest to the active registry source/retrieval record or verify cached bytes. A modified artifact can retain an active ID while supplying a different URL or digest. Legacy primary URLs are mapped to active records; BMSCE additional evidence is checked, but negative coverage for each evidence URL is absent.

**Required fix:** Use the actual source record returned by the registry. Require its batch, directory, campus, source ID and canonical URL to match artifact provenance. Require successful retrieval metadata, cache path and digest to agree with the source record, and verify referenced cached bytes against the digest before candidate conversion. Do not allow an artifact-provided URL or digest to override registry-bound values. For each legacy primary/additional evidence URL, preserve the registry source ID and canonical URL alongside the unmodified original evidence; reject a mismatching or non-active record. Keep historical candidate artifacts unchanged and blocked when they cannot meet the checks.

**Negative tests:** Mutate each field independently while retaining an otherwise valid active ID: source URL (same host and different host), canonical URL, digest, cache path, campus ID, directory ID, batch ID and additional evidence URL/source ID. Replace cached bytes after registration. Test duplicate/ambiguous URL mapping and quarantined additional evidence. Assert no candidate output is published and input artifacts remain byte-identical.

**Dependencies:** Existing registry and local cache; no new dependency. Any cryptographic authenticity for extraction artifacts remains unavailable locally and is covered under rollback/trust decisions below.

**Acceptance criteria:** Every emitted source-derived candidate has primary and additional provenance fields matching one current active registry record and verified cached content. Any mismatch fails closed before output publication; old unsupported artifacts remain preserved and blocked.

## Finding 3 — Batch and college workspace binding

**Severity:** High. **Locally fixable for workspace identity; independent anti-rollback is external.**

**Files and functions:** `services/source_registry.py`: `SourceRegistry.__init__`, `batch_directory`, `_colleges`, `_path`, `_load`; `services/infrastructure_candidate_format.py`: both adapter methods, `extraction_artifact_to_candidates`, `_active_extraction_artifact_to_candidates`, `InfrastructureCandidateNormalizer._normalize_college`.

**Root cause:** Candidate APIs compare `source_registry.batch_id` to a batch ID string. Separate workspaces can reuse that string; the check does not bind the registry to the actual candidate batch directory, manifest snapshot, or directory/campus tuple.

**Required fix:** Define a canonical batch identity comprising batch ID, resolved workspace root, immutable manifest/snapshot hash, and the target directory/campus workspace mapping. Require the registry and candidate batch to match that identity at every adapter/conversion boundary. Verify that a source record’s directory/campus identity agrees with the candidate college as well as the artifact. Do not rely on Python object identity alone; legitimate reloaded `CollegeBatch` objects for the same validated workspace should be accepted.

**Negative tests:** Create two temporary batches with the same batch ID but different roots, snapshots, or directory/campus mappings. Pass registry A with batch B to each legacy and extraction converter; it must reject before output. Also try an active URL from another directory, a source ID copied across directories, and a matching URL under a mismatched campus identity.

**Dependencies:** Local path and manifest validation only. This closes accidental/cross-workspace substitution, not an attacker who can replace both the workspace and every local identity field.

**Acceptance criteria:** Conversion accepts only a registry associated with the same validated workspace and target college identity. Same-ID/different-root or different-manifest fixtures fail closed; same workspace after restart remains usable.

## Finding 4 — Legacy authorization check-to-publication race

**Severity:** High. **Locally fixable.**

**Files and functions:** `services/source_registry.py`: `source_operation_lock`, `require_active_source_for_url`, `record_metadata_conflict`; `services/infrastructure_candidate_format.py`: `LegacyCandidateAdapter.adapt_bmsce`, `adapt_sirmvit`, `InfrastructureCandidateNormalizer._normalize_college`, `_atomic_create`.

**Root cause:** Legacy adapter URL resolution is not serialized under source-operation locks and the authorization is not revalidated at candidate publication. A concurrent conflict can quarantine a source after its active check but before a candidate file is published. Extraction artifact conversion does take a source lock, but legacy conversion does not retain equivalent protection through output publication.

**Required fix:** Resolve all candidate evidence URLs to source IDs, sort/deduplicate IDs, acquire their per-source locks in a stable order, revalidate active status and provenance under those locks, then retain locks until candidate output publication completes. Avoid lock-order deadlocks. If a safe all-source lock protocol cannot be established, fail/leave that college’s legacy normalization blocked. Do not make registry authorization decisions from an unlocked cached list.

**Negative tests:** Use barriers/hooks and temporary registries to pause after initial resolution, record a metadata conflict on another thread, then resume conversion. Assert either conflict waits until publication is complete or conversion sees quarantine and publishes nothing. Test two sources acquired in opposite input orders to prove deterministic locking/no deadlock. Assert unrelated college operations continue.

**Dependencies:** Existing file-lock mechanism; no new service. The actual guarantees of file locking across supported operating systems/processes must be confirmed before relying on it.

**Acceptance criteria:** There is a clear serialization order between conflict/quarantine and candidate publication. No candidate is published if quarantine linearizes first; if publication linearizes first, the candidate records that state and subsequent use must revalidate. Concurrency tests are deterministic and do not use network services.

## Finding 5 — Local registry rollback limitation

**Severity:** High when local editors/restoration are in threat model; otherwise a documented trust assumption that still blocks higher assurance. **Not solvable by local hashes alone.**

**Files and functions:** `services/source_registry.py`: `_atomic_save`, `_load`, `_validate_conflicts`, `_conflict_id`, conflict head checks, `register_source`, `record_metadata_conflict`; `docs/step24_quarantine_only.md`.

**Root cause:** Source status, conflict list, local hash chain and head share the same writable workspace. SHA-256 is unkeyed. An editor can change status to active, remove conflict records and recompute/reset the local head, or restore a complete old workspace. The loader can detect inconsistent corruption but cannot establish that the current internally consistent state is the latest authorized state.

**Required fix:** First obtain a human decision on whether privileged local file modification and full workspace restoration must be resisted. If yes, introduce a monotonic anchor in a separate trust domain, protected from the workspace writer, and require fresh authenticated receipts/checkpoints before use. Define outage behavior as fail-closed. Specify key custody, rotation/revocation, quorum/consistency, retention, recovery and independent monitoring before implementation. An external witness or service is not currently present in the project; do not treat local files or an ordinary local hash chain as a substitute. If this threat is explicitly excluded, document the exclusion and keep restore-suspected workspaces blocked pending incident review; this is a human risk acceptance and does not establish rollback resistance.

**Negative tests:** Rewrite the temporary registry to reactivate a source while deleting conflict rows and recomputing the head; reject without a valid external checkpoint. Restore a previous complete workspace snapshot; reject as stale. Test absent, stale, replayed, inconsistent and unavailable anchor receipts. These tests require an isolated fake anchor until the real trust service is selected; fake tests establish protocol behavior only, not production trust.

**Dependencies:** External independently protected monotonic storage/attestation service if rollback resistance is required. Human decisions are needed for threat model, acceptable outage behavior, trust operators, freshness bounds, key lifecycle, recovery and whether any local-only residual risk can be accepted. No such service is verified as available in the current project.

**Acceptance criteria:** For a rollback-resistant GO, stale/replayed/recomputed local state is rejected by independently anchored state after restart and on every machine, and anchor unavailability blocks source use/commit. If those properties are not implemented and operationally evidenced, retain NO-GO for any workflow that depends on quarantine as a security boundary against workspace editors.

## Finding 6 — Missing regression tests

**Severity:** High because critical gates remain unproven. **Locally fixable, with external-service simulation for protocol behavior.**

**Files and functions:** Extend tests in `tests/test_source_registry.py`, `tests/test_infrastructure_candidate_format.py`, `tests/test_batch_content_extractor.py`, and a safe isolated security test module. `tests/test_step24_quarantine.py` contains a programmatic importer invocation and must not be run under a restriction that prohibits running importer code; retain inspection or isolate static/CLI checks from that invocation.

**Root cause:** Existing tests cover the supported public fetch route, common quarantine cases, and basic legacy rejection, but omit direct internal transport entry points, malicious subclass authorization, source URL/digest substitution, same-batch-ID workspace substitution, candidate TOCTOU, and recomputed rollback. The importer tripwire test is not eligible for execution under the stated no-importer test restriction.

**Required test groups:**

1. **Fetch:** direct internal helper/transport attempts; subclass overrides; missing/malformed registry; source and directory mismatch; canonicalization aliases; quarantine before cache and network; safe active fetch with fake transport.
2. **Candidate:** extraction URL/digest/cache tampering; legacy primary/additional evidence mismatch; wrong college/directory; same-ID/different-workspace registries; current registry corruption; preserved bytes for blocked historical artifacts.
3. **Concurrency:** controlled quarantine race at legacy conversion/publication and deterministic multiple-source locking.
4. **Rollback:** recomputed local hashes, removed conflict, stale workspace restore, and—only after a trust service is chosen—receipt replay, staleness, disagreement and outage.
5. **Importer gate (separate safe policy):** static inspection or CLI-only blocked path with import/index/client tripwires that does not call `InfrastructureImporter.run`; do not run any test that invokes the importer while the explicit prohibition applies. Dry-run write prevention needs isolated source/AST or mock-only verification under a future authorization to run that code.

**Dependencies:** Existing `unittest`, temp directories, barriers and fake transport are sufficient for local code tests. Anchor tests require a protocol fake; production acceptance requires the selected external anchor. No dependency installation is proposed.

**Acceptance criteria:** Every listed negative test passes in an offline isolated process; tripwire counters demonstrate zero forbidden transport/database operations; tests do not import `app.py` or create a real client. Report exact commands and results. A green suite alone does not override missing external trust evidence or human decisions.

## Existing importer gate: preserve and verify without execution

The audit source-inspected `scripts.import_infrastructure.main` and `InfrastructureImporter.run`: CLI apply returns before database import/input reads/index calls; the method guard is its first executable statement. Keep both guards unconditional. Do not add an authorization parameter or alternate apply flag. Do not run the importer as part of this plan. Before any future apply proposal, obtain separately authorized safe verification that the CLI path, method path and dry-run write prohibition are all enforced without a database connection.

## Locally fixable versus external/human blockers

| Area | Local code/test work | External infrastructure or human decision |
|---|---|---|
| Internal fetch paths | Remove callable unauthorized transport path; test all routes and subclasses | None for code-level route closure |
| Candidate provenance | Bind URLs, digests, cache bytes and identities to the source record | None for local consistency; authenticity against malicious workspace edits is not provided |
| Workspace binding | Verify actual path/manifest/directory/campus identity | External anchor still needed if workspace replacement must be detected |
| Legacy race | Hold stable ordered locks through final revalidation and publication | Confirm file-lock semantics for deployment environment |
| Rollback resistance | Detect ordinary corruption; fail closed on known incidents | Independently protected monotonic anchor and trust operations; human threat-model/risk decision |
| Regression tests | Add offline mutation, race, identity and tripwire tests | Real anchor acceptance needs the actual service and operational evidence |

## Implementation priority order

1. Keep all conflict activation and importer apply paths blocked; do not change quarantine-only mode.
2. Close the internal fetch/transport path so authorization is mandatory at the network boundary; add direct-entry and subclass negative tests.
3. Bind extraction and legacy candidate provenance to the exact active record and verified cache content; reject same-ID/different-workspace registries.
4. Serialize legacy source checks through candidate publication; add deterministic race tests.
5. Obtain the human rollback threat-model decision. If rollback resistance is required, select and provision an independently protected monotonic anchor; otherwise explicitly document that the local-only threat is excluded and keep suspect restores blocked.
6. Complete the missing regression matrix; independently review results and operational assumptions before proposing any later stage.

## GO/NO-GO criteria

**Current decision: NO-GO. Step 24 remains OPEN.** No Step 24 completion, cryptographic activation, or importer apply is authorized by this plan.

A future GO proposal requires: no unauthorized fetch route; registry-bound and workspace-bound candidate provenance; race-safe publication; tested fail-closed behavior for corruption/staleness; a human-approved rollback threat model; an independently protected anchor if rollback resistance is required; exact offline test results; and separate human approval for any activation/apply change. Until each applicable gate is evidenced, maintain quarantine-only behavior and keep import apply disabled.
