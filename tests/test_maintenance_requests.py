import unittest
from unittest.mock import patch

import app as campus_app


class MaintenanceRequestWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.request = {
            "id": 41,
            "campus_id": 7,
            "building_id": 12,
            "status": "Assigned",
            "assigned_to": "faculty",
        }

    @patch.object(campus_app.database, "insert")
    @patch.object(campus_app.database, "find_one")
    @patch.object(campus_app.database, "update_one")
    def test_assigned_faculty_can_request_completion_with_remarks(self, update_one, find_one, insert):
        updated_record = {**self.request, "status": "Resolved", "resolution_note": "Repaired and tested"}
        find_one.return_value = updated_record

        updated, error = campus_app._apply_maintenance_update(
            self.request,
            {"status": "Resolved", "remarks": "Repaired and tested"},
            "faculty",
            "Faculty",
        )

        self.assertIsNone(error)
        self.assertEqual(updated["status"], "Resolved")
        update_one.assert_called_once()
        self.assertEqual(insert.call_args.args[1]["event_type"], "status_changed")
        self.assertEqual(insert.call_args.args[1]["actor"], "faculty")

    @patch.object(campus_app.database, "update_one")
    def test_faculty_cannot_close_a_request(self, update_one):
        updated, error = campus_app._apply_maintenance_update(
            {**self.request, "status": "Resolved"},
            {"status": "Closed", "remarks": "Verified"},
            "faculty",
            "Faculty",
        )

        self.assertIsNone(updated)
        self.assertEqual(error[1], 403)
        update_one.assert_not_called()

    @patch.object(campus_app.database, "insert")
    @patch.object(campus_app.database, "find_one")
    @patch.object(campus_app.database, "update_one")
    def test_administrator_close_requires_resolved_request_and_verification_note(
        self, update_one, find_one, insert,
    ):
        resolved_request = {**self.request, "status": "Resolved"}
        find_one.return_value = {**resolved_request, "status": "Closed"}

        updated, error = campus_app._apply_maintenance_update(
            resolved_request,
            {"status": "Closed", "remarks": "Repair verified"},
            "Admin",
            "Administrator",
        )

        self.assertIsNone(error)
        self.assertEqual(updated["status"], "Closed")
        self.assertTrue(update_one.call_args.args[2]["$set"]["completion_verified_at"])
        self.assertEqual(update_one.call_args.args[2]["$set"]["verified_by"], "Admin")
        self.assertEqual(insert.call_args.args[1]["event_type"], "status_changed")


if __name__ == "__main__":
    unittest.main()
