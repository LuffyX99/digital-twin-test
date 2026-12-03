import copy
import json
import threading
import tempfile
import unittest
import hashlib
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlparse

from services.infrastructure_importer import InfrastructureImporter, _as_int, load_records
from scripts.import_infrastructure import import_indexes_ready


class DuplicateKeyError(Exception):
    code = 11000


class MemoryDatabase:
    """Small in-memory implementation of the existing database helper API."""

    def __init__(self):
        self.collections = {name: [] for name in (
            "campuses", "buildings", "floors", "rooms", "equipment",
        )}
        self.next_ids = {name: 1 for name in self.collections}
        self.insert_calls = []
        self.update_calls = []
        self.delete_calls = []
        self.lock = threading.Lock()
        self.equipment_barrier = None
        self.fail_on_collection = None
        self.fail_once = False

    def seed(self, collection, document):
        record = copy.deepcopy(document)
        self.collections[collection].append(record)
        self.next_ids[collection] = max(self.next_ids[collection], record.get("id", 0) + 1)

    @staticmethod
    def _matches(document, query):
        for key, expected in query.items():
            value = document.get(key)
            if isinstance(expected, dict) and "$in" in expected:
                if value not in expected["$in"]:
                    return False
            elif value != expected:
                return False
        return True

    def find(self, collection, query=None, projection=None, sort=None, limit=0):
        with self.lock:
            records = [copy.deepcopy(doc) for doc in self.collections[collection]
                       if self._matches(doc, query or {})]
        if sort:
            for key, direction in reversed(sort):
                records.sort(key=lambda row: row.get(key), reverse=direction < 0)
        if limit:
            records = records[:limit]
        return records

    def find_one(self, collection, query=None, projection=None):
        return next(iter(self.find(collection, query)), None)

    def insert(self, collection, document):
        if collection == "equipment" and self.equipment_barrier:
            self.equipment_barrier.wait(timeout=3)
        with self.lock:
            self.insert_calls.append(collection)
            if collection == self.fail_on_collection and not self.fail_once:
                self.fail_once = True
                raise RuntimeError("simulated insert failure")
            if collection == "equipment" and any(
                item.get("import_key") == document.get("import_key")
                for item in self.collections[collection]
            ):
                raise DuplicateKeyError("duplicate import_key")
            if collection == "rooms" and any(
                item.get("building_id") == document.get("building_id")
                and item.get("room_number") == document.get("room_number")
                for item in self.collections[collection]
            ):
                raise DuplicateKeyError("duplicate room number")
            record = copy.deepcopy(document)
            record["id"] = self.next_ids[collection]
            self.next_ids[collection] += 1
            self.collections[collection].append(record)
            return record["id"]


def verified_records(campus_id=6):
    return [
        {
            "record_type": "building", "ref": "b1", "campus_id": campus_id,
            "name": "Verified Academic Block", "category": "Academic",
            "verification_status": "Verified", "verification_method": "official_documentation",
            "source_url": "https://college.example.edu/facilities/buildings",
        },
        {
            "record_type": "floor", "ref": "f1", "campus_id": campus_id,
            "building_ref": "b1", "floor_number": 0, "name": "Ground Floor",
            "verification_status": "Verified", "verification_method": "official_documentation",
            "source_url": "https://college.example.edu/facilities/floor-plan.pdf",
        },
        {
            "record_type": "room", "ref": "r1", "campus_id": campus_id,
            "building_ref": "b1", "floor_ref": "f1", "room_number": "A-101",
            "name": "Applied Physics Laboratory", "room_type": "Laboratory",
            "department": "Physics", "capacity": 32,
            "verification_status": "Verified", "verification_method": "campus_verified",
            "source_url": "https://college.example.edu/facilities/lab-a101",
        },
        {
            "record_type": "equipment", "ref": "e1", "campus_id": campus_id,
            "building_ref": "b1", "floor_ref": "f1", "room_ref": "r1",
            "name": "Optical Microscope", "equipment_type": "Microscope", "quantity": 4,
            "verification_status": "Verified", "verification_method": "campus_verified",
            "source_url": "https://college.example.edu/physics/lab-inventory",
        },
    ]


