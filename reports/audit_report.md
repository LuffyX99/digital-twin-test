# Prompt 1 infrastructure audit

**Audit date:** 2026-12-03  
**Database:** smart_campus  
**Scope:** Read-only code and MongoDB audit for the existing infrastructure import flow.  
**Snapshot:** [baseline_snapshot.json](baseline_snapshot.json)

## Summary

The repository already contains an end-to-end research and import workflow, including source discovery, source collection, candidate normalization, validation, human review, dry-run, and a campus-scoped Admin apply route. The normalizer and importer already support most infrastructure facts in the request. The material storage gaps found are a separate normalized room type field, equipment quantity in existing records, and source-array/confidence fields on stored infrastructure documents.

All 24 college_directory records have a campus_id that resolves to a document in campuses. The correct infrastructure scope is the linked campuses.id; it is not the directory record id. No link in the 24-record directory set was unresolved or pointed to a nonexistent campus.

The database contains 634,027 documents across 35 existing collections. No database writes were performed. Full collection counts, counts grouped by campus_id, and missing/null campus_id counts are in baseline_snapshot.json.

## Current workflow and boundaries

1. **Discovery:** The Admin route POST /api/admin/infrastructure-import/batches/<batch_id>/colleges/<directory_id>/discover calls the college search service for Wikidata discovery leads, then stores a versioned discovery artifact in the batch workspace. Wikidata results are leads, not official evidence. Discovery does not write infrastructure into MongoDB. The Flask application itself calls database.init_db() and ensure_bengaluru_college_directory() at startup; a standalone discovery worker must not import or start app.py because those paths can create indexes, seed demo data, and update MongoDB.
2. **Source registration and review:** SourceRegistry stores per-batch source metadata and artifacts in the research workspace. An Admin must review campus identity and source-domain ownership before collection is enabled. The SafeFetcher restricts collection to approved HTTPS domains and stores cached source material and retrieval metadata. Source-domain review and later import bookkeeping can create data_sources records; these are gated Admin actions, not discovery writes.
3. **Extraction and normalization:** BatchContentExtractor extracts HTML and PDF text/tables while retaining source hashes, URLs, and locators. InfrastructureCandidateNormalizer adapts supported legacy BMSCE and Sir MVIT candidate formats and extraction artifacts into versioned candidate files. It does not assign MongoDB parent relationships from inference. Current legacy files remain in data/candidates and are not rewritten.
4. **Validation:** Candidate schema validation checks candidate shape and provenance. Importer preflight checks source URLs and the independent review manifest, approved official-domain review, campus identity, existing campus/building/floor/room relationships, classifications, conflicts, and import keys. It requires the campus id from campuses.
5. **Human review gate:** Campus identity, source domain, and candidate decisions are stored as separate batch review artifacts. The importer package is assembled only from current approved candidate decisions and unchanged source evidence. Review states are not infrastructure verification statuses.
6. **Importer:** The dry-run is read-only. The Admin apply API requires a successful dry-run for the exact package hash and a typed campus-scoped confirmation. InfrastructureImporter inserts records; it does not update or delete existing infrastructure. Standalone CLI apply remains blocked in the current Step 24 quarantine-only mode. MongoDB standalone apply is sequential and does not provide a multi-document transaction.

The established flow remains Discovery -> Normalizer -> Validation -> Human Review Gate -> Importer -> MongoDB. No workflow or architecture change is recommended.

## Relevant API endpoints

**Research and import**

- GET /api/admin/infrastructure-import/colleges
- POST /api/admin/infrastructure-import/batches
- GET /api/admin/infrastructure-import/batches/<batch_id>
- POST /api/admin/infrastructure-import/batches/<batch_id>/colleges/<directory_id>/discover
- POST /api/admin/infrastructure-import/batches/<batch_id>/colleges/<directory_id>/identity-review
- POST /api/admin/infrastructure-import/batches/<batch_id>/colleges/<directory_id>/sources
- POST /api/admin/infrastructure-import/batches/<batch_id>/colleges/<directory_id>/sources/<source_id>/review
- POST /api/admin/infrastructure-import/batches/<batch_id>/colleges/<directory_id>/sources/<source_id>/collect
- POST /api/admin/infrastructure-import/batches/<batch_id>/normalize
- GET /api/admin/infrastructure-import/batches/<batch_id>/colleges/<directory_id>/candidates
- POST /api/admin/infrastructure-import/batches/<batch_id>/colleges/<directory_id>/candidates/<candidate_ref>/review
- POST /api/admin/infrastructure-import/batches/<batch_id>/colleges/<directory_id>/dry-run
- POST /api/admin/infrastructure-import/batches/<batch_id>/colleges/<directory_id>/apply

**Related directory and infrastructure APIs**

