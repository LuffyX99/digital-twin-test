# Step 16 — Design: Automated 24-College Batch Infrastructure Pipeline

**Design date:** 2026-11-28  
**Scope:** Architecture and implementation plan only; no code, data, schema, index, or importer changes.  
**Database:** `smart_campus`  
**Directory source:** existing active Bengaluru college directory and linked campus records.

## Executive summary

Build a resumable research-and-review pipeline that processes the existing 24 active Bengaluru college-directory entries as one coordinated batch while preserving a separate, versioned work area and quality report for each college. The pipeline discovers likely official sources, extracts source-supported observations, preserves provenance and uncertainty, and stops at human review. It never turns extraction confidence, an official-domain URL, or an institution-identity flag into infrastructure verification.

After human review and a separate import-preparation approval, a coordinator can invoke the existing importer once per approved campus ID. The importer's one-campus restriction, approved manifest checks, uniqueness indexes, and partial-failure behavior remain intact. The coordinator does not combine campuses into one input file or claim a batch-wide transaction.

## 1. Existing project and live baseline

### Directory and campus snapshot

The active-directory query follows the application filter: `city` equals Bengaluru, `state` equals Karnataka, and `is_active` is not false. A read-only query on 2026-11-28 found 24 entries, each linked by `college_directory.campus_id` to a campus record. The linked campus ID—not the directory record ID—is the integer the importer expects.

| Directory ID | Directory name | Category | Linked campus ID | Campus record name | Campus identity status | Identity classification |
|---:|---|---|---:|---|---|---|
| 1 | Sir M. Visvesvaraya Institute of Technology (Sir MVIT) | Engineering | 11 | Sir M. Visvesvaraya Institute of Technology | Verified | institution_identity_only |
| 2 | R.V. College of Engineering | Engineering | 5 | RV College of Engineering | Unverified | unverified_directory |
| 3 | B.M.S. College of Engineering | Engineering | 6 | BMS College of Engineering | Verified | institution_identity_only |
| 4 | Ramaiah Institute of Technology | Engineering | 59 | Ramaiah Institute of Technology | Unverified | unverified_directory |
| 5 | PES University | Engineering | 60 | PES University | Unverified | unverified_directory |
| 6 | Bangalore Institute of Technology | Engineering | 61 | Bangalore Institute of Technology | Unverified | unverified_directory |
| 7 | Dayananda Sagar College of Engineering | Engineering | 62 | Dayananda Sagar College of Engineering | Unverified | unverified_directory |
| 8 | Nitte Meenakshi Institute of Technology | Engineering | 9 | NITTE Meenakshi Institute of Technology | Unverified | unverified_directory |
| 9 | Cambridge Institute of Technology | Engineering | 63 | Cambridge Institute of Technology | Unverified | unverified_directory |
| 10 | MVJ College of Engineering | Engineering | 64 | MVJ College of Engineering | Unverified | unverified_directory |
| 11 | New Horizon College of Engineering | Engineering | 65 | New Horizon College of Engineering | Unverified | unverified_directory |
| 12 | CMR Institute of Technology | Engineering | 66 | CMR Institute of Technology | Unverified | unverified_directory |
| 13 | Dr. Ambedkar Institute of Technology | Engineering | 67 | Dr. Ambedkar Institute of Technology | Unverified | unverified_directory |
| 14 | IIIT Bangalore | Engineering | 68 | IIIT Bangalore | Unverified | unverified_directory |
| 15 | Christ University | University/Degree | 69 | Christ University | Unverified | unverified_directory |
| 16 | Jain University | University/Degree | 45 | Jain University | Unverified | public_directory |
| 17 | Bangalore University | University/Degree | 70 | Bangalore University | Unverified | unverified_directory |
| 18 | St. Joseph's University | University/Degree | 71 | St. Joseph's University | Unverified | unverified_directory |
| 19 | Mount Carmel College | University/Degree | 46 | Mount Carmel College | Unverified | public_directory |
| 20 | NMKRV College for Women | University/Degree | 72 | NMKRV College for Women | Unverified | unverified_directory |
| 21 | Vijaya College | University/Degree | 73 | Vijaya College | Unverified | unverified_directory |
| 22 | National College | University/Degree | 74 | National College | Unverified | unverified_directory |
| 23 | MES College | University/Degree | 75 | MES College | Unverified | unverified_directory |
| 24 | Seshadripuram College | University/Degree | 51 | Sheshadripuram College | Unverified | public_directory |

