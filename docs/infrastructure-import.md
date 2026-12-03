# Source reviewed infrastructure importer

`services.infrastructure_importer` imports into the existing MongoDB `buildings`, `floors`, `rooms`, and `equipment` collections. It does not run from Flask startup or change the UI/authentication. The CLI defaults to read-only dry-run mode and never updates or deletes records.

## College and parent IDs

`campus_id` and `--college-id` mean the existing integer `campuses.id`. They do not mean the `college_directory.id`. Each run accepts records for only one campus, and every record carries its `campus_id`. The campus must already have `verification_status: "Verified"` and an HTTPS `official_source_url`; the importer never changes campus status. Building, floor, and room parents must themselves be Verified, source-backed records with consistent `campus_id`, `building_id`, and `floor_id` relationships.

Rows are processed in hierarchy order (building, floor, room, equipment), regardless of input order. `ref` is unique per `record_type` within a file; children use `building_ref`, `floor_ref`, and `room_ref`. Existing parents can instead use integer `building_id`, `floor_id`, and `room_id` fields. Cross-campus or cross-parent references fail validation.

## Source review: claim versus review

The infrastructure file's `verification_status: "Verified"` and its URL are **input claims**. Neither a Verified label nor an HTTPS URL is treated as proof. Each record must also have a matching entry in a separate, manually curated JSON review manifest. The manifest must approve the exact `record_type`, `ref`, and `source_url`, identify the reviewer and review time, explicitly attest `reviewer_independent: true`, give a review note, and state `verification_method` as `official_documentation` or `campus_verified`.

The importer writes `verification_status: "Verified"` only after that manifest check and stores `provenance_status: "review_manifest_approved"` plus the review metadata. This is an auditable review attestation; the program does not fetch or independently authenticate the source, reviewer, or manifest signature. The independent-review boolean is itself an attestation, not cryptographic proof. A person must perform and own that review. Generated demo/simulated labels are rejected.

Review manifest example:

```json
{
  "records": [
    {
      "record_type": "building", "ref": "main", "source_url": "https://college.example.edu/campus/facilities",
      "review_status": "approved", "verification_method": "official_documentation",
      "reviewed_by": "reviewer@example.org", "reviewer_independent": true,
      "reviewed_at": "2026-11-28T10:00:00+00:00",
      "review_note": "Building name checked against the cited official campus facilities page."
    }
  ]
}
```

## Infrastructure input

Use a JSON array (or `{ "records": [...] }`) or a CSV with one record per row. Both formats use the same field names and numeric validation. A record requires `record_type`, `ref`, `campus_id`, `verification_status`, and `source_url`; a matching approved manifest entry is also mandatory.

- Building: `name`, `category`.
- Floor: `building_ref` or `building_id`, `floor_number`, `name`.
- Room: building and floor reference/ID, `room_number`, `name`, `room_type`; `capacity` and `department` are optional.
- Equipment: building, floor, and room reference/ID, `name`, `equipment_type`, and positive `quantity`. `source_record_id` is optional and preferred when the source assigns a stable equipment record identifier.

The importer writes application fields (`campus_id`, `building_id`, `floor_id`, `room_id`, `name_key`, and existing collection names) and provenance fields. It adds `room_number`/`room_number_key`, `department`, and `quantity` where needed for the requested infrastructure data. Imported equipment also receives a deterministic `device_id`, `status: "Not connected"`, and `maintenance_status: "Not assessed"`.

Example infrastructure JSON:

```json
{
  "records": [
    {
      "record_type": "building", "ref": "main", "campus_id": 123,
      "name": "Academic Block", "category": "Academic",
      "verification_status": "Verified", "source_url": "https://college.example.edu/campus/facilities"
    },
    {
      "record_type": "floor", "ref": "ground", "campus_id": 123,
      "building_ref": "main", "floor_number": 0, "name": "Ground Floor",
      "verification_status": "Verified", "source_url": "https://college.example.edu/campus/building-plan.pdf"
    },
    {
      "record_type": "room", "ref": "lab101", "campus_id": 123,
      "building_ref": "main", "floor_ref": "ground", "room_number": "LAB-101",
      "name": "Physics Laboratory", "room_type": "Laboratory", "department": "Physics", "capacity": 30,
      "verification_status": "Verified", "source_url": "https://college.example.edu/physics/facilities"
    },
    {
      "record_type": "equipment", "ref": "microscopes", "campus_id": 123,
      "building_ref": "main", "floor_ref": "ground", "room_ref": "lab101",
      "name": "Optical Microscope", "equipment_type": "Microscope", "quantity": 4,
      "verification_status": "Verified", "source_url": "https://college.example.edu/physics/lab-inventory"
    }
  ]
}
```

