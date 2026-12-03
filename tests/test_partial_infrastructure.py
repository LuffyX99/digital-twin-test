import unittest
from unittest.mock import patch

import app as campus_app


class PartialInfrastructureTests(unittest.TestCase):
    def test_registered_inventory_excludes_cross_campus_and_orphan_links(self):
        buildings = [
            {"id": 10, "campus_id": 7, "name": "Block A", "verification_status": "Admin Registered"},
            {"id": 11, "campus_id": 7, "name": "Block B", "verification_status": "Admin Registered"},
        ]
        records = {
            "buildings": buildings,
            "floors": [
                {"id": 101, "building_id": 10, "campus_id": 7},
                {"id": 102, "building_id": 10, "campus_id": 99},
                {"id": 103, "building_id": 99, "campus_id": 7},
            ],
            "rooms": [
                {"id": 201, "building_id": 10, "campus_id": 7, "floor_id": 101},
                {"id": 202, "building_id": 10, "campus_id": 7, "floor_id": 999},
                {"id": 203, "building_id": 11, "campus_id": 7},
            ],
            "equipment": [
                {"id": 301, "building_id": 10, "campus_id": 7, "room_id": 201},
                {"id": 302, "building_id": 10, "campus_id": 7, "room_id": 202},
                {"id": 303, "building_id": 11, "campus_id": 7},
            ],
        }
        with patch.object(campus_app.database, "find_one", return_value={"id": 7}), patch.object(
            campus_app.database, "find", side_effect=lambda collection, *_args, **_kwargs: records.get(collection, []),
        ):
            result = campus_app._admin_registered_infrastructure(7)

        self.assertEqual([item["id"] for item in result["floors"]], [101])
        self.assertEqual([item["id"] for item in result["rooms"]], [201, 203])
        self.assertEqual([item["id"] for item in result["equipment"]], [301, 303])

    def test_registration_status_separates_partial_registered_and_verified(self):
        building = {"verification_status": "Admin Registered"}
        self.assertEqual(campus_app._infrastructure_registration_status(building, [], [], []), "Partially Registered")
        self.assertEqual(campus_app._infrastructure_registration_status(building, [1], [1], [1]), "Registered")
        self.assertEqual(
            campus_app._infrastructure_registration_status({"verification_status": "Verified"}, [], [], []),
            "Verified",
        )

    def test_public_twin_returns_only_verified_buildings(self):
        summary = {
            "campus": {"id": 7},
            "buildings": [
                {"id": 1, "verification_status": "Admin Registered", "health_score": None},
                {"id": 2, "verification_status": "Verified", "health_score": None},
            ],
            "verified_building_ids": [2],
            "verified_room_ids": [],
            "metrics": {"data_source_status": "LIVE DATA SOURCE NOT CONNECTED"},
        }
        with patch.object(campus_app, "campus_summary", return_value=summary), patch.object(
            campus_app.database, "find", return_value=[],
        ):
            result = campus_app.campus_twin_data(7)

        self.assertEqual([item["id"] for item in result["buildings"]], [2])

    def test_admin_twin_endpoint_is_admin_only(self):
        client = campus_app.app.test_client()
        with patch.object(campus_app, "admin_campus_twin_data", return_value={"buildings": []}) as twin:
            with client.session_transaction() as session:
                session.update({"user": "Admin", "role": "Administrator"})
            response = client.get("/api/admin/campuses/7/twin")
            self.assertEqual(response.status_code, 200)
            twin.assert_called_once_with(7)

            with client.session_transaction() as session:
                session.update({"user": "faculty", "role": "Faculty"})
            response = client.get("/api/admin/campuses/7/twin")
            self.assertEqual(response.status_code, 403)
            twin.assert_called_once_with(7)

    def test_admin_can_persist_building_without_category_and_floor_without_label(self):
        client = campus_app.app.test_client()
        with client.session_transaction() as session:
            session.update({"user": "Admin", "role": "Administrator"})
        with patch.object(campus_app, "_admin_management_campus", return_value={"id": 7}), patch.object(
            campus_app.database, "find_one",
            side_effect=lambda collection, query, *_args, **_kwargs: (
                {"id": 321, "campus_id": 7}
                if collection == "buildings" and "name_key" not in query else None
            ),
        ), patch.object(campus_app.database, "insert", side_effect=[321, 322]) as insert, patch.object(
            campus_app, "_emit_campus_stats_updated",
        ):
            building = client.post("/api/admin/campuses/7/buildings", json={"name": "Block C"})
            self.assertEqual(building.status_code, 201)
            floor = client.post(
                "/api/admin/buildings/321/floors",
                json={"floor_number": 3, "name": ""},
            )

        self.assertEqual(floor.status_code, 201)
        inserted_building, inserted_floor = [call.args[1] for call in insert.call_args_list]
        self.assertNotIn("category", inserted_building)
        self.assertNotIn("name", inserted_floor)
        self.assertEqual(inserted_floor["building_id"], 321)
        self.assertEqual(inserted_floor["campus_id"], 7)
        self.assertEqual(inserted_building["verification_status"], "Admin Registered")


if __name__ == "__main__":
    unittest.main()