Only Sir MVIT (directory ID 1 → campus ID 11) and BMSCE (directory ID 3 → campus ID 6) currently have `Verified` campus records, and both are classified `institution_identity_only`. The remaining 22 linked campuses are unverified (`unverified_directory` or `public_directory`). Existing directory-to-campus links are useful leads, not sufficient evidence of the correct current physical campus—especially for institutions with multiple Bengaluru locations. The pipeline must not mark these campuses Verified automatically.

A read-only count across the 24 linked campus IDs found 40 buildings (30 `simulated_demo`, 10 `admin_registered`), 36 admin-registered floors, 81 simulated rooms, and 60 simulated equipment records. These existing records are protected data, not evidence that each college has verified infrastructure. BMSCE and Sir MVIT research documents and candidate files already exist and must remain untouched; future batch outputs are versioned separately.

### Existing research and candidate conventions

- BMSCE candidates use grouped top-level collections such as `buildings`, `floor_facts`, `room_code_groups`, `laboratories`, and `equipment`, with direct evidence objects and four review statuses. Its research report documents source conflicts and existing records.
- Sir MVIT uses a flat `candidates` list with file-local `candidate_ref`, `record_type`, published observation, source URL/locator/description, parent context, uncertainty notes, and the same four review statuses. It contains 10 location labels, two floor observations, 70 identifiable classroom rows, 57 lab/named-space observations, and 34 equipment/software observations.
- The shapes are not identical and neither is importer input. Implement a versioned adapter to a common research envelope; do not rewrite or normalize the existing BMSCE/Sir MVIT files in place. Preserve source-specific values and original candidate references.

Allowed candidate review labels remain `Needs Review`, `Parent Relationship Unconfirmed`, `Source Conflict`, and `Candidate for Import`. These are research states. None means `Verified` or human-approved importer data.

### Existing importer and application constraints

The importer targets existing collections `buildings`, `floors`, `rooms`, and `equipment`; its document fields follow the current application model (`campus_id`, `building_id`, `floor_id`, `room_id`, `name_key`, `room_number_key`, `import_key`, and provenance fields). Buildings/floors/rooms/equipment need resolved parent references according to type. It validates cross-campus/cross-building/floor/room relationships, source URLs, a matching approved review manifest, and existing-record conflicts. It checks the existing unique indexes before apply; it does not create them.

The CLI `--college-id` means `campuses.id`, not `college_directory.id`, and `InfrastructureImporter.run` rejects a mixed-campus file. Dry-run is read-only. Apply preflights the file, then inserts sequentially; the configured standalone deployment has no multi-document transactions. A runtime/database failure can leave a partial campus import, reported for recovery. Unique keys and exact-input reruns aid safe recovery; they do not provide an all-college transaction.

**Startup hazard:** `app.py` calls `database.init_db()` and `ensure_bengaluru_college_directory()` at import/startup. Those paths create indexes and can insert/update/archive directory and campus records or seed demo data. Batch discovery workers must not import or launch the Flask application. Use a dedicated read-only directory snapshot reader; the future importer subprocess may use only the existing standalone CLI after explicit approval.

## 2. Proposed architecture

### A. Batch coordinator

A new command-line coordinator owns one immutable `batch_id` and a manifest of all 24 directory entries. It schedules college workers with bounded concurrency, maintains durable per-college checkpoints, aggregates quality reports, and can resume work. It never writes to MongoDB. Every operation is scoped by both the directory ID and its linked campus ID, plus a per-college key derived from a stable directory identity.

Recommended components:

1. **Read-only directory snapshotter:** fetches the active 24 entries and linked campus identity/status once at batch start; records snapshot time and a hash. It rejects duplicate directory IDs, missing campus links, or ambiguous mappings for review.
2. **Identity/source resolver:** determines whether the directory entry maps to one particular Bengaluru campus and discovers candidate official domains. Identity resolution is a gate, not a heuristic auto-update.
3. **Source registry and fetcher:** tracks approved/candidate URLs, retrieval metadata, retry state, rate limits, and content hashes.
4. **Format extractors:** HTML pages/tables, text PDFs, scanned-PDF OCR fallback, and structured documents. Each returns raw source spans plus proposed facts.
5. **Candidate normalizer:** converts extraction results to the shared research envelope without adding facts or parent links.
6. **Validator and conflict detector:** checks required evidence, candidate fields, allowed statuses, probable duplicates, unresolved hierarchy, and cross-source conflicts.
7. **Human-review package generator:** creates a review package and pending decision template for each college. No decision fields are prefilled.
8. **Import-preparation gate and importer orchestrator:** after separate human approval, creates per-campus importer data/manifest, runs per-campus dry-runs, and only later invokes per-campus apply after explicit authorization.

