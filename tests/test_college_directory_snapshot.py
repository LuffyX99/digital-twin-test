import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from pymongo.errors import ServerSelectionTimeoutError

from services.college_directory_snapshot import (
    ACTIVE_DIRECTORY_QUERY,
    CAMPUS_PROJECTION,
    DIRECTORY_PROJECTION,
    EXPECTED_DIRECTORY_COUNT,
    MongoSnapshotReader,
    SnapshotReadError,
    capture_mongo_snapshot,
    capture_snapshot,
    save_snapshot_new,
    snapshot_hash,
)


class FakeReader:
    def __init__(self, directory, campuses):
        self.directory = directory
        self.campuses = campuses
        self.read_calls = []

    def read_active_directory(self):
        self.read_calls.append(("directory",))
        return list(self.directory)

    def read_campuses_by_ids(self, campus_ids):
        self.read_calls.append(("campuses", tuple(campus_ids)))
        wanted = set(campus_ids)
        return [campus for campus in self.campuses if campus.get("id") in wanted]


def make_rows(count=EXPECTED_DIRECTORY_COUNT):
    directory = []
    campuses = []
    for offset in range(count):
        directory_id = 100 + offset
        campus_id = 11 + offset
        directory.append({
            "id": directory_id,
            "campus_id": campus_id,
            "name": f"College {offset + 1}",
            "category": "Engineering",
        })
        campuses.append({
            "id": campus_id,
            "name": f"Campus {offset + 1}",
            "verification_status": "Unverified",
            "data_classification": "unverified_directory",
        })
    return directory, campuses


class FakeCursor(list):
    def sort(self, key, direction):
        return FakeCursor(sorted(self, key=lambda row: row.get(key, 0), reverse=direction < 0))


class FakeMongoCollection:
    def __init__(self, documents, calls):
        self.documents = documents
        self.calls = calls

    def find(self, query, projection):
        self.calls.append(("find", query, projection))
        if "city" in str(query):
            return FakeCursor(self.documents["college_directory"])
        campus_ids = set(query["id"]["$in"])
        return FakeCursor([row for row in self.documents["campuses"] if row.get("id") in campus_ids])


class FakeMongoDatabase:
    def __init__(self, directory, campuses):
        self.calls = []
        self.documents = {"college_directory": directory, "campuses": campuses}

    def __getitem__(self, collection):
        return FakeMongoCollection(self.documents, self.calls)


