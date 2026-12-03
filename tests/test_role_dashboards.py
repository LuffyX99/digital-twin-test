import unittest
from unittest.mock import patch
from types import SimpleNamespace

from werkzeug.security import generate_password_hash

import app as campus_app


class RoleDashboardTests(unittest.TestCase):
    def _client_as(self, role, username, display_name=None):
        client = campus_app.app.test_client()
        with client.session_transaction() as session:
            session["user"] = username
            session["role"] = role
            if display_name:
                session["display_name"] = display_name
        return client

    def test_student_role_and_dashboard_are_disabled(self):
        client = self._client_as("Student", "student")

        self.assertNotEqual(client.get("/dashboard").status_code, 200)
        self.assertEqual(client.get("/api/academic/student/dashboard").status_code, 404)

    def test_faculty_dashboard_has_roster_and_isolated_student_api_is_forbidden(self):
        client = self._client_as("Faculty", "faculty")

        page = client.get("/dashboard")
        response = client.get("/api/academic/faculty/dashboard")
        data = response.get_json()

        self.assertEqual(page.status_code, 200)
        self.assertIn(b"Faculty Dashboard", page.data)
        self.assertIn(b"At Risk Students", page.data)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(data["summary"]["student_count"], 4)
        self.assertEqual(data["summary"]["at_risk_count"], 3)
        self.assertEqual(len(data["students"]), 4)
        self.assertEqual(client.get("/api/academic/student/dashboard").status_code, 404)

    def test_disabled_student_cannot_access_faculty_or_admin_endpoints(self):
        client = self._client_as("Student", "student")

        self.assertEqual(client.get("/api/academic/faculty/dashboard").status_code, 403)
        self.assertEqual(client.get("/api/admin/management/users").status_code, 403)
        self.assertEqual(client.get("/admin/buildings").status_code, 403)
        self.assertEqual(client.get("/admin/campus-model").status_code, 403)

    def test_admin_dashboard_uses_admin_identity_and_exposes_labeled_demo_metrics(self):
        client = self._client_as(
            "Administrator", "Admin", "Campus Administrator",
        )

        page = client.get("/dashboard")
        model = client.get("/admin/campus-model")
        overview = client.get("/api/admin/overview").get_json()

        self.assertEqual(page.status_code, 200)
        self.assertEqual(model.status_code, 200)
        self.assertIn(b"Campus 3D Model", model.data)
        self.assertIn(b"DEMO / SIMULATED", model.data)
        self.assertIn(b"Campus Administrator", page.data)
        self.assertNotIn(b"Chethan", page.data)
        self.assertEqual(overview["demo_campus"]["data_source"], "DEMO / SIMULATED")
        self.assertEqual(overview["demo_campus"]["metrics"]["students"], 4)
        self.assertGreater(overview["demo_campus"]["metrics"]["buildings"], 0)

    def test_admin_dashboard_links_to_selected_college_registration_workspace(self):
        campuses = campus_app.database.find(
            "campuses", campus_app._bengaluru_college_query(), limit=1,
        )
        if not campuses:
            self.skipTest("No Bengaluru college records are configured.")
        campus_id = campuses[0]["id"]
        client = self._client_as("Administrator", "Admin")
        with client.session_transaction() as session:
            session["campus_id"] = campus_id

        dashboard = client.get("/dashboard")
        registration_page = client.get(f"/campus/{campus_id}")

        self.assertEqual(dashboard.status_code, 200)
        self.assertIn(b"Register infrastructure for this college", dashboard.data)
        self.assertIn(f"/campus/{campus_id}#infrastructure-editor".encode(), dashboard.data)
        self.assertEqual(registration_page.status_code, 200)
        self.assertIn(b'id="infrastructure-editor"', registration_page.data)
        self.assertIn(b"Save Building", registration_page.data)

    def test_automated_infrastructure_import_is_admin_only(self):
        admin = self._client_as("Administrator", "Admin")
        faculty = self._client_as("Faculty", "faculty")

        self.assertEqual(admin.get("/admin/infrastructure-import").status_code, 200)
        self.assertEqual(faculty.get("/admin/infrastructure-import").status_code, 403)
        self.assertEqual(faculty.get("/api/admin/infrastructure-import/colleges").status_code, 403)

    def test_admin_import_inventory_reads_registered_colleges(self):
        client = self._client_as("Administrator", "Admin")
        response = client.get("/api/admin/infrastructure-import/colleges")
        payload = response.get_json()

        self.assertEqual(response.status_code, 200, payload)
        self.assertEqual(payload["snapshot"]["observed_count"], 24)
        self.assertEqual(len(payload["colleges"]), 24)

    @patch.object(campus_app.database, "upsert_one")
    @patch.object(campus_app.database, "next_id", return_value=912)
    def test_source_collection_metadata_is_saved_as_unverified_and_idempotently_keyed(self, _next_id, upsert):
        batch = SimpleNamespace(batch_id="test-batch", college=lambda directory_id: {"campus_id": 6})
        source = {
            "source_id": "source-1", "source_url": "https://college.example.edu/facilities",
            "canonical_url": "https://college.example.edu/facilities", "source_domain": "college.example.edu",
            "source_type_claim": "website", "domain_relationship_claim": "unreviewed",
            "last_checked_at": "2026-11-28T10:00:00Z", "content_sha256": "a" * 64,
            "content_type": "text/html", "last_final_url": "https://college.example.edu/facilities",
        }

        with patch.object(campus_app, "infrastructure_source_domain_review_map", return_value={}):
            record = campus_app._persist_infrastructure_source_record(
                batch, 3, source, collection_status="Source Collected",
            )

        self.assertEqual(record["status"], "Source Collected")
        self.assertEqual(record["data_completeness_status"], "Pending Review")
        self.assertEqual(record["verification_status"], "Pending Review")
        self.assertEqual(record["data_classification"], "research_candidate")
        self.assertEqual(record["campus_id"], 6)
        self.assertEqual(upsert.call_count, 1)
        self.assertEqual(upsert.call_args.args[1], {"source_key": record["source_key"]})
        self.assertIn("$setOnInsert", upsert.call_args.args[2])

    @patch.object(campus_app.database, "insert", side_effect=[301, 302])
    @patch.object(campus_app.database, "find_one")
    def test_admin_cannot_create_student_account(
        self, find_one, insert,
    ):
        client = self._client_as("Administrator", "Admin")

        response = client.post("/api/admin/users", json={
            "username": "new.student",
            "display_name": "New Demo Student",
            "role": "Student",
            "password": "a-strong-password-2026",
            "course": "BSc Computer Science",
            "semester": 2,
        })

        self.assertEqual(response.status_code, 400)

    @patch.object(campus_app.database, "find_one")
    def test_inactive_accounts_cannot_log_in(self, find_one):
        find_one.return_value = {
            "username": "disabled-user",
            "role": "Student",
            "status": "Inactive",
            "password_hash": generate_password_hash("valid-password"),
        }
        client = campus_app.app.test_client()

        response = client.post("/login", data={
            "username": "disabled-user",
            "password": "valid-password",
        })

        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Invalid username or password", response.data)


if __name__ == "__main__":
    unittest.main()