- GET /api/directory/bengaluru-colleges and GET /api/directory/bengaluru-colleges/map
- GET /api/campuses and GET /api/campuses/<campus_id>/buildings
- GET /api/admin/campuses/<campus_id>/infrastructure
- POST /api/admin/campuses/<campus_id>/buildings and /facilities
- POST /api/admin/buildings/<building_id>/floors, /rooms, and /equipment
- PUT and DELETE routes for registered buildings, floors, rooms, and equipment

The existing infrastructure response serializers are explicit. Any later fields should be appended as optional extras without removing or reshaping existing response members.

## UI, code, and configuration

- Admin research/import page: /admin/infrastructure-import renders templates/admin_infrastructure_import.html and uses static/js/admin-infrastructure-import.js plus the infrastructure-import CSS files.
- Related screens include the college directory, Bengaluru map, campus map, campus detail, building detail, classroom list, and Admin management pages. Their templates are under templates/; client scripts are under static/js/.
- Pipeline implementation is in services/source_registry.py, services/batch_content_extractor.py, services/infrastructure_candidate_format.py, services/infrastructure_import_workflow.py, and services/infrastructure_importer.py. The standalone importer entry point is scripts/import_infrastructure.py.
- MongoDB connection configuration is MONGODB_URI and MONGODB_DB (default smart_campus) in database.py. docker-compose.yml configures local MongoDB. config/sensor-rules.json is sensor configuration, not import schema configuration. There is no separate import-schema configuration file.

## Baseline counts

| Collection | Documents |
|---|---:|
| campuses | 75 |
| college_directory | 24 |
| buildings | 115 |
| floors | 42 |
| rooms | 281 |
| equipment | 270 |
| data_sources | 0 |
| sensors | 2,770 |
| sensor_readings | 624,110 |

The complete 35-collection count and per-campus_id breakdown is in baseline_snapshot.json.

### Directory to campus mapping

Every campus_id below resolved to an existing campuses record. Names are from the current college_directory records. IDs must remain distinct: the left ID is the directory id and the right ID is campuses.id.

| Directory ID | College | Resolved campus_id |
|---:|---|---:|
| 1 | Sir M. Visvesvaraya Institute of Technology (Sir MVIT) | 11 |
| 2 | R.V. College of Engineering | 5 |
| 3 | B.M.S. College of Engineering | 6 |
| 4 | Ramaiah Institute of Technology | 59 |
| 5 | PES University | 60 |
| 6 | Bangalore Institute of Technology | 61 |
| 7 | Dayananda Sagar College of Engineering | 62 |
| 8 | Nitte Meenakshi Institute of Technology | 9 |
| 9 | Cambridge Institute of Technology | 63 |
| 10 | MVJ College of Engineering | 64 |
| 11 | New Horizon College of Engineering | 65 |
| 12 | CMR Institute of Technology | 66 |
| 13 | Dr. Ambedkar Institute of Technology | 67 |
| 14 | IIIT Bangalore | 68 |
| 15 | Christ University | 69 |
| 16 | Jain University | 45 |
| 17 | Bangalore University | 70 |
| 18 | St. Joseph's University | 71 |
| 19 | Mount Carmel College | 46 |
| 20 | NMKRV College for Women | 72 |
| 21 | Vijaya College | 73 |
| 22 | National College | 74 |
| 23 | MES College | 75 |
| 24 | Seshadripuram College | 51 |

## Existing entity fields

The lists below are the union of top-level fields actually present in the current documents. A field may be absent from individual documents. These are current persisted fields; candidate/review artifacts are separate.

- **college_directory:** address, campus_id, category, city, college_key, country, created_at, data_classification, directory_source, id, is_active, name, source, state, verification_status.
- **campuses:** address, archive_reason, archived_at, campus_area_acres, category, city, college_entity_id, college_id, college_key, contact_email, contact_phone, country, created_at, data_classification, data_source, demo_seed_key, established_year, id, is_active, latitude, live_sensor_count, location_source_url, longitude, name, official_source_url, osm_display_name, osm_id, osm_licence, osm_type, source, state, status, university, verification_status, website.
- **buildings:** campus_id, capacity, category, created_at, created_by, data_classification, data_source, demo_seed_key, floors, health_score, id, map_x, map_y, name, name_key, source, status, updated_at, verification_status.
- **floors:** building_id, campus_id, created_at, created_by, data_classification, data_source, demo_seed_key, floor_number, id, name, source, updated_at, verification_status.
- **rooms:** ac_on, building_id, campus_id, capacity, created_at, created_by, data_classification, data_source, demo_seed_key, floor_id, id, lights_on, name, name_key, occupancy, occupancy_source, occupancy_updated_at, room_type, source, updated_at, verification_status.
- **equipment:** age_years, building_id, campus_id, created_at, data_classification, data_source, demo_seed_key, device_id, equipment_type, floor_id, health_score, id, last_communication_at, maintenance_status, name, operating_hours, room_id, status, status_source, verification_status.
- **data_sources:** collection exists but currently has 0 documents. No collection is proposed.