class CollegeDirectorySnapshotTests(unittest.TestCase):
    def setUp(self):
        self.directory, self.campuses = make_rows()
        self.reader = FakeReader(self.directory, self.campuses)
        self.generated_at = datetime(2026, 11, 28, 12, 30, tzinfo=timezone.utc)

    def test_captures_exactly_24_valid_directory_entries(self):
        snapshot = capture_snapshot(self.reader, generated_at=self.generated_at)

        self.assertEqual(snapshot.expected_directory_count, 24)
        self.assertEqual(snapshot.observed_directory_count, 24)
        self.assertEqual(len(snapshot.entries), 24)
        self.assertTrue(all(entry.mapping_status == "resolved" for entry in snapshot.entries))
        self.assertFalse(any(issue.code == "unexpected_directory_count" for issue in snapshot.issues))

    def test_keeps_directory_ids_separate_from_campus_ids(self):
        snapshot = capture_snapshot(self.reader, generated_at=self.generated_at)
        first = snapshot.entries[0]

        self.assertEqual(first.directory_id, 100)
        self.assertEqual(first.campus_id, 11)
        self.assertNotEqual(first.directory_id, first.campus_id)
        self.assertEqual(first.institution_name, "College 1")
        self.assertEqual(first.category, "Engineering")
        self.assertEqual(first.campus_name, "Campus 1")

    def test_missing_campus_record_is_reported(self):
        reader = FakeReader(self.directory, self.campuses[:-1])

        snapshot = capture_snapshot(reader, generated_at=self.generated_at)

        entry = next(row for row in snapshot.entries if row.directory_id == 123)
        self.assertEqual(entry.mapping_status, "campus_record_not_found")
        self.assertIn("campus_record_not_found", entry.issues)
        self.assertTrue(any(issue.code == "unexpected_directory_count" for issue in snapshot.issues) is False)

    def test_missing_campus_link_is_reported(self):
        directory = [dict(row) for row in self.directory]
        directory[0].pop("campus_id")

        snapshot = capture_snapshot(FakeReader(directory, self.campuses), generated_at=self.generated_at)

        entry = next(row for row in snapshot.entries if row.directory_id == 100)
        self.assertIsNone(entry.campus_id)
        self.assertEqual(entry.mapping_status, "missing_campus_link")
        self.assertIn("missing_campus_link", entry.issues)
        self.assertIn("missing_campus_link", {issue.code for issue in snapshot.issues})

    def test_duplicate_directory_id_and_duplicate_campus_mapping_are_ambiguous(self):
        directory = list(self.directory)
        duplicate_id = dict(directory[1])
        duplicate_id["campus_id"] = 500
        directory.append(duplicate_id)
        duplicate_mapping = dict(directory[2])
        duplicate_mapping["id"] = 900
        duplicate_mapping["campus_id"] = directory[3]["campus_id"]
        directory.append(duplicate_mapping)
        campuses = list(self.campuses) + [{
            "id": 500,
            "name": "Other campus",
            "verification_status": "Unverified",
            "data_classification": "unverified_directory",
        }]

        snapshot = capture_snapshot(FakeReader(directory, campuses), generated_at=self.generated_at)

        self.assertIn("duplicate_directory_id", {issue.code for issue in snapshot.issues})
        self.assertIn("duplicate_campus_mapping", {issue.code for issue in snapshot.issues})
        self.assertEqual(
            next(row for row in snapshot.entries if row.directory_id == 101).mapping_status,
            "ambiguous",
        )
        self.assertEqual(
            next(row for row in snapshot.entries if row.directory_id == 900).mapping_status,
            "ambiguous",
        )

    def test_duplicate_campus_document_ids_are_reported(self):
        campuses = list(self.campuses) + [dict(self.campuses[0])]

        snapshot = capture_snapshot(FakeReader(self.directory, campuses), generated_at=self.generated_at)

        self.assertIn("duplicate_campus_id", {issue.code for issue in snapshot.issues})
        self.assertEqual(snapshot.entries[0].mapping_status, "ambiguous")

    def test_unverified_campus_identity_is_preserved_without_promotion(self):
        snapshot = capture_snapshot(self.reader, generated_at=self.generated_at)
        entry = snapshot.entries[0]

        self.assertEqual(entry.campus_identity_status, "Unverified")
        self.assertEqual(entry.campus_identity_classification, "unverified_directory")
        self.assertIn("campus_identity_unverified", entry.issues)
        self.assertFalse(any(row.campus_identity_status == "Verified" for row in snapshot.entries))

    def test_mongo_adapter_uses_only_projected_find_operations(self):
        database = FakeMongoDatabase(self.directory, self.campuses)
        reader = MongoSnapshotReader(database)

        snapshot = capture_snapshot(reader, generated_at=self.generated_at)

        self.assertEqual(len(snapshot.entries), 24)
        self.assertEqual([call[0] for call in database.calls], ["find", "find"])
        self.assertEqual(database.calls[0][1], ACTIVE_DIRECTORY_QUERY)
        self.assertEqual(database.calls[0][2], DIRECTORY_PROJECTION)
        self.assertEqual(database.calls[1][2], CAMPUS_PROJECTION)
        # Fake collections expose no insert/update/delete/index methods. A call to
        # one would fail the test immediately.

    def test_snapshot_digest_is_consistent_and_saved_file_is_create_only(self):
        snapshot = capture_snapshot(self.reader, generated_at=self.generated_at)

        self.assertEqual(snapshot.sha256, snapshot_hash(snapshot))
        payload = json.loads(snapshot.to_json())
        self.assertEqual(snapshot.sha256, snapshot_hash(payload))
        with tempfile.TemporaryDirectory() as temp_dir:
            target = Path(temp_dir) / "snapshot.json"
            save_snapshot_new(target, snapshot)
            before = target.read_bytes()
            with self.assertRaises(FileExistsError):
                save_snapshot_new(target, snapshot)
            self.assertEqual(target.read_bytes(), before)

    def test_unexpected_entry_count_is_reported(self):
        directory, campuses = make_rows(23)

        snapshot = capture_snapshot(
            FakeReader(directory, campuses), generated_at=self.generated_at,
        )

        self.assertIn("unexpected_directory_count", {issue.code for issue in snapshot.issues})

    def test_unavailable_mongodb_is_reported_and_client_is_closed(self):
        class BrokenDatabase:
            def __getitem__(self, _name):
                raise ServerSelectionTimeoutError("MongoDB unavailable")

        class Client:
            closed = False

            def __getitem__(self, _name):
                return BrokenDatabase()

            def close(self):
                self.closed = True

        client = Client()

        with self.assertRaisesRegex(SnapshotReadError, "MongoDB unavailable"):
            capture_mongo_snapshot(client_factory=lambda *_args, **_kwargs: client)

        self.assertTrue(client.closed)


if __name__ == "__main__":
    unittest.main()
