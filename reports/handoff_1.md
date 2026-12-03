# Prompt 1 handoff

**Status: PASS**

## Checkpoint and scope

- Local branch: prompt1-audit
- Checkpoint before report changes: a5d87dc (chore: checkpoint before prompt 1 audit)
- Remote origin: https://github.com/Jayanth-u917/digital_twin_campus_test.git
- No push was made. The remote main branch currently contains only its README; the local application files were preserved and checkpointed.
- MongoDB snapshot was read-only. No database writes or app-init/seed code were run.
- Prompt 1 changed no application code. Tests were not run because this step made no application changes.

## Changes approved for Step 2

Only the following additive, backward-compatible storage support is approved:

1. **Rooms:** name and capacity already exist and must be reused unchanged. Existing room_type also remains unchanged. Add an optional normalized type field with values classroom, lab, seminar_hall, study_room, or other. Do not rewrite room_type or infer a new type for old documents without source-backed review.
2. **Equipment:** equipment_type already exists and must be reused unchanged. Add optional quantity. Existing records without a sourced quantity remain valid and must not receive a fabricated value.
3. **Infrastructure provenance:** add optional sources array entries containing url, fetched_at, and evidence, plus optional confidence, on existing building, floor, room, and equipment documents. Retain existing source, data_source, and verification_status fields and values.
4. **Migration and indexes:** Step 2 may add an idempotent additive migration with --dry-run. It must not overwrite, rename, delete, require new fields on legacy documents, add collections/statuses, or add unique indexes. Report duplicates for human review; any needed new index must be non-unique.
5. **API and verification:** keep all existing API response fields and shapes; return new values only as optional extras. Add tests for these new optional fields, migration behavior, and compatibility while leaving existing tests unchanged.

The existing discovery-to-import flow, routes, screens, collection names, current field types, and statuses are not approved for change.

## Baseline numbers

Snapshot: [baseline_snapshot.json](baseline_snapshot.json), captured read-only from smart_campus on 2026-12-03.

- 35 collections; 634,027 total documents.
- 75 campuses and 24 college_directory records.
- All 24 directory campus_id values resolve to a campus record. The linked campuses.id is the infrastructure campus_id; directory IDs are not interchangeable.
- Infrastructure collections: 115 buildings, 42 floors, 281 rooms, 270 equipment.
- data_sources: 0 documents.
- sensors: 2,770 documents.
- sensor_readings: 624,110 documents.
- No duplicate groups were found for the checked infrastructure natural keys, and no dangling populated infrastructure parent references were found.
- 270 rooms and 200 equipment documents lack a direct campus_id; populated parent links resolve. Campus 6 contains both simulated_demo and admin_registered buildings, with their existing classifications/statuses.
- Existing requested fields already present: rooms.name, rooms.room_type, rooms.capacity, equipment.equipment_type. Missing requested storage: normalized room type field, equipment.quantity, sources[], confidence, and entity-level evidence.

## Step 1 files

- [audit_report.md](audit_report.md) contains the workflow, API/UI/config inventory, entity fields, college mapping, baseline, and findings.
- [baseline_snapshot.json](baseline_snapshot.json) contains per-collection and per-campus_id counts.

