import unittest
import ast
import inspect
import textwrap
import builtins
import io
from contextlib import redirect_stdout
from unittest.mock import patch

from services.infrastructure_importer import InfrastructureImporter
from scripts import import_infrastructure


class Step24QuarantineTests(unittest.TestCase):
    def test_import_apply_gate_is_disabled(self):
        tree = ast.parse(textwrap.dedent(inspect.getsource(InfrastructureImporter.run)))
        first = tree.body[0].body[0]
        self.assertIsInstance(first, ast.If)
        self.assertIsInstance(first.test, ast.UnaryOp)
        self.assertIsInstance(first.test.op, ast.Not)
        self.assertIsInstance(first.test.operand, ast.Name)
        self.assertEqual(first.test.operand.id, "dry_run")
        self.assertNotIn("authorized", inspect.signature(InfrastructureImporter.run).parameters)

    def test_programmatic_apply_guard_precedes_any_database_api_call(self):
        class DatabaseTripwire:
            def __getattr__(self, name):
                raise AssertionError(f"database API called: {name}")

        report = InfrastructureImporter(DatabaseTripwire()).run([], dry_run=False)
        self.assertEqual(report["apply_state"], "blocked_security_authorization_unavailable")
        self.assertEqual(report["summary"]["inserted"], 0)

    def test_cli_apply_is_blocked_before_database_import_or_index_metadata(self):
        real_import = builtins.__import__
        imports = []

        def import_tripwire(name, *args, **kwargs):
            if name == "database":
                imports.append(name)
                raise AssertionError("database module imported on --apply")
            return real_import(name, *args, **kwargs)

        output = io.StringIO()
        with patch("scripts.import_infrastructure.import_indexes_ready", side_effect=AssertionError("index API called")), \
             patch("builtins.__import__", side_effect=import_tripwire), redirect_stdout(output):
            status = import_infrastructure.main([
                "--input", "must-not-be-read.json", "--review-manifest", "must-not-be-read-review.json", "--apply",
            ])
        self.assertEqual(status, 1)
        self.assertEqual(imports, [])
        self.assertIn("blocked_security_authorization_unavailable", output.getvalue())


if __name__ == "__main__":
    unittest.main()
