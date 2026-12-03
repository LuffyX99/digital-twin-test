import os
import unittest
from unittest.mock import patch

from werkzeug.security import check_password_hash

import app as campus_app
import database


class SecureBootstrapTests(unittest.TestCase):
    def test_development_secret_is_generated_when_unset(self):
        with patch.dict(os.environ, {"SECRET_KEY": "", "FLASK_ENV": "development"}):
            first = campus_app._resolve_secret_key()
            second = campus_app._resolve_secret_key()

        self.assertNotEqual(first, second)
        self.assertGreaterEqual(len(first), 32)

    def test_production_requires_configured_secret(self):
        with patch.dict(os.environ, {"SECRET_KEY": "", "FLASK_ENV": "production"}):
            with self.assertRaisesRegex(RuntimeError, "SECRET_KEY"):
                campus_app._resolve_secret_key()

    def test_initial_administrator_is_not_created_without_explicit_credentials(self):
        with patch.dict(os.environ, {
            "INITIAL_ADMIN_USERNAME": "",
            "INITIAL_ADMIN_PASSWORD": "",
        }), patch.object(database, "db") as db:
            db.users.find_one.return_value = None

            database._ensure_user_bootstrap()

        db.users.update_one.assert_not_called()

    def test_initial_administrator_requires_both_credentials(self):
        with patch.dict(os.environ, {
            "INITIAL_ADMIN_USERNAME": "first-admin",
            "INITIAL_ADMIN_PASSWORD": "",
        }), patch.object(database, "db"):
            with self.assertRaisesRegex(RuntimeError, "Set both"):
                database._ensure_user_bootstrap()

    def test_initial_administrator_password_is_hashed(self):
        password = "a-unique-password-123"
        with patch.dict(os.environ, {
            "INITIAL_ADMIN_USERNAME": "first-admin",
            "INITIAL_ADMIN_PASSWORD": password,
        }), patch.object(database, "db") as db, patch.object(
            database, "next_id", return_value=1
        ):
            db.users.find_one.return_value = None

            database._ensure_user_bootstrap()

        inserted = db.users.update_one.call_args.args[1]["$setOnInsert"]
        self.assertEqual(inserted["username"], "first-admin")
        self.assertEqual(inserted["role"], "Administrator")
        self.assertTrue(check_password_hash(inserted["password_hash"], password))


if __name__ == "__main__":
    unittest.main()
