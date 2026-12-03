# Step 2 Handoff

**Status: PASS**

## Scope and exact optional fields

Implemented only the additions approved in `handoff_1.md` for the existing infrastructure collections. Existing field names, types, status values, collections, routes, and workflow remain in place.

- `buildings`: `sources` (array of `{url, fetched_at, evidence}`), `confidence`
- `floors`: `sources` (array of `{url, fetched_at, evidence}`), `confidence`
- `rooms`: `type` (`classroom | lab | seminar_hall | study_room | other`), `sources` (array of `{url, fetched_at, evidence}`), `confidence`
- `equipment`: `quantity`, `sources` (array of `{url, fetched_at, evidence}`), `confidence`

Existing room `name`, `room_type`, and `capacity`, and equipment `equipment_type`, were already present and were retained. Values already present were not overwritten. Missing fields received empty arrays for `sources` and `null` for scalar optional fields. The migration uses only the existing `buildings`, `floors`, `rooms`, and `equipment` collections.

New optional API/import fields are passed through only when supplied. Reviewed source provenance is used to form source entries; absent source facts remain absent/null rather than being invented. The existing human review gate and statuses are unchanged.

## Initial migration dry-run output

Captured before applying the migration:

```json
{
  "mode": "dry_run",
  "collections": {
    "buildings": {"document_count": 115, "missing_fields": {"sources": 115, "confidence": 115}, "would_add_fields": 230, "duplicates": {"campus_id,name": []}},
    "floors": {"document_count": 42, "missing_fields": {"sources": 42, "confidence": 42}, "would_add_fields": 84, "duplicates": {"building_id,floor_number": []}},
    "rooms": {"document_count": 281, "missing_fields": {"type": 281, "sources": 281, "confidence": 281}, "would_add_fields": 843, "duplicates": {"building_id,name": []}},
    "equipment": {"document_count": 270, "missing_fields": {"quantity": 270, "sources": 270, "confidence": 270}, "would_add_fields": 810, "duplicates": {"building_id,name,equipment_type": []}}
  },
  "indexes": {
    "optional_room_type_non_unique": {"collection": "rooms", "keys": [["type", 1]], "unique": false, "state": "would_create"},
    "optional_equipment_quantity_non_unique": {"collection": "equipment", "keys": [["quantity", 1]], "unique": false, "state": "would_create"}
  }
}
```

The initial plan covered 1,967 missing field values. No duplicate groups were found. Duplicate checks are reported for human review and do not reject data.

## Migration results

Before touching MongoDB, a `mongodump` of `smart_campus` completed successfully. The migration added:

- buildings: `sources` 115, `confidence` 115
- floors: `sources` 42, `confidence` 42
- rooms: `type` 281, `sources` 281, `confidence` 281
- equipment: `quantity` 270, `sources` 270, `confidence` 270

It created two non-unique indexes: `rooms.type` (`optional_room_type_non_unique`) and `equipment.quantity` (`optional_equipment_quantity_non_unique`). No duplicate groups were reported. A second `--apply` run added zero fields and created zero indexes; all optional fields remained present. A post-migration, pre-final-test `mongodump` also completed successfully.

The final read-only `--dry-run` output was:

```json
{
  "mode": "dry_run",
  "collections": {
    "buildings": {"document_count": 115, "missing_fields": {"sources": 0, "confidence": 0}, "would_add_fields": 0, "duplicates": {"campus_id,name": []}},
    "floors": {"document_count": 42, "missing_fields": {"sources": 0, "confidence": 0}, "would_add_fields": 0, "duplicates": {"building_id,floor_number": []}},
    "rooms": {"document_count": 281, "missing_fields": {"type": 0, "sources": 0, "confidence": 0}, "would_add_fields": 0, "duplicates": {"building_id,name": []}},
    "equipment": {"document_count": 270, "missing_fields": {"quantity": 0, "sources": 0, "confidence": 0}, "would_add_fields": 0, "duplicates": {"building_id,name,equipment_type": []}}
  },
  "indexes": {
    "optional_room_type_non_unique": {"collection": "rooms", "keys": [["type", 1]], "unique": false, "state": "present"},
    "optional_equipment_quantity_non_unique": {"collection": "equipment", "keys": [["quantity", 1]], "unique": false, "state": "present"}
  }
}
```

## Tests

- Existing tests, before adding new tests: **166 passed, 9 warnings, 13 subtests passed**.
- New optional-field and migration tests: **9 passed, 12 subtests passed**.
- Full suite after migration: **175 passed, 9 warnings, 25 subtests passed**.
- Existing test files were not modified. The nine warnings are existing `datetime.utcnow()` deprecation warnings.

The work is on branch `step2-optional-fields`. No push was performed.
