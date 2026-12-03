import unittest
from unittest.mock import patch

from pymongo.errors import PyMongoError

import app as campus_app


class DashboardStatisticsTests(unittest.TestCase):
    def setUp(self):
        self.client = campus_app.app.test_client()
        with self.client.session_transaction() as session:
            session["user"] = "Admin"
            session["role"] = "Administrator"
            session["campus_id"] = 42

    @patch.object(campus_app.database, "count")
    @patch.object(campus_app.database, "find")
    @patch.object(campus_app.database, "find_one")
    @patch.object(campus_app, "is_fresh_sensor")
    @patch.object(campus_app, "is_authorized_sensor", return_value=True)
    def test_metrics_count_only_registered_infrastructure_and_real_live_data(
        self, _authorized, fresh_sensor, find_one, find, count,
    ):
        find_one.return_value = {"id": 42, "name": "Test College"}
        records = {
            "buildings": [{"id": 7, "campus_id": 42}],
            "floors": [{"id": 8}, {"id": 9}],
            "rooms": [{"id": 10}, {"id": 11}, {"id": 12}],
            "equipment": [{"id": 13}, {"id": 14}, {"id": 15}, {"id": 16}],
            "sensors": [
                {"id": 20, "device_id": "device-a", "sensor_type": "Fan Status"},
                {"id": 21, "device_id": "device-b", "sensor_type": "Water Leak"},
                {"id": 22, "device_id": "device-a", "sensor_type": "Power Status"},
            ],
            "maintenance_requests": [
                {"id": 30, "status": "New", "legacy_issue_id": 50},
                {"id": 31, "status": "Closed", "completion_verified_at": "now", "verified_by": "Admin"},
                {"id": 32, "status": "Closed"},
            ],
            "facility_issues": [
                {"id": 50, "status": "Open"},
                {"id": 51, "status": "In Progress"},
                {"id": 52, "status": "Resolved", "verified_by": "Admin"},
                {"id": 53, "status": "Resolved"},
            ],
        }
        find.side_effect = lambda collection, *_args, **_kwargs: records.get(collection, [])
        count.side_effect = lambda collection, query=None, **_kwargs: (
            2 if collection == "alerts" and query.get("data_source") == "Real"
            else 32 if collection == "alerts"
            else 100 if collection == "buildings"
            else 270 if collection == "rooms"
            else 200 if collection == "equipment"
            else 2700 if collection == "sensors"
            else 0
        )
        fresh_sensor.side_effect = lambda sensor: sensor["id"] == 20

        result = campus_app.campus_dashboard_metrics(42)

        self.assertEqual(result["metrics"]["buildings"], 1)
        self.assertEqual(result["metrics"]["floors"], 2)
        self.assertEqual(result["metrics"]["rooms"], 3)
        self.assertEqual(result["metrics"]["equipment"], 4)
        self.assertEqual(result["metrics"]["connected_devices"], 1)
        self.assertEqual(result["metrics"]["known_devices"], 2)
        self.assertEqual(result["metrics"]["active_alerts"], 2)
        self.assertEqual(result["metrics"]["pending_maintenance"], 2)
        self.assertEqual(result["metrics"]["completed_maintenance"], 2)
        building_query = find.call_args_list[0].args[1]
        self.assertIn({"campus_id": 42}, building_query["$and"])
        self.assertIn({"data_classification": {"$ne": "simulated_demo"}}, building_query["$and"])
        alert_query = next(call.args[1] for call in count.call_args_list if call.args[0] == "alerts")
        self.assertEqual(alert_query["data_source"], "Real")

    @patch.object(campus_app, "_emit_campus_stats_updated")
    @patch.object(campus_app.database, "insert", side_effect=[100, 101, 102, 103])
    @patch.object(campus_app.database, "find_one")
    def test_administrator_can_register_parent_linked_infrastructure(
        self, find_one, insert, _emit,
    ):
        def contains_id(query, expected):
            return query.get("id") == expected or any(
                contains_id(part, expected) for part in query.get("$and", [])
            )

        def find_record(collection, query, *_args, **_kwargs):
            if collection == "campuses":
                return {"id": 42, "name": "Test College"}
            if collection == "buildings" and contains_id(query, 100):
                return {"id": 100, "campus_id": 42}
            if collection == "floors" and contains_id(query, 101):
                return {"id": 101, "building_id": 100}
            if collection == "rooms" and contains_id(query, 102):
                return {"id": 102, "building_id": 100}
            return None

        find_one.side_effect = find_record
        responses = [
            self.client.post(
                "/api/admin/campuses/42/buildings",
                json={"name": "North Academic Block", "category": "Academic"},
            ),
            self.client.post(
                "/api/admin/buildings/100/floors",
                json={"floor_number": 2, "name": "Second floor"},
            ),
            self.client.post(
                "/api/admin/buildings/100/rooms",
                json={"floor_id": 101, "name": "Room 201", "capacity": 30},
            ),
            self.client.post(
                "/api/admin/buildings/100/equipment",
                json={"room_id": 102, "name": "Lecture projector", "equipment_type": "Projector"},
            ),
        ]

        self.assertEqual([response.status_code for response in responses], [201, 201, 201, 201])
        inserted = [call.args[1] for call in insert.call_args_list]
        self.assertEqual([record["campus_id"] for record in inserted], [42, 42, 42, 42])
        self.assertEqual([record["building_id"] for record in inserted[1:]], [100, 100, 100])
        self.assertEqual(inserted[2]["floor_id"], 101)
        self.assertEqual(inserted[3]["room_id"], 102)
        self.assertTrue(all(record["data_classification"] == "admin_registered" for record in inserted))
        self.assertTrue(all(record["verification_status"] == "Admin Registered" for record in inserted))

    @patch.object(campus_app, "_emit_campus_stats_updated")
    @patch.object(campus_app.database, "insert", return_value=705)
    @patch.object(campus_app.database, "find_one")
    def test_admin_device_creation_in_demo_campus_keeps_simulated_lineage(
        self, find_one, insert, _emit,
    ):
        demo_campus = {
            "id": 700,
            "name": "Smart Campus Sandbox",
            "demo_seed_key": campus_app.DEMO_CAMPUS_SEED_KEY,
        }
        building = {"id": 701, "campus_id": 700}
        room = {"id": 704, "floor_id": 703, "building_id": 701}

        def find_record(collection, query, *_args, **_kwargs):
            if collection == "campuses" and "demo_seed_key" in query:
                return demo_campus
            if collection == "buildings" and contains_id(query, 701):
                return building
            if collection == "rooms" and contains_id(query, 704):
                return room
            return None

        def contains_id(query, expected):
            return (
                query.get("id") == expected
                or any(contains_id(part, expected) for part in query.get("$and", []))
                or any(contains_id(part, expected) for part in query.get("$or", []))
            )

        find_one.side_effect = find_record
        response = self.client.post(
            "/api/admin/buildings/701/equipment",
            json={
                "room_id": 704,
                "name": "Demo projector",
                "equipment_type": "Projector",
            },
        )

        self.assertEqual(response.status_code, 201)
        equipment = insert.call_args.args[1]
        self.assertEqual(equipment["campus_id"], 700)
        self.assertEqual(equipment["floor_id"], 703)
        self.assertTrue(equipment["device_id"].startswith("REG-"))
        self.assertEqual(equipment["data_classification"], "simulated_demo")
        self.assertEqual(equipment["data_source"], "DEMO / SIMULATED")
        self.assertEqual(equipment["verification_status"], "Demo only")

    @patch.object(campus_app.database, "find_one", return_value={"id": 42})
    @patch.object(campus_app, "campus_dashboard_metrics", side_effect=PyMongoError("database down"))
    @patch.object(campus_app, "_default_bengaluru_campus_id", return_value=42)
    def test_metrics_api_reports_database_errors_instead_of_zero_counts(
        self, _campus, _metrics, _find_one,
    ):
        response = self.client.get("/api/dashboard/metrics")

        self.assertEqual(response.status_code, 503)
        self.assertIn("MongoDB is unavailable", response.get_json()["error"])

    @patch.object(campus_app.database, "find_one", return_value={"id": 42})
    @patch.object(campus_app, "campus_dashboard_metrics")
    @patch.object(campus_app, "_default_bengaluru_campus_id", return_value=42)
    def test_metrics_api_returns_all_eight_database_counts(self, _campus, metrics, _find_one):
        counts = {
            "buildings": 1,
            "floors": 2,
            "rooms": 3,
            "equipment": 4,
            "connected_devices": 5,
            "active_alerts": 6,
            "pending_maintenance": 7,
            "completed_maintenance": 8,
        }
        metrics.return_value = {
            "campus_id": 42,
            "campus_name": "Test College",
            "metrics": counts,
            "calculated_at": "2026-11-22T00:00:00+00:00",
        }

        response = self.client.get("/api/dashboard/metrics")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["metrics"], counts)

    def test_faculty_cannot_register_infrastructure(self):
        with self.client.session_transaction() as session:
            session["role"] = "Faculty"

        response = self.client.post(
            "/api/admin/campuses/42/buildings",
            json={"name": "A real building"},
        )

        self.assertEqual(response.status_code, 403)

    @patch.object(campus_app, "_emit_campus_stats_updated")
    @patch.object(campus_app, "_admin_management_campus", return_value={"id": 42, "name": "Test College"})
    @patch.object(campus_app, "_admin_management_record_metadata", return_value={
        "data_classification": "admin_registered",
        "verification_status": "Admin Registered",
    })
    @patch.object(campus_app.database, "insert", return_value=80)
    @patch.object(campus_app.database, "find_one", side_effect=[None, {"id": 7}])
    def test_facility_registration_is_linked_to_selected_campus_and_building(
        self, find_one, insert, _metadata, _campus, _emit,
    ):
        response = self.client.post(
            "/api/admin/campuses/42/facilities",
            json={
                "name": "Library",
                "facility_type": "Learning",
                "building_id": 7,
            },
        )

        self.assertEqual(response.status_code, 201)
        facility = insert.call_args.args[1]
        self.assertEqual(facility["campus_id"], 42)
        self.assertEqual(facility["building_id"], 7)
        self.assertEqual(facility["facility_type"], "Learning")
        self.assertEqual(facility["data_classification"], "admin_registered")
        self.assertEqual(len(find_one.call_args_list), 2)


if __name__ == "__main__":
    unittest.main()