### B. Per-college isolation and output layout

Create a new, run-versioned directory for each batch. Never write into the existing research, BMSCE, or Sir MVIT paths. Example layout:

```text
data/research_batches/<batch_id>/
  batch_manifest.json
  batch_report.json
  batch_report.md
  colleges/
    <college_key>__directory_<id>__campus_<id>/
      identity_review.json
      source_registry.json
      source_cache/
      extraction_observations.jsonl
      candidates.json
      human_review_package.md
      quality_report.json
      checkpoints.json
```

The batch manifest stores all 24 entries and run-level configuration; each college directory stores only that institution's sources, candidate observations, review state, and reports. The combined report links to college outputs and summarizes status/counts without merging candidate identities. Append new run directories or create an explicit new `batch_id`; never overwrite previous runs. Use content-addressed source files and checksums to avoid redundant downloads.

### C. Batch and college state machines

Track workflow state separately from candidate `review_status`. Suggested per-college workflow states: `queued`, `identity_blocked`, `source_discovery`, `source_partial`, `extraction_partial`, `candidate_validation`, `needs_human_review`, `reviewed`, `import_blocked`, `stage_ready`, `dry_run_passed`, `apply_pending_approval`, `applied`, `apply_partial`, `failed_retryable`, and `failed_terminal`. These labels must not be stored as infrastructure verification status.

Checkpoint after each college, source document, and extraction unit. Resume only when the input snapshot hash, source content hash, extractor/normalizer versions, and configuration match the checkpoint. If any differ, invalidate the affected downstream artifact and reprocess that unit; retain old run outputs for audit. Reuse cached successful source fetches and completed college work, but revalidate candidates when validators or schemas change.

## 3. Correct campus identity before infrastructure

For each of the 24 directory entries:

1. Preserve the existing `college_directory.id`, `college_directory.campus_id`, and campus record as the starting cross-reference. Never replace either ID with the other.
2. If the linked campus is already verified, use that only as an institution/location starting claim; confirm that it names the intended Bengaluru location, not merely the institution. The current two verified campuses are identity-only and still require infrastructure evidence.
3. If unverified, collect official institution name, Bengaluru address/site location, and evidence linking the exact official domain to the institution. Institutions with multiple campuses require a campus-specific choice and address/location evidence.
4. Query for same-name/alias/nearby campus records and candidate duplicates, but never merge, rename, or choose a campus automatically. Preserve unresolved candidates and ask an authorized human to confirm the correct campus.
5. Do not attach infrastructure records or generate importer `campus_id` parents until this decision is recorded and any required campus identity review has been approved. The pipeline does not update MongoDB identity fields.

Wikidata, OpenStreetMap, search indexes, and third-party directories may suggest names or official domains for discovery. Treat them as leads only. An official-domain URL is not proof that a page is current, accurate, or about the selected campus.

## 4. Official source discovery and extraction

The current extractor does not perform source discovery. Its batch entry point
therefore accepts an explicit `discovery_outcomes` mapping keyed by directory
ID. Omitted entries mean `not_started`; supplied `completed` outcomes require a
reason and are classified from the registry as `completed_with_sources` or
`completed_with_zero_sources`. `blocked` and `failed` outcomes also require a
reason. This is a caller attestation that discovery work finished or stopped,
not an automated discovery algorithm or a claim that no evidence exists.

Extraction has its own status: `not_started`, `blocked`, `no_sources_registered`,
`completed_successfully`, `partially_completed`, or `failed`. A zero-source
result is never successful extraction. Empty or incomplete discovery does not
establish that infrastructure is absent. Summary reports use SHA-256-versioned
filenames and extraction attempts use immutable attempt-numbered artifact files;
retries preserve earlier reports and evidence.

### Discovery sequence

- Start with an existing `official_source_url` only when present; preserve its current record status.
- Inspect official institution pages that identify campuses, contact/address, disclosures, facilities, departments, tenders, reports, and annual/mandatory reports. Follow links within the official domain and record every redirect and final URL.
- Where the source link is unavailable, use institution-specific search and secondary directories only to locate possible official domains. Confirm the domain through cross-links from the institution's official pages or documents before treating it as an official source.
- Add regulator or government documents as primary sources only for the fact they explicitly establish. Do not use third-party listings or map inference as official infrastructure confirmation.
- Keep source discovery reproducible: query, timestamp, source registry entry, why it was retained/rejected, and the official-domain verification evidence.