## Required-fact checklist

| Fact | Exists now? | Finding |
|---|---|---|
| Building name | Yes | buildings.name exists on all 115 documents. |
| Floors | Yes | Existing floors collection; 42 records. |
| Classrooms | Yes, as room_type labels | Classroom is present in rooms.room_type; no separate classrooms collection. |
| Labs | Yes, as room_type labels | Computer Lab, Lab 1, and Project Lab appear in rooms.room_type. |
| Seminar halls | Yes, as room_type label | Seminar Room appears; there is no separate seminar-hall collection. |
| Study areas | Yes, as room_type label | Study Room appears; Library is a separate current label. |
| Normalized room type enum | No | room_type exists but preserves broader labels. A separate optional type field can carry classroom, lab, seminar_hall, study_room, or other. |
| Room name and capacity | Yes | Both fields exist on all 281 room documents. |
| Equipment/devices | Yes | equipment exists; sensors is the sensor/device registry. There is no devices collection. |
| Equipment type | Yes | equipment_type exists on all 270 equipment documents. |
| Equipment quantity | No | No equipment document currently has quantity. |
| Source | Partial | Existing entities use singular source and/or data_source; imported source URLs and evidence are kept in research artifacts. |
| sources[] with url/fetched_at/evidence | No | No current building, floor, room, or equipment document has sources. |
| confidence | No | No current infrastructure entity has confidence. |
| evidence on entity documents | No | Source wording, locators, hashes, and evidence descriptions are held in source/candidate/review artifacts, not as a shared entity field. |
| review_status on entity documents | No | review_status exists in review manifests/candidate artifacts; persisted entities use existing verification_status. Keep those concepts and status values separate. |

Current distinct rooms.room_type values are Classroom, Computer Lab, Control Room, Facilities Office, Lab 1, Lecture Hall, Library, Project Lab, Security Office, Seminar Room, and Study Room. They are existing observations; do not rewrite or map them without source-backed review.

## Problems found (not fixed)

- **Duplicates:** No duplicate building (campus_id, name), floor (building_id, floor_number), room (building_id, name), or equipment (building_id, name, equipment_type) groups were found in the current data. Existing unique indexes on registered name/import keys remain in database.py; do not alter them as part of an additive field change.
- **Orphans:** No missing parent was found among populated infrastructure links: buildings to campuses, floors to buildings, rooms to buildings/floors, or equipment to buildings/rooms. These checks compare IDs, not names.
- **Missing direct campus links:** 270/281 rooms and 200/270 equipment documents lack campus_id. Their populated building/room parents resolve, and no mismatched campus_id was found where the field is present. If later filled, use the validated parent campus_id only; never use a directory id.
- **Sparse room links:** 70/270 equipment records have room_id; the other 200 do not. These have building_id values and are not dangling room references, but they lack a room association.
- **Mixed classifications:** campus_id 6 has both 10 simulated_demo buildings and 10 admin_registered buildings. The simulated entries are marked Unverified; Admin Registered entries are not equivalent to Verified. Other demo data also exists at campus_id 58. Across the checked infrastructure records, no data_classification value marks infrastructure as real/verified; directory/campus identity verification does not verify its buildings or equipment.
- **Directory scope:** all 24 directory links resolve. Some infrastructure is attached to other valid campus IDs outside those 24 entries; this is not an orphan, but it should not be attributed to one of the 24 directory colleges without a verified relationship.

## Minimal additive-only change list for steps 2-5

1. **Step 2 — optional data support:** Keep existing room name, room_type, capacity and equipment_type fields unchanged. Add only an optional normalized room type field using the requested enum, and optional equipment quantity where absent. Add optional sources array entries (url, fetched_at, evidence) and optional confidence to the existing infrastructure entities. Keep existing singular source/data_source, verification_status, and all collection names. Do not invent values for legacy records; absent facts remain absent/null until supported.
2. **Step 3 — migration:** Add a separate idempotent migration command with --dry-run. Report planned changes and duplicates. Never overwrite existing values, rename fields, delete documents, or add collections/statuses. Add no unique index. If an index is needed, create a non-unique index first and report duplicate groups for human review.
3. **Step 4 — API compatibility:** Preserve every response's current shape and field meanings. Add optional extras only when present, and keep existing consumers valid when fields are absent.
4. **Step 5 — tests:** Add tests for optional room type, room name/capacity, equipment type/quantity, source provenance/confidence, unchanged legacy documents, dry-run read-only behavior, migration idempotence, duplicate reporting, campus_id resolution, and API backward compatibility. Keep all existing tests unchanged.

No change to workflow, architecture, routes, screens, collections, existing field names/types, or existing statuses is approved by this audit.