## Duplicate and concurrency protection

Buildings use the app's building plus normalized `name_key`; floors use building plus floor number. Rooms use building plus normalized `room_number_key`, while also respecting the app's existing building plus `name_key` uniqueness: an existing room number is skipped, but a same-name/different-number conflict fails instead of silently skipping. Two new rooms cannot use the same name in one building because that remains the app's existing convention.

Equipment uses a deterministic `import_key` unique index. Its identity is a provided `source_record_id` scoped to campus/source URL; separate source IDs can represent separate same-name units. Without one, identity is campus/building/floor/room plus normalized name and type, and quantity is an attribute of that aggregate record. If a natural-key match conflicts with legacy equipment that has or lacks a source ID, the importer reports an ambiguity rather than silently skipping it.

The existing room index `infrastructure_import_room_number_unique` is on `(building_id, room_number)` and is retained unchanged. The importer key is separately named `infrastructure_import_room_number_key_unique`, on `(building_id, room_number_key)`, with a partial filter for string keys. Equipment's `infrastructure_import_identity_unique` is on `import_key`, also partial for string keys. The declarations live in `database._indexes()`. Apply mode checks for the app's building/floor/room indexes plus both importer indexes; the former room index alone does not satisfy that check. Provision new indexes through the deployment's approved migration procedure; the CLI does not create indexes, especially during a dry run.

After separate approval, the room-index migration can be checked and applied in `mongosh` against `smart_campus` with:

```javascript
db.rooms.aggregate([
  { $match: { room_number_key: { $type: "string" } } },
  { $group: {
    _id: { building_id: "$building_id", room_number_key: "$room_number_key" },
    ids: { $push: "$id" },
    count: { $sum: 1 }
  } },
  { $match: { count: { $gt: 1 } } }
]).toArray()

db.rooms.createIndex(
  { building_id: 1, room_number_key: 1 },
  {
    name: "infrastructure_import_room_number_key_unique",
    unique: true,
    partialFilterExpression: { room_number_key: { $type: "string" } }
  }
)
```

The duplicate query must return an empty array before the create command. The migration creates a distinct index and leaves `infrastructure_import_room_number_unique` in place.

## Apply safety and recovery

The configured local MongoDB deployment was inspected as a standalone server (`hello` returned no replica-set name), so multi-document transactions are unavailable. Apply mode is therefore **not all-or-nothing**:

1. It preflights the complete file before the first insert. Validation errors abort before writes.
2. It inserts sequentially and stops at the first runtime failure.
3. The report records whether the run completed or may be partial/ambiguous.
4. After a partial/ambiguous failure, inspect the affected collections and report, then rerun the exact same reviewed input. Existing identities are skipped; unique indexes protect against concurrent importer duplicates, including equipment.

The unique equipment index does not serialize a simultaneous manual equipment registration through the existing UI, which does not set `import_key`. Avoid overlapping a manual registration with an apply for the same room/equipment identity. No importer can determine whether an unacknowledged network write committed; the report explicitly marks that state ambiguous.

## Commands

Read-only JSON dry run (replace the sample paths with prepared files):

```powershell
.\.venv\Scripts\python.exe -m scripts.import_infrastructure --input data\bmsce.json --review-manifest data\bmsce-source-reviews.json --college-id 6 --dry-run
```

CSV dry run:

```powershell
.\.venv\Scripts\python.exe -m scripts.import_infrastructure --input data\bmsce.csv --review-manifest data\bmsce-source-reviews.json --college-id 6 --dry-run
```

Optionally save the JSON report:

```powershell
.\.venv\Scripts\python.exe -m scripts.import_infrastructure --input data\bmsce.json --review-manifest data\bmsce-source-reviews.json --college-id 6 --dry-run --report reports\bmsce-dry-run.json
```

The CLI uses the project's `MONGODB_URI` and `MONGODB_DB` environment variables, or `database.py` defaults. Campus ID 6 (`B.M.S. College of Engineering`) is currently `Verified` for institution identity only and has an HTTPS `official_source_url`; this does not verify any building, floor, room, or equipment record. The importer checks the campus identity prerequisite but still requires individually source-backed infrastructure records and an approved independent review-manifest entry for every record. Do not use `--apply` before separate explicit approval.