### Fetching and resilience

Use a bounded asynchronous queue (initially 2–4 college workers, with per-host concurrency 1). Follow robots policy and site terms; send a descriptive user agent. Apply per-host delays, `Retry-After`, exponential backoff with jitter for 429/5xx/timeouts, finite retry limits, and a host circuit breaker. Do not retry permanent 4xx responses indefinitely. Save partial completion and exact failure reasons.

Protect the fetcher against unsafe URLs: HTTPS by default; restrict redirects and resolved addresses to public web hosts; block localhost, private/link-local IPs, file schemes, credentials in URLs, and unsupported content; enforce response-size, timeout, and content-type limits. Do not execute downloaded content or follow embedded instructions.

### Extraction

- HTML: retain page title, canonical/final URL, headings, table captions/headers, row/cell text, and nearby explanatory text.
- Text PDFs: extract page-by-page and preserve PDF page numbers, headings, table row context, and document date/version.
- Scanned PDFs: use OCR only as a fallback. Store OCR confidence and page/image reference; low-confidence or garbled values stay `Needs Review` or `Source Conflict`.
- Extract candidate observations for buildings/blocks, floors, classrooms/rooms, laboratories, equipment/assets, facilities, and utilities. Convert only values actually stated in the source; do not infer floor numbers from room codes, building aliases from similar names, quantities from aggregate counts, or parent chains from a department label.
- Use constrained extraction to propose structured data, with null/unknown for absent facts and exact evidence span/page for every claim. Deterministic validation checks the output. Model confidence is triage metadata, never review approval.
- Store both raw source wording and any normalized value. Never discard a conflicting source observation when another source disagrees.

### Provenance envelope

Every extracted observation should retain: `batch_id`, directory ID, campus ID reference (not an approved parent until identity resolves), file-local `candidate_ref`, record type, raw wording, proposed normalized value, source URL and final URL, source class, section/page/table row, concise evidence description, retrieved-at UTC timestamp, source publication date if present, content SHA-256, extractor and schema versions, extraction confidence/limitations, parent claim with evidence or explicit unresolved value, review status, and conflict/duplicate links. Keep source-level evidence objects compatible with the established candidate convention.

## 5. Validation, duplicates, conflicts, and reports

### Automated validation

- Validate required keys/types, HTTPS source URLs, evidence locators, timestamps, and allowed review statuses. Do not allow `Verified` to be emitted by extraction.
- Check each parent claim against evidence; label it `explicit`, `partial`, or `unresolved`. Only source-supported descriptive relationships are stored. Application IDs remain absent until separately resolved.
- Detect exact duplicate candidate references and likely duplicate observations with conservative fingerprints: record type + source-stated identifier/name + explicit parent label + normalized source span. A fingerprint raises a review flag; it does not silently discard one observation.
- Detect conflicts by preserving separate claims with their source, date, unit, scope, and wording. Compare totals only when source periods and counting rules match. Flag name variants, room-code punctuation/spacing variants, repeated codes, alias hypotheses, and cross-campus parent possibilities.
- Classify software separately from physical equipment. Keep grouped configurations, aggregate counts, and utilities at source granularity; do not expand them into asset rows.
- Check existing MongoDB records read-only for duplicate risk only after campus identity mapping; include demo/admin/verified classifications and parent chains in the report. Existing records are never changed by this stage.

### Per-college quality report

Report source discovery coverage, official-domain confirmation state, source fetch success/failure, PDF/OCR coverage, candidate totals by type/status, evidence completeness, parent-resolution rate, duplicate flags, conflict count, stale/undated source count, unsupported/incomplete observations, extraction warnings, and human decisions still needed. Quality scores support prioritization only; they cannot promote status.

### Combined batch report

Summarize all 24 entries, current directory/campus IDs and identity gates, workflow state, source/candidate counts, per-college success/partial/blocked reason, human-review progress, and downstream import readiness. Link each result to its isolated per-college report. Separate “no evidence found” from “source inaccessible” and “extraction failed.” Partial college work is visible, never counted as successful completion.

## 6. Human approval and importer staging

