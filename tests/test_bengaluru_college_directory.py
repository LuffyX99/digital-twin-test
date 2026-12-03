import unittest
from unittest.mock import patch

import app as campus_app
from services.bengaluru_colleges import (
    BENGALURU_COLLEGE_CATALOG,
    _archive_unlisted_colleges,
)


class BengaluruCollegeDirectoryTests(unittest.TestCase):
    def setUp(self):
        self.client = campus_app.app.test_client()
        with self.client.session_transaction() as session:
            session["user"] = "Admin"
            session["role"] = "Administrator"

    def test_catalog_contains_the_requested_24_colleges_and_categories(self):
        self.assertEqual(len(BENGALURU_COLLEGE_CATALOG), 24)
        self.assertEqual(
            sum(category == "Engineering" for _, category, _ in BENGALURU_COLLEGE_CATALOG),
            14,
        )
        self.assertEqual(
            sum(category == "University/Degree" for _, category, _ in BENGALURU_COLLEGE_CATALOG),
            10,
        )
        self.assertEqual(
            [name for name, _, _ in BENGALURU_COLLEGE_CATALOG][19],
            "NMKRV College for Women",
        )

    @patch.object(campus_app.database, "update_one")
    @patch.object(campus_app.database, "find", return_value=[{
        "id": 71,
        "campus_id": 29,
        "name": "Unlisted College",
        "college_key": "unlistedcollege|bengaluru|karnataka",
    }])
    def test_unlisted_directory_records_are_archived_without_deleting_them(
        self, find, update_one,
    ):
        _archive_unlisted_colleges(
            ["listedcollege|bengaluru|karnataka"],
            "2026-11-28T00:00:00+00:00",
        )

        find.assert_called_once_with(
            "college_directory",
            {"college_key": {"$nin": ["listedcollege|bengaluru|karnataka"]}},
        )
        self.assertEqual(len(update_one.call_args_list), 2)
        self.assertEqual(update_one.call_args_list[0].args[0], "college_directory")
        self.assertEqual(update_one.call_args_list[0].args[1], {"id": 71})
        archived = update_one.call_args_list[0].args[2]["$set"]
        self.assertFalse(archived["is_active"])
        self.assertEqual(archived["status"], "Archived")
        self.assertEqual(update_one.call_args_list[1].args[0], "campuses")
        self.assertEqual(update_one.call_args_list[1].args[1], {"id": 29})

    @patch.object(campus_app.database, "count", return_value=1)
    @patch.object(campus_app.database, "find_one", return_value={
        "id": 13,
        "name": "R.V. College of Engineering",
        "city": "Bengaluru",
        "state": "Karnataka",
    })
    @patch.object(campus_app.database, "find")
    def test_search_uses_persistent_directory_and_escapes_query(
        self, find, _find_one, _count,
    ):
        find.return_value = [{
            "id": 7,
            "campus_id": 13,
            "name": "R. V. College of Engineering",
            "city": "Bengaluru",
            "state": "Karnataka",
            "category": "Engineering",
        }]

        response = self.client.get("/api/directory/bengaluru-colleges?q=R.%20V.")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["results"][0]["name"], "R. V. College of Engineering")
        self.assertEqual(find.call_args.args[0], "college_directory")
        query = find.call_args.args[1]
        self.assertEqual(query["$and"][0]["city"]["$regex"], "^Bengaluru$")
        self.assertEqual(query["$and"][-1]["$or"][0]["name"]["$regex"], r"R\.\ V\.")

    @patch.object(campus_app.database, "count", return_value=2)
    @patch.object(campus_app.database, "find_one", side_effect=[
        {"id": 1, "name": "Verified College", "city": "Bengaluru"},
        {"id": 2, "name": "Second College", "city": "Bengaluru"},
    ])
    @patch.object(campus_app.database, "find", return_value=[
        {"id": 1, "campus_id": 1, "name": "Verified College", "city": "Bengaluru", "category": "Engineering"},
        {"id": 2, "campus_id": 2, "name": "Second College", "city": "Bengaluru", "category": "University/Degree"},
    ])
    def test_blank_search_returns_registered_records_and_dynamic_total(self, find, _find_one, count):
        response = self.client.get("/api/directory/bengaluru-colleges")

        self.assertEqual(response.status_code, 200)
        data = response.get_json()
        self.assertEqual(len(data["results"]), 2)
        self.assertEqual(data["total"], 2)
        self.assertIn("official sources", data["attribution"])
        self.assertEqual(data["categories"], ["Engineering", "University/Degree", "PU College"])
        find.assert_called_once()
        self.assertEqual(count.call_args.args[0], "college_directory")

    @patch.object(campus_app.database, "count", return_value=1)
    @patch.object(campus_app.database, "find_one", return_value={
        "id": 33, "name": "Example PU College", "city": "Bengaluru",
    })
    @patch.object(campus_app.database, "find", return_value=[{
        "id": 7, "campus_id": 33, "name": "Example PU College",
        "city": "Bengaluru", "category": "PU College",
    }])
    def test_directory_filters_by_category(self, _find, _find_one, _count):
        response = self.client.get(
            "/api/directory/bengaluru-colleges?category=PU%20College",
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["results"][0]["category"], "PU College")
        self.assertIn(
            {"category": "PU College"},
            _find.call_args.args[1]["$and"],
        )

    def test_directory_crud_is_admin_only(self):
        with self.client.session_transaction() as session:
            session["role"] = "Faculty"

        response = self.client.post(
            "/api/directory/bengaluru-colleges",
            json={
                "name": "Example College",
                "address": "Bengaluru",
                "latitude": 12.97,
                "longitude": 77.59,
                "location_source_url": "https://example.edu/location",
            },
        )

        self.assertEqual(response.status_code, 403)

    @patch.object(campus_app.database, "update_one")
    @patch.object(campus_app.database, "insert", side_effect=[501, 502])
    @patch.object(campus_app.database, "find_one", return_value=None)
    @patch.object(campus_app.database, "find", return_value=[])
    def test_create_saves_unverified_college_and_campus_link(
        self, _find, _find_one, insert, update_one,
    ):
        response = self.client.post(
            "/api/directory/bengaluru-colleges",
            json={
                "name": "Example PU College",
                "category": "PU College",
                "address": "Bengaluru, Karnataka",
            },
        )

        self.assertEqual(response.status_code, 201)
        campus, directory_record = [call.args[1] for call in insert.call_args_list]
        self.assertEqual(campus["city"], "Bengaluru")
        self.assertEqual(directory_record["campus_id"], 501)
        self.assertEqual(directory_record["category"], "PU College")
        self.assertEqual(directory_record["verification_status"], "Unverified")
        self.assertIsNone(directory_record["latitude"])
        self.assertEqual(update_one.call_args.args[1], {"id": 501})

    @patch.object(campus_app.database, "update_one")
    @patch.object(campus_app.database, "find_one", side_effect=[
        {"id": 12, "campus_id": 29, "name": "Example College", "category": "Engineering"},
        {"id": 29, "name": "Example College", "city": "Bengaluru", "state": "Karnataka"},
    ])
    def test_edit_updates_directory_and_linked_campus_category(
        self, _find_one, update_one,
    ):
        response = self.client.put(
            "/api/directory/bengaluru-colleges/29",
            json={"category": "University/Degree"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["category"], "University/Degree")
        self.assertEqual(len(update_one.call_args_list), 2)
        self.assertEqual(
            update_one.call_args_list[0].args[2]["$set"]["category"],
            "University/Degree",
        )

    @patch.object(campus_app.database, "update_one")
    @patch.object(campus_app.database, "find_one", return_value={"id": 29})
    def test_archive_records_reason_and_hides_college(
        self, _find_one, update_one,
    ):
        response = self.client.post(
            "/api/directory/bengaluru-colleges/29/archive",
            json={"reason": "Reported closed; not independently verified"},
        )

        self.assertEqual(response.status_code, 200)
        updates = update_one.call_args_list[0].args[2]["$set"]
        self.assertFalse(updates["is_active"])
        self.assertEqual(updates["status"], "Archived")
        self.assertEqual(
            updates["archive_reason"],
            "Reported closed; not independently verified",
        )
        self.assertEqual(
            update_one.call_args_list[0].args[0],
            "college_directory",
        )

    @patch.object(campus_app.database, "count", return_value=47)
    @patch.object(campus_app.database, "update_one")
    @patch.object(campus_app.database, "find_one", return_value={
        "id": 29,
        "is_active": False,
        "status": "Archived",
    })
    @patch.object(campus_app, "fetch_bengaluru_colleges")
    def test_osm_sync_does_not_reactivate_archived_college(
        self, fetch_colleges, _find_one, update_one, _count,
    ):
        fetch_colleges.return_value = [{
            "name": "Abbas Khan College",
            "address": "Bengaluru, Karnataka",
            "city": "Bengaluru",
            "state": "Karnataka",
            "country": "India",
            "latitude": 12.97,
            "longitude": 77.59,
            "osm_type": "way",
            "osm_id": 421114582,
            "location_source_url": "https://www.openstreetmap.org/way/421114582",
            "licence": "OpenStreetMap ODbL",
        }]

        response = self.client.post("/api/directory/bengaluru-colleges/sync-osm")

        self.assertEqual(response.status_code, 200)
        updates = update_one.call_args.args[2]["$set"]
        self.assertNotIn("is_active", updates)
        self.assertNotIn("status", updates)

    @patch.object(campus_app.database, "count", return_value=24)
    @patch.object(campus_app.database, "insert")
    @patch.object(campus_app.database, "find_one", return_value=None)
    @patch.object(campus_app, "fetch_bengaluru_colleges")
    def test_osm_sync_does_not_add_colleges_outside_the_managed_directory(
        self, fetch_colleges, _find_one, insert, _count,
    ):
        fetch_colleges.return_value = [{
            "name": "Unlisted Institute",
            "address": "Bengaluru, Karnataka",
            "city": "Bengaluru",
            "state": "Karnataka",
            "country": "India",
            "latitude": 12.97,
            "longitude": 77.59,
            "osm_type": "way",
            "osm_id": 421114583,
            "location_source_url": "https://www.openstreetmap.org/way/421114583",
            "licence": "OpenStreetMap ODbL",
        }]

        response = self.client.post("/api/directory/bengaluru-colleges/sync-osm")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["skipped_outside_directory"], 1)
        insert.assert_not_called()


if __name__ == "__main__":
    unittest.main()
