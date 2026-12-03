# Step 23 — Read-Only 24-College Batch Pipeline Validation

**Review date:** 2026-11-28  
**Scope:** Steps 18–22 implementation and focused tests. No live source collection,
MongoDB reads/writes, importer run, or infrastructure import was performed.

## Overall decision: FAIL for Step 24 readiness

The individual components and regression suite support a 24-entry batch, isolate
college workspaces, preserve directory and campus IDs separately, and record
progress. However, the human campus-identity gate is not enforced by the public
source registration/fetch APIs or by the extractor's direct per-source method.
Those methods can be called without the Step 19 identity decision. Because this
can associate and retrieve sources for an unresolved or incorrectly linked
campus, Step 24 source collection must not start until this defect is corrected
and tested. The completed Step 18–22 files were left unchanged as required.

## Components and documentation inspected

- `services/college_directory_snapshot.py`
- `services/college_batch_state.py`
- `services/source_registry.py`
- `services/batch_content_extractor.py`
- `services/infrastructure_candidate_format.py`
- Focused tests for each component from Steps 18–22
- `docs/24_college_batch_pipeline_plan.md`
- `docs/infrastructure-candidate-format.md`
- Existing BMSCE/Sir MVIT candidate JSON and review documents
- Batch workspace root `data/research_batches/` (it does not exist yet, so no
  persisted batch workspace was available for inspection)

## Integration and 24-college coverage

The snapshot reader applies the active Bengaluru/Karnataka filter, reads only
the `college_directory` and linked `campuses` projections with `find`, and
keeps `directory_id` separate from `campus_id`. It reports missing links or
campus documents, duplicate directory IDs, duplicate campus mappings, duplicate
campus documents, and an unexpected count. The batch creator requires exactly
24 unique directory entries and blocks structurally ambiguous campus mappings.
The snapshot only includes active entries, so inactive directory records and
duplicates involving only inactive records are outside its audit scope.

The batch manifest binds all 24 snapshot rows to separate workspace paths and
stores immutable identity data, hash-chained state history, identity-review
decisions, errors, and checkpoints. State entry into `source_collection` and
later infrastructure states requires a matching human identity resolution.
The manifest cannot itself determine whether a directory link identifies the
correct physical campus; that remains a human decision. It does not auto-correct
multiple-campus mappings.

The source registry stores per-college records with both IDs and stable source
IDs. The fetcher requires an explicit domain allowlist; prefers HTTPS and
rejects HTTP unless configured otherwise; validates each redirect and DNS/IP
destination; blocks local, private, reserved and link-local destinations; and
limits ports, timeouts, response size, content types, redirects, retries and
per-domain request pacing. It respects robots.txt and uses bounded retry/backoff.
Fetched bytes are content-addressed and immutable; retrieval attempts remain
in the registry. These controls were inspected, not exercised against live
websites in this audit.

Step 21 consumes cached bytes only, verifies the cache hash and batch/college
boundary, records provenance, isolates extraction artifacts by college, reuses
successful matching artifacts, and reports per-source failures without erasing
other college results. PDF page/text limits and scanned-page warnings are
present; no OCR is performed. The batch entry point gates extraction on a
matching identity decision.

Step 22 keeps candidate files in per-college workspaces, retains original legacy
rows and extracted wording, records source IDs/hashes when available, keeps
conflicts and uncertain parent claims, and adds duplicate warnings without
merging. It rejects `Verified` and non-null application parent IDs. Unresolved
campus identity is represented as a blocked association status. Existing
BMSCE/Sir MVIT adapter bindings are fixed to directory/campus pairs 3/6 and
1/11. Legacy candidates do not carry source IDs or document hashes, so the
adapter records those fields as null instead of inventing them.

## Findings and risks

### Critical — source collection can bypass identity review

`SourceRegistry.register_source()` and `SafeFetcher.fetch_source()` accept a
directory ID and source without checking the current Step 19 college state or
identity resolution. The source-registry tests register and fetch for batches
whose colleges remain in the initial `pending` state. Separately,
`BatchContentExtractor.process_batch()` enforces identity review, but its public
`extract_source()` method does not. A caller can therefore bypass the guarded
batch entry point and fetch or extract sources associated with the manifest's
campus reference before a human confirms that campus.

**Required before Step 24:** enforce the state/identity gate at the source
registration/fetch boundary and in direct extraction calls, or expose only a
coordinator that makes those operations inaccessible until the matching human
decision is recorded. Add negative tests proving unresolved and ambiguous
colleges cannot register/fetch or directly extract campus-associated sources.
No correction was made in Step 23.

### Medium — candidate output digest omits adapter/normalizer versions