1. Generate one review package per college containing evidence tables and explicit unresolved questions. Provide choices `Approve for import preparation`, `Reject`, `Needs clarification`, and `Parent relationship unresolved`; none is preselected or automatically assigned.
2. Require a real authorized reviewer to record identity/role, authority, review timestamp with timezone, evidence checked, method, decision, substantive notes, and any resolved parent evidence. Preserve the audit trail and allow re-review if the source or record changes.
3. Keep candidate `review_status` distinct from importer `verification_status`. No source crawler, LLM, URL, or heuristic can mark a candidate Verified or approve a manifest.
4. Exclude rejected, unresolved, incomplete, or non-infrastructure observations from importer staging. Approved research candidates are not automatically stageable: required importer fields and every parent must resolve to existing verified records or separately reviewed parent rows.
5. Create one importer JSON/CSV file and matching review manifest per `campus_id`. Never create a 24-campus mixed file. Keep file hashes and review-to-record matching in the batch manifest.
6. Preserve importer checks: exact source URL match, verified claim plus separate approved manifest, reviewer independence/identity/time/note, campus identity checks, source URL HTTPS, parent-chain validation, existing record conflict checks, and required unique-index gate. Do not bypass or weaken the importer.

The current BMSCE and Sir MVIT research candidate files are not importer input. Their current candidate structures do not supply verified building/floor/room/equipment parent IDs, and their review status is not importer approval. Any adapter output must be reviewed independently; the originals remain unchanged.

## 7. Controlled 24-campus import orchestration (future, separately approved)

The coordinator can control many one-campus importer runs without changing the importer:

- **Global prepare barrier:** require identity and human-review gates for every record selected for import. Validate that every input/manifest pair belongs to exactly one `campus_id`; validate all 24 JSON/CSV+manifest pairs offline before invoking any apply.
- **Per-campus dry-run:** spawn the existing `.venv` Python CLI once per college with `--college-id <campus_id> --dry-run`, isolated input, manifest, report path, environment, and timeout. Do not use `app.py`. Check index readiness through the CLI's read-only index inspection.
- **Dry-run gate:** retain every report. Failed validation or missing indexes blocks that campus. No index creation or document writes occur in dry-run. Resolve failures and rerun the same reviewed inputs.
- **Apply approval:** batch design does not authorize apply. Obtain explicit approval for a specific reviewed batch/run, input hashes, manifest hashes, college list, and apply command after all required dry-runs pass.
- **Serialized apply:** after approval, invoke `--apply` separately and sequentially for each campus. Record exact command, campus ID, hashes, process status, and importer report. Do not parallelize writes across colleges in the first release.
- **Failure and resume:** the existing importer may partially insert within a campus if a runtime write fails. Mark that campus `apply_partial`, halt later apply runs by default, inspect its report/records, and recover with the exact same reviewed files only after confirming partial state. Unique identities let a rerun skip existing records; there is no batch-wide rollback. Resume other campuses only under the approved recovery plan.
- **No update/delete semantics:** current importer inserts/skips existing infrastructure and does not update or delete records. Keep that behavior. Conflicts with existing records must be escalated, not auto-merged or overwritten.

### Command shape (future, example only)

```powershell
.\.venv\Scripts\python.exe -m scripts.import_infrastructure `
  --input data\research_batches\<batch_id>\colleges\<college_key>\import.json `
  --review-manifest data\research_batches\<batch_id>\colleges\<college_key>\review_manifest.json `
  --college-id <campus_id> --dry-run --report data\research_batches\<batch_id>\colleges\<college_key>\dry_run_report.json
