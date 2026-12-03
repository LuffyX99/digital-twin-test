import unittest

import database
from services.demo_data import DEMO_CAMPUS_KEY, ensure_demo_data


class DemoCampusDataTests(unittest.TestCase):
    def test_seed_is_idempotent_and_parent_relationships_are_consistent(self):
        first = ensure_demo_data()
        counts_before = {
            collection: database.count(collection, {"campus_id": first["campus_id"]})
            for collection in (
                "buildings", "floors", "rooms", "equipment", "sensors",
                "students", "faculty", "academic_classes", "class_enrollments",
                "attendance", "assignments", "security_devices",
            )
        }

        second = ensure_demo_data()
        counts_after = {
            collection: database.count(collection, {"campus_id": second["campus_id"]})
            for collection in counts_before
        }
        campus = database.find_one("campuses", {"demo_seed_key": DEMO_CAMPUS_KEY})
        rooms = database.find("rooms", {"campus_id": first["campus_id"]})
        equipment = database.find("equipment", {"campus_id": first["campus_id"]})
        sensors = database.find("sensors", {"campus_id": first["campus_id"]})
        floors = database.find("floors", {"campus_id": first["campus_id"]})
        buildings = database.find("buildings", {"campus_id": first["campus_id"]})
        floor_by_id = {item["id"]: item for item in floors}
        building_by_id = {item["id"]: item for item in buildings}
        room_by_id = {item["id"]: item for item in rooms}

        self.assertEqual(first["campus_id"], second["campus_id"])
        self.assertEqual(counts_before, counts_after)
        self.assertEqual(campus["data_source"], "DEMO / SIMULATED")
        self.assertEqual(len(room_by_id), counts_before["rooms"])
        self.assertTrue(all(room["floor_id"] in floor_by_id for room in rooms))
        self.assertTrue(all(room["building_id"] in building_by_id for room in rooms))
        self.assertTrue(all(
            item["room_id"] in room_by_id
            and item["floor_id"] == room_by_id[item["room_id"]]["floor_id"]
            and item["building_id"] == room_by_id[item["room_id"]]["building_id"]
            and item["device_id"]
            for item in equipment
        ))
        self.assertEqual(len({item["device_id"] for item in equipment}), len(equipment))
        self.assertTrue(all(
            item["room_id"] in room_by_id
            and item["equipment_id"] in {device["id"] for device in equipment}
            for item in sensors
        ))
        self.assertTrue(all(
            item["data_classification"] == "simulated_demo"
            and item["data_source"] == "DEMO / SIMULATED"
            for item in sensors
        ))


if __name__ == "__main__":
    unittest.main()