def review_manifest(records):
    return [{
        "record_type": row["record_type"],
        "ref": row["ref"],
        "source_url": row["source_url"],
        "review_status": "approved",
        "verification_method": row.get("verification_method", "official_documentation"),
        "reviewed_by": "Reviewer A",
        "reviewer_independent": True,
        "reviewed_at": "2026-11-28T10:00:00+00:00",
        "review_note": "Matched against the cited official source.",
        "source_domain_review": {
            "decision": "verified_official",
            "source_url": row["source_url"],
            "source_domain": urlparse(row["source_url"]).hostname,
            "reviewer_identity": "Domain Reviewer",
            "reviewer_role": "Administrator",
            "reviewed_at": "2026-11-28T09:00:00+00:00",
            "evidence_checked": ["https://college.example.edu/official-facilities-document"],
            "review_note": "Official ownership confirmed from institution material.",
            "domain_control_attested": True,
        },
    } for row in records]


class InfrastructureImporterTests(unittest.TestCase):
    def setUp(self):
        self.db = MemoryDatabase()
        self.db.seed("campuses", {
            "id": 6,
            "name": "B.M.S. College of Engineering",
            "verification_status": "Verified",
            "official_source_url": "https://college.example.edu/",
        })
        self.importer = InfrastructureImporter(self.db)

    def admin_apply(self, records, *, college_id=6, reviews=None):
        reviews = review_manifest(records) if reviews is None else reviews
        package = {"college_id": college_id, "records": records, "review_manifest": reviews}
        package_hash = hashlib.sha256(json.dumps(
            package, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
        ).encode("utf-8")).hexdigest()
        approval = {
            "role": "Administrator", "actor": "admin-test", "campus_id": college_id,
            "confirmation": f"IMPORT {college_id}",
            "approved_at": datetime.now(timezone.utc).isoformat(),
            "package_sha256": package_hash,
        }
        return self.importer.run_admin_approved(
            records, college_id=college_id, review_manifest=reviews, approval=approval,
        )

    def test_ordinary_apply_entry_point_remains_blocked(self):
        rows = verified_records()
        report = self.importer.run(rows, dry_run=False, college_id=6, review_manifest=review_manifest(rows))
        self.assertEqual(report["apply_state"], "blocked_security_authorization_unavailable")
        self.assertEqual(self.db.insert_calls, [])

    def test_dry_run_validates_relationships_and_never_inserts(self):
        rows = verified_records()
        report = self.importer.run(rows, dry_run=True, college_id=6, review_manifest=review_manifest(rows))

        self.assertEqual(report["summary"]["would_insert"], 4)
        self.assertEqual(report["summary"]["inserted"], 0)
        self.assertEqual(report["summary"]["failed"], 0)
        self.assertEqual(self.db.insert_calls, [])
        self.assertTrue(all(row["status"] == "would_insert" for row in report["records"]))

    def test_second_apply_skips_existing_records_without_updates(self):
        rows = verified_records()
        reviews = review_manifest(rows)
        first = self.admin_apply(rows, college_id=6, reviews=reviews)
        snapshot = copy.deepcopy(self.db.collections)
        second = self.admin_apply(rows, college_id=6, reviews=reviews)

        self.assertEqual(first["summary"]["inserted"], 4)
        self.assertEqual(second["summary"]["inserted"], 0)
        self.assertEqual(second["summary"]["skipped"], 4)
        self.assertEqual(self.db.collections, snapshot)
        self.assertEqual(self.db.update_calls, [])
        self.assertEqual(self.db.delete_calls, [])
        equipment = self.db.collections["equipment"][0]
        self.assertTrue(equipment["device_id"].startswith("IMP-"))
        self.assertEqual(equipment["status"], "Unknown")
        self.assertIn("No authorized live equipment source", equipment["status_data_source"])
        self.assertEqual(equipment["maintenance_status"], "Not assessed")

    def test_relationship_validation_rejects_cross_campus_parent(self):
        self.db.seed("campuses", {"id": 99, "name": "Other college"})
        self.db.seed("buildings", {"id": 200, "campus_id": 99, "name": "Other Building"})
        row = verified_records()[1]
        row.pop("building_ref")
        row["building_id"] = 200

        report = self.importer.run([row], dry_run=True, college_id=6, review_manifest=review_manifest([row]))

        self.assertEqual(report["summary"]["failed"], 1)
        self.assertIn("does not belong", report["records"][0]["message"])
        self.assertEqual(self.db.insert_calls, [])

    def test_adversarial_batch_refs_cannot_cross_campuses(self):
        self.db.seed("campuses", {
            "id": 99, "name": "Other college", "verification_status": "Verified",
            "official_source_url": "https://other.example.edu/",
        })
        rows = verified_records()
        rows[1]["campus_id"] = 99

        report = self.importer.run(rows, dry_run=True, review_manifest=review_manifest(rows))

        self.assertGreater(report["summary"]["failed"], 0)
        self.assertTrue(any("only one campus" in item["message"] for item in report["records"]))
        self.assertEqual(self.db.insert_calls, [])

    def test_one_import_run_cannot_mix_colleges(self):
        self.db.seed("campuses", {
            "id": 99, "name": "Other college", "verification_status": "Verified",
            "official_source_url": "https://other.example.edu/",
        })
        first = verified_records()[0]
        second = dict(first, ref="b2", campus_id=99, name="Other Campus Building")
        rows = [first, second]

        report = self.importer.run(rows, dry_run=True, review_manifest=review_manifest(rows))

        self.assertEqual(report["summary"]["failed"], 1)
        self.assertTrue(any("only one campus" in item["message"] for item in report["records"]))
        self.assertEqual(self.db.insert_calls, [])

    def test_adversarial_batch_refs_cannot_cross_buildings_or_floors(self):
        rows = verified_records()
        building_two = dict(rows[0], ref="b2", name="Second Building")
        floor_two = dict(rows[1], ref="f2", building_ref="b2", name="Ground Floor")
        rows.extend((building_two, floor_two))
        rows[2]["building_ref"] = "b2"  # room's floor_ref still points to b1/f1

        report = self.importer.run(rows, dry_run=True, college_id=6, review_manifest=review_manifest(rows))

        self.assertGreater(report["summary"]["failed"], 0)
        self.assertTrue(any("does not belong to building" in item["message"] for item in report["records"]))
        self.assertEqual(self.db.insert_calls, [])

    def test_equipment_room_ref_must_match_selected_building_and_floor(self):
        rows = verified_records()
        building_two = dict(rows[0], ref="b2", name="Second Building")
        floor_two = dict(rows[1], ref="f2", building_ref="b2", name="Ground Floor")
        room_two = dict(rows[2], ref="r2", building_ref="b2", floor_ref="f2", name="Second Lab", room_number="B-101")
        rows.extend((building_two, floor_two, room_two))
        rows[3]["room_ref"] = "r2"  # equipment still names b1/f1

        report = self.importer.run(rows, dry_run=True, college_id=6, review_manifest=review_manifest(rows))

        self.assertTrue(any("does not belong to the selected campus, building, and floor" in item["message"] for item in report["records"]))
        self.assertEqual(self.db.insert_calls, [])

    def test_unverified_or_source_less_records_are_rejected(self):
        unverified = verified_records()[0]
        unverified["verification_status"] = "Unverified"
        missing_source = verified_records()[0]
        missing_source["source_url"] = ""

        rows = [unverified, missing_source]
        report = self.admin_apply(rows, college_id=6, reviews=review_manifest(rows))

        self.assertEqual(report["summary"]["failed"], 2)
        self.assertEqual(self.db.insert_calls, [])

    def test_verified_label_without_separate_matching_review_is_rejected(self):
        row = verified_records()[0]
        no_review = self.importer.run([row], dry_run=True)
        mismatched = review_manifest([row])
        mismatched[0]["source_url"] = "https://other.example.edu/different-source"
        wrong_url = self.importer.run([row], dry_run=True, review_manifest=mismatched)

        self.assertEqual(no_review["summary"]["failed"], 1)
        self.assertEqual(wrong_url["summary"]["failed"], 1)
        self.assertEqual(self.db.insert_calls, [])

    def test_review_manifest_requires_independent_reviewer_attestation(self):
        row = verified_records()[0]
        reviews = review_manifest([row])
        reviews[0]["reviewer_independent"] = False

        report = self.importer.run([row], dry_run=True, review_manifest=reviews)

        self.assertEqual(report["summary"]["failed"], 1)
        self.assertIn("reviewer_independent=true", report["records"][0]["message"])

    def test_dry_run_rejects_missing_or_mismatched_official_domain_review(self):
        row = verified_records()[0]
        missing = review_manifest([row])
        missing[0].pop("source_domain_review")
        missing_report = self.importer.run([row], dry_run=True, college_id=6, review_manifest=missing)

        mismatched = review_manifest([row])
        mismatched[0]["source_domain_review"]["source_domain"] = "unofficial.example"
        mismatched_report = self.importer.run([row], dry_run=True, college_id=6, review_manifest=mismatched)

        self.assertEqual(missing_report["summary"]["failed"], 1)
        self.assertEqual(mismatched_report["summary"]["failed"], 1)
        self.assertIn("official college ownership", missing_report["records"][0]["message"])
        self.assertEqual(self.db.insert_calls, [])

    def test_apply_index_gate_requires_both_unique_indexes(self):
        def collection(indexes=None):
            return SimpleNamespace(index_information=lambda: indexes or {})

        base = {
            "registered_building_name_unique": {
                "key": [("campus_id", 1), ("name_key", 1)], "unique": True,
            },
        }
        floors = {
            "building_id_1_floor_number_1": {
                "key": [("building_id", 1), ("floor_number", 1)], "unique": True,
            },
        }
        rooms = {
            "registered_room_name_unique": {
                "key": [("building_id", 1), ("name_key", 1)], "unique": True,
            },
            # The live legacy index shares the former name but protects room_number.
            "infrastructure_import_room_number_unique": {
                "key": [("building_id", 1), ("room_number", 1)], "unique": True,
                "partialFilterExpression": {"room_number": {"$type": "string"}},
            },
        }
        database_stub = SimpleNamespace(db=SimpleNamespace(
            buildings=collection(base), floors=collection(floors),
            rooms=collection(rooms), equipment=collection({}),
        ))
        self.assertFalse(import_indexes_ready(database_stub))
        rooms["infrastructure_import_room_number_key_unique"] = {
            "key": [("building_id", 1), ("room_number_key", 1)], "unique": True,
            "partialFilterExpression": {"room_number_key": {"$type": "string"}},
        }
        equipment = {
            "infrastructure_import_identity_unique": {
                "key": [("import_key", 1)], "unique": True,
                "partialFilterExpression": {"import_key": {"$type": "string"}},
            },
        }
        self.assertFalse(import_indexes_ready(database_stub))
        database_stub.db.equipment = collection(equipment)
        self.assertTrue(import_indexes_ready(database_stub))

    def test_room_number_is_duplicate_key_and_name_conflict_is_not_silently_skipped(self):
        self.db.seed("buildings", {
            "id": 20, "campus_id": 6, "name": "Verified Building",
            "verification_status": "Verified", "source_url": "https://college.example.edu/building",
        })
        self.db.seed("floors", {
            "id": 30, "campus_id": 6, "building_id": 20, "floor_number": 0,
            "verification_status": "Verified", "source_url": "https://college.example.edu/floor",
        })
        self.db.seed("rooms", {
            "id": 40, "campus_id": 6, "building_id": 20, "floor_id": 30,
            "name": "Physics Lab", "name_key": "physics lab", "room_number": "A-101",
            "verification_status": "Verified", "source_url": "https://college.example.edu/room",
        })
        same_number = {
            "record_type": "room", "ref": "r", "campus_id": 6,
            "building_id": 20, "floor_id": 30, "room_number": "A-101",
            "name": "Different label", "room_type": "Laboratory", "capacity": 20,
            "verification_status": "Verified", "verification_method": "official_documentation",
            "source_url": "https://college.example.edu/room",
        }
        exact_room = self.importer.run([same_number], dry_run=True, college_id=6, review_manifest=review_manifest([same_number]))
        different_number = dict(same_number, room_number="A-102", name="Physics Lab")
        conflict = self.importer.run([different_number], dry_run=True, college_id=6, review_manifest=review_manifest([different_number]))

        self.assertEqual(exact_room["summary"]["skipped"], 1)
        self.assertEqual(conflict["summary"]["failed"], 1)
        self.assertIn("conflicts with an existing room", conflict["records"][0]["message"])
        self.assertEqual(self.db.insert_calls, [])

    def test_apply_preflights_full_file_before_any_write(self):
        rows = verified_records()
        rows[-1]["quantity"] = 0
        report = self.admin_apply(rows, college_id=6, reviews=review_manifest(rows))

        self.assertEqual(report["apply_state"], "aborted_before_write")
        self.assertEqual(report["summary"]["inserted"], 0)
        self.assertEqual(self.db.insert_calls, [])

    def test_partial_runtime_failure_stops_and_reports_recovery_path(self):
        self.db.fail_on_collection = "floors"
        rows = verified_records()
        reviews = review_manifest(rows)

        report = self.admin_apply(rows, college_id=6, reviews=reviews)

        self.assertEqual(report["apply_state"], "partial_or_ambiguous_failure")
        self.assertEqual(report["summary"]["inserted"], 1)
        self.assertEqual(self.db.insert_calls, ["buildings", "floors"])
        self.assertIn("rerun the exact same reviewed input", report["recovery"])

    def test_concurrent_equipment_imports_produce_one_record(self):
        self.db.seed("buildings", {
            "id": 20, "campus_id": 6, "name": "Verified Building",
            "verification_status": "Verified", "source_url": "https://college.example.edu/building",
        })
        self.db.seed("floors", {
            "id": 30, "campus_id": 6, "building_id": 20, "floor_number": 0,
            "verification_status": "Verified", "source_url": "https://college.example.edu/floor",
        })
        self.db.seed("rooms", {
            "id": 40, "campus_id": 6, "building_id": 20, "floor_id": 30,
            "name": "Physics Lab", "name_key": "physics lab", "room_number": "A-101",
            "verification_status": "Verified", "source_url": "https://college.example.edu/room",
        })
        equipment = {
            "record_type": "equipment", "ref": "e1", "campus_id": 6,
            "building_id": 20, "floor_id": 30, "room_id": 40,
            "name": "Optical Microscope", "equipment_type": "Microscope", "quantity": 2,
            "verification_status": "Verified", "verification_method": "official_documentation",
            "source_url": "https://college.example.edu/inventory",
        }
        reviews = review_manifest([equipment])
        self.db.equipment_barrier = threading.Barrier(2)
        reports = []
        failures = []

        def import_once():
            try:
                reports.append(self.admin_apply([equipment], college_id=6, reviews=reviews))
            except Exception as error:  # Ensure worker-thread errors fail the unittest.
                failures.append(error)

        workers = [threading.Thread(target=import_once) for _ in range(2)]
        for worker in workers:
            worker.start()
        for worker in workers:
            worker.join(timeout=5)

        self.assertFalse(failures)
        self.assertFalse(any(worker.is_alive() for worker in workers))
        self.assertEqual(len(self.db.collections["equipment"]), 1)
        self.assertEqual(sorted(report["summary"]["inserted"] for report in reports), [0, 1])
        self.assertEqual(sorted(report["summary"]["skipped"] for report in reports), [0, 1])

    def test_equipment_source_ids_distinguish_same_name_units_and_are_repeatable(self):
        self.db.seed("buildings", {
            "id": 20, "campus_id": 6, "name": "Verified Building",
            "verification_status": "Verified", "source_url": "https://college.example.edu/building",
        })
        self.db.seed("floors", {
            "id": 30, "campus_id": 6, "building_id": 20, "floor_number": 0,
            "verification_status": "Verified", "source_url": "https://college.example.edu/floor",
        })
        self.db.seed("rooms", {
            "id": 40, "campus_id": 6, "building_id": 20, "floor_id": 30,
            "name": "Physics Lab", "name_key": "physics lab", "room_number": "A-101",
            "verification_status": "Verified", "source_url": "https://college.example.edu/room",
        })
        template = {
            "record_type": "equipment", "campus_id": 6,
            "building_id": 20, "floor_id": 30, "room_id": 40,
            "name": "Optical Microscope", "equipment_type": "Microscope", "quantity": 1,
            "verification_status": "Verified", "verification_method": "official_documentation",
            "source_url": "https://college.example.edu/inventory",
        }
        rows = [dict(template, ref="microscope-a", source_record_id="EQ-A"),
                dict(template, ref="microscope-b", source_record_id="EQ-B")]
        reviews = review_manifest(rows)

        first = self.admin_apply(rows, college_id=6, reviews=reviews)
        second = self.admin_apply(rows, college_id=6, reviews=reviews)

        self.assertEqual(first["summary"]["inserted"], 2)
        self.assertEqual(second["summary"]["skipped"], 2)
        self.assertEqual(len(self.db.collections["equipment"]), 2)

    def test_json_and_csv_inputs_are_supported(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            csv_path = Path(temp_dir) / "records.csv"
            json_path = Path(temp_dir) / "records.json"
            json_path.write_text(json.dumps({"records": verified_records()[:1]}), encoding="utf-8")
            csv_path.write_text(
                "record_type,ref,campus_id,name,category,verification_status,verification_method,source_url\n"
                "building,b1,6,Academic Block,Academic,Verified,official_documentation,https://college.example.edu/buildings\n",
                encoding="utf-8",
            )
            from_json = load_records(json_path)
            from_csv = load_records(csv_path)

        self.assertEqual(from_json[0]["record_type"], "building")
        self.assertEqual(from_csv[0]["campus_id"], "6")
        self.assertEqual(from_csv[0]["verification_status"], "Verified")
        self.assertEqual(_as_int(6.0, "campus_id"), _as_int("6.0", "campus_id"))

    def test_bmsce_existing_buildings_rooms_and_equipment_are_preserved(self):
        for index, name in enumerate((
            "Main Building", "Innovation Labs", "Central Library", "Auditorium", "Canteen",
            "North Parking", "Sports Ground", "Admin Block", "Student Hostel", "Smart Energy Center",
        ), start=51):
            self.db.seed("buildings", {
                "id": index, "campus_id": 6, "name": name,
                "data_classification": "simulated_demo", "verification_status": "Unverified",
            })
        for index, name in enumerate((
            "Main Hostel Unit I", "Academic Block", "Administrative Block", "MCA Block",
            "Workshop Block", "Girls Hostel Unit II", "Boys Hostel Unit III",
            "Girls Hostel Unit IV", "Main Hostel Dining Block", "Multipurpose Hall",
        ), start=106):
            self.db.seed("buildings", {
                "id": index, "campus_id": 6, "name": name,
                "data_classification": "admin_registered", "verification_status": "Admin Registered",
            })
        for index in range(27):
            building_id = 51 + (index % 10)
            self.db.seed("rooms", {
                "id": 501 + index, "building_id": building_id,
                "name": f"ROOM-{index + 1:02d}", "data_classification": "simulated_demo",
            })
        for index in range(20):
            building_id = 51 + (index % 10)
            self.db.seed("equipment", {
                "id": 701 + index, "building_id": building_id,
                "name": f"Existing Equipment {index + 1}", "data_classification": "simulated_demo",
            })
        before = copy.deepcopy(self.db.collections)
        incoming = verified_records()
        incoming[0]["name"] = "New Source-Verified BMSCE Building"

        report = self.admin_apply(incoming, college_id=6, reviews=review_manifest(incoming))

        self.assertEqual(report["summary"]["inserted"], 4)
        for collection in ("buildings", "rooms", "equipment"):
            self.assertEqual(self.db.collections[collection][:len(before[collection])], before[collection])
        preserved_buildings = [b for b in self.db.collections["buildings"] if b["campus_id"] == 6]
        self.assertEqual(sum(b["id"] in range(51, 61) for b in preserved_buildings), 10)
        self.assertEqual(sum(b["id"] in range(106, 116) for b in preserved_buildings), 10)
        self.assertEqual(len([r for r in self.db.collections["rooms"] if r["building_id"] in range(51, 61)]), 27)
        self.assertEqual(len([e for e in self.db.collections["equipment"] if e["building_id"] in range(51, 61)]), 20)


if __name__ == "__main__":
    unittest.main()