```

For later apply only after separate approval, replace `--dry-run` with `--apply`. This plan does not authorize running either command.

## 8. Reusable code and new components

### Reuse

- `college_directory.py`: Wikidata lookup can suggest names and official-site URLs, but it is a secondary discovery aid and not verification.
- `services/bengaluru_colleges.py`: 24-name catalog and category constants are reusable as a static comparison list only. **Do not call** `ensure_bengaluru_college_directory()` from the pipeline: it inserts/updates and can archive records.
- Existing BMSCE and Sir MVIT research/candidate files: evidence conventions and review labels; read-only templates, not mutable output targets.
- `services/infrastructure_importer.py`, `scripts/import_infrastructure.py`, `docs/infrastructure-import.md`: reuse unchanged for a future approved single-campus staging/dry-run/apply.
- Existing unique indexes and importer duplicate/relationship checks: rely on them; do not add a batch bypass.
- `.venv` and existing test patterns: use the project environment for future workers and importer child processes.

### New components

1. A read-only directory snapshot service with explicit campus-identity gate.
2. A source discovery registry, safe HTTP fetch queue, document cache, and retry/checkpoint journal.
3. HTML/PDF/OCR extractor adapters with evidence spans, source hashes, and version tracking.
4. A common candidate envelope and lossless adapters for BMSCE/Sir MVIT schema differences.
5. Candidate validation, duplicate/conflict analysis, per-college quality reports, and combined batch report generator.
6. Human review package/decision workflow that emits no approvals itself.
7. An import-preparation validator and coordinator that writes one input/manifest pair per campus, enforces preflight barriers, and invokes the existing CLI as a child process only after approval.

## 9. Risks and limits

- **Campus ambiguity:** a directory institution can have multiple Bengaluru campuses; same-name proximity is not identity evidence. This is the first major human gate.
- **Source quality:** websites change, PDFs may be scanned or outdated, reports conflict, and tables may be mislabeled or incomplete. Automation can extract claims but cannot determine as-built truth.
- **False relationships/duplicates:** name/code normalization can merge distinct entities. Preserve variants and flag for human resolution.
- **Automated provenance:** a URL and extracted text can be mismatched or stale; immutable source hashes and human page checks are essential.
- **Operational reliability:** 24 sites may rate-limit, block bots, move PDFs, or fail intermittently. Partial runs and resume must be normal states.
- **Security:** downloaded docs and URLs are untrusted input; enforce SSRF/redirect/size controls and never execute files.
- **Import limitations:** current collections are not a general graph store; importer requires resolved integer parent IDs and granular records. Research observations that do not fit the existing schema remain research-only.
- **Non-atomic apply:** the existing importer is sequential and standalone MongoDB is not transactional. Global batch apply can partially complete across multiple campuses.
- **Identity/startup side effects:** importing `app.py` or calling DB initialization can mutate indexes and records; workers must be isolated from app startup.
- **Review capacity:** all 24 colleges may produce hundreds/thousands of observations; human approval must be prioritized without converting quality scores into status.

## 10. Recommended implementation order

1. **Inventory/snapshot module:** read-only 24-entry directory, campus link/status, and existing record baseline; tests assert no Mongo write APIs are called.
2. **Batch manifest/state engine:** immutable IDs, per-college output isolation, hashes, checkpoints, retryable/terminal status, and resume tests.
3. **Source registry and fetcher:** domain verification workflow, robots/rate-limit handling, safe URL controls, retries, cache, and mocked network tests.
4. **HTML/PDF extractors:** page/table evidence, OCR fallback with confidence gate, source timestamp/hash, and fixture tests.
5. **Canonical candidate envelope/adapters:** lossless BMSCE/Sir MVIT reads, allowed statuses, unsupported values stay null/unresolved, no source files rewritten.
6. **Quality/conflict reports and review package:** per-college plus combined reports; validate decisions are blank until a human records them.
7. **Import preparation gate:** per-campus JSON/CSV + manifest generation only from completed human decisions; no importer calls yet.
8. **Dry-run orchestrator:** child-process only, each campus ID isolated, index readiness collected read-only, failures checkpointed.
9. **Apply orchestration:** implement only under separate approval; explicit batch approval, sequential campus runs, halt/recovery for partial writes, immutable audit logs.

### Acceptance criteria before first source batch

- Test all 24 directory entries can be snapshotted with IDs and link status without `init_db`, index calls, or writes.
- Test campus ambiguity blocks source association and import staging.
- Test source retries, rate limits, inaccessible files, OCR confidence, resume, and per-college failure isolation.
- Test no candidate can become Verified or manifest-approved from extraction output.
- Test BMSCE/Sir MVIT originals remain byte-for-byte unchanged and adapters preserve all evidence/status/conflict fields.
- Test cross-college refs/parents cannot enter another campus package; mixed-campus importer input remains rejected.
- Test all 24 dry-run reports can be reconciled to per-college and combined reports without any document/index mutation.
- Apply tests use mocked/in-memory storage; no live apply test without a separate explicit authorization.

## Design boundary

This document records the original design boundary and the implementation status is tracked separately in [`step24_quarantine_only.md`](step24_quarantine_only.md). The 24-college and campus snapshot above was read-only. No MongoDB records or indexes were changed, the importer was not run, and no candidate was approved or verified.
