# Common Infrastructure Candidate Format

**Schema:** `infrastructure_candidate_v1`  
**Adapter:** `college_candidate_adapters_v1.0.0`  
**Normalizer:** `candidate_normalizer_v1.0.0`

This is a research-observation format. It is not infrastructure importer input,
an approval manifest, or a verification record. The normalizer does not write to
MongoDB, infer application IDs, merge observations, or approve candidates.

## File structure

Each batch college has its own versioned `candidates_<input-digest>.json` under
that college's batch workspace. The top-level document records the schema,
adapter and normalizer versions, batch ID, college identity, normalization time,
candidate count, input digest, and candidate array. `directory_id` and
`campus_id_reference` remain separate fields.

Each candidate retains:

- Stable file/batch-local `candidate_ref`, canonical observation type, and exact
  source wording.
- `structured_observation`, including the complete original legacy row or the
  extraction table/section structure. Quantities and units are not converted.
- Provenance: source URL, source-registry ID and cached document SHA-256 when
  available, source section/page/HTML section, evidence description, extraction
  timestamp and extractor version. Legacy records did not carry source IDs or
  document hashes; those fields remain `null` rather than being fabricated.
- Source parent wording, when present, with `resolution: unconfirmed` and a
  `null` application parent ID.
- One of `Needs Review`, `Parent Relationship Unconfirmed`, `Source Conflict`,
  or `Candidate for Import`, plus uncertainty notes and duplicate warnings.
- `original_candidate_ref` and the full `original_source_record` for legacy
  adapters, preserving fields not promoted into the canonical envelope.

Candidate types distinguish building/location labels, building entities,
floor observations, room-code groups, rooms, laboratories/named spaces,
physical equipment, facilities, utilities, software listings, generic source
observations, and source conflicts. The adapters use label/group/observation
types when the source does not establish a distinct building or individual
room. Software is never represented as physical equipment.

## Adapters and batch interface

`LegacyCandidateAdapter.adapt_bmsce(...)` converts the grouped BMSCE format;
`adapt_sirmvit(...)` converts Sir MVIT's flat candidate list. The originals are
read-only. Their published source references and review statuses are retained.
The BMSCE and Sir MVIT batch bindings are directory/campus pairs 3/6 and 1/11.

Step 21 artifacts can be converted with
`extraction_artifact_to_candidates(artifact, college=..., batch_id=..., source_registry=...)`; the matching batch's active-source registry entry is required. Missing or quarantined source state fails closed, and quarantined extraction artifacts are skipped by batch normalization.
Extracted HTML text blocks and PDF pages remain generic source observations.
Only explicit Step 21 table labels can classify a table as a software or
equipment listing. No building, floor, room, or equipment parent is inferred.

`InfrastructureCandidateNormalizer(batch).run_batch(legacy_candidate_paths=...)`
processes the 24 manifest entries and writes isolated versioned candidate files
plus a SHA-256-versioned `candidate_batch_summary_<digest>.json`. Repeated
identical output reuses the same byte-identical report; changed output creates a
new report and never replaces an earlier summary. It records per-college checkpoints without
transitioning workflow states. Campus association remains blocked until the
manifest contains a matching human identity resolution; institution-level
observations can still be retained while blocked. A repeated input digest reuses
its output. Changed inputs produce a separate output version rather than
overwriting the earlier file.

## Review and duplicate rules

The allowed statuses are research classifications only. `Candidate for Import`
does not mean approved or verified. The validator rejects `Verified` and any
non-null application parent ID. Similar observations receive a warning with
their references; they remain separate records for human review. Source
conflicts stay as separate observations and retain their source evidence.