Candidate output filenames and `input_sha256` are derived from source input
hashes and the identity gate, but not the adapter or normalizer version. The
document stores those versions, yet a later normalizer upgrade with unchanged
inputs can find the old digest-named output and reuse it. Version changes should
participate in the output/checkpoint identity before relying on resume across
software upgrades. This is a stale-output risk, not an overwrite risk: output
files are create-only and different input digests get separate names.

### Low — resume snapshot freshness is caller-dependent

`resume_batch()` checks a fresh directory snapshot only when the caller supplies
`current_snapshot`. Resuming without one validates the stored manifest but
cannot detect a changed live directory/campus mapping. A future coordinator
should require a current snapshot before resuming identity-sensitive work.

### Workspace observation

There is no `data/research_batches/` directory yet, so no actual batch manifest,
source registry, cache, extraction output, candidate output or checkpoint could
be reviewed. Workspace isolation and resume behavior were assessed from code and
temporary-directory tests.

## Tests

Executed with the project virtual environment:

```powershell
.venv\Scripts\python.exe -m unittest tests.test_college_directory_snapshot tests.test_college_batch_state tests.test_source_registry tests.test_batch_content_extractor tests.test_infrastructure_candidate_format -v
```

**Result: 62 tests passed, 0 failed.** The tests use mocks and temporary
directories. They cover 24-entry snapshots and ID separation; missing and
duplicate mappings; state transitions and resume; source policy, cache and
retries; extraction provenance, limits and failures; candidate conversion,
status rules, conflict preservation, duplicate warnings and batch isolation.
The suite does not currently test the source-registration/fetch identity-gate
bypass described above.

## Database, importer, and file safety

- No MongoDB connection was opened; no documents or indexes were read or
  changed by this validation.
- `app.py`, `database.init_db()`, and
  `ensure_bengaluru_college_directory()` were not called.
- The infrastructure importer was not run.
- No staging files, approval manifests, research documents, candidate JSON,
  review reports, or human-review packages were modified.
- The only file created for Step 23 is this report.

## Step 24 decision

**Not ready for source collection.** First close the critical identity-gate
bypass and add regression tests at the registration, fetch and direct-extraction
interfaces. Then address version-sensitive candidate resume identity and make
fresh-snapshot requirements explicit for resume. Re-run the Step 18–22 suite and
review the corrected code before starting any live source collection.

## Step 23A remediation results

**Remediation date:** 2026-11-29  
**Scope:** The three safety defects from the original audit. No Step 24 work was started.

### Defect 1 — Campus identity review enforcement

- Added the shared `require_campus_identity_review()` validation in the Step 19 batch state service. It validates the current manifest and hash-chained review history, and binds the decision to the batch, directory ID, and campus ID in the immutable snapshot.
- Source registration, direct source fetching (including cached reuse), direct per-source extraction, batch extraction, and each college's candidate normalization now call the shared gate. A rejected college does not prevent other reviewed colleges from proceeding.
- Tests cover unresolved registration/fetch/extraction/normalization, mismatched directory and campus IDs, valid reviewed operations, and college isolation. A pre-seeded unresolved source test confirms `fetch_source()` cannot be used as a direct bypass.

### Defect 2 — Candidate output identity versions

- Adapter and normalizer version identifiers are now included in the candidate input digest, digest-derived filename, output metadata, normalization provenance, and checkpoint identity/metadata.
- Existing output reuse validates its input digest and both software versions; outputs remain create-only. Tests verify a normalizer-version change creates a distinct output while retaining the previous file, and stale output provenance is rejected without overwriting the file.

### Defect 3 — Fresh snapshot on resume

- `resume_batch()` now requires a valid current snapshot newer than batch creation. It validates the 24-row snapshot and compares each directory ID, campus ID, institution name, category, campus name, and mapping status with the batch's immutable identities.
- Missing, malformed, stale, changed, or ambiguous mappings are rejected. Resume does not rebase or rewrite batch history, checkpoints, or manifests; it still never recreates an existing batch.

### Regression results and safety

- Command: `.venv\Scripts\python.exe -m unittest tests.test_college_directory_snapshot tests.test_college_batch_state tests.test_source_registry tests.test_batch_content_extractor tests.test_infrastructure_candidate_format -v`
- Result: **69 tests passed, 0 failed**.
- No MongoDB writes or index changes occurred. `app.py`, database startup helpers, and the infrastructure importer were not called. No external website was fetched.
- Existing BMSCE and Sir MVIT research, candidate, review, and human-review files were not modified. No existing batch manifests, cached content, or previous candidate outputs were deleted or overwritten.

### Repeat-audit status

**Ready for a repeat Step 23 audit.** This is not authorization to start Step 24; the repeat audit should verify these corrections before any source collection.
