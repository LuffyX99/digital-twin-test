import unittest

from services.infrastructure_importer import InfrastructureImporter
from services.infrastructure_optional_fields import (
    optional_fields_from_payload,
    reviewed_source_entry,
    validate_confidence,
    validate_quantity,
    validate_room_type,
    validate_sources,
)


class OptionalInfrastructureFieldTests(unittest.TestCase):
    def test_room_type_enum_is_optional_and_rejects_unknown_values(self):
        self.assertIsNone(validate_room_type(None))
        for value in ("classroom", "lab", "seminar_hall", "study_room", "other"):
            self.assertEqual(validate_room_type(value), value)
        with self.assertRaises(ValueError):
            validate_room_type("Laboratory")

    def test_quantity_is_optional_positive_integer(self):
        self.assertIsNone(validate_quantity(None))
        self.assertEqual(validate_quantity(3), 3)
        for value in (0, -1, 1.5, True, "3"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                validate_quantity(value)

    def test_confidence_is_optional_and_bounded(self):
        self.assertIsNone(validate_confidence(None))
        self.assertEqual(validate_confidence(0), 0.0)
        self.assertEqual(validate_confidence(0.75), 0.75)
        for value in (-0.1, 1.1, True, "0.5"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                validate_confidence(value)

    def test_sources_keep_url_fetch_time_and_evidence(self):
        source = {
            "url": "https://college.example.edu/rooms",
            "fetched_at": "2026-12-03T09:00:00+00:00",
            "evidence": {"wording": "Room A101, 30 seats"},
        }
        self.assertEqual(validate_sources([source]), [source])
        self.assertIsNone(validate_sources(None))
        for invalid in (
            [{"url": "http://college.example.edu", "fetched_at": None, "evidence": None}],
            [{"url": "https://college.example.edu", "fetched_at": "not-a-date", "evidence": None}],
            [{"url": "https://college.example.edu", "evidence": "missing fetch time key"}],
        ):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                validate_sources(invalid)

    def test_optional_payload_helper_does_not_add_absent_fields(self):
        self.assertEqual(optional_fields_from_payload({}, "room"), {})
        self.assertEqual(
            optional_fields_from_payload({"type": "lab", "confidence": 0.9}, "room"),
            {"type": "lab", "confidence": 0.9},
        )
        self.assertEqual(
            optional_fields_from_payload({"quantity": 4, "sources": []}, "equipment"),
            {"quantity": 4, "sources": []},
        )

    def test_reviewed_import_provenance_becomes_optional_source_entry(self):
        row = {
            "source_url": "https://college.example.edu/labs",
            "source_collected_at": "2026-12-03T09:00:00+00:00",
            "source_wording": "Applied Physics Laboratory",
            "source_locator": "PDF page 4",
            "source_content_sha256": "a" * 64,
        }
        entry = reviewed_source_entry(row)
        self.assertEqual(entry["url"], row["source_url"])
        self.assertEqual(entry["fetched_at"], row["source_collected_at"])
        self.assertEqual(entry["evidence"]["source_wording"], row["source_wording"])
        self.assertEqual(entry["evidence"]["source_locator"], row["source_locator"])
        self.assertIsNone(reviewed_source_entry({"source_url": None}))

    def test_importer_stores_only_sourced_optional_values(self):
        importer = InfrastructureImporter(database_api=None)
        common = {
            "source_url": "https://college.example.edu/facilities",
            "source_collected_at": "2026-12-03T09:00:00+00:00",
            "source_wording": "Verified source text",
            "ref": "room-1",
        }
        review = {
            "verification_method": "official_documentation",
            "reviewed_by": "admin",
            "reviewer_independent": True,
            "reviewed_at": "2026-12-03T09:05:00+00:00",
            "review_note": "Checked the cited source.",
            "source_domain_review": {"reviewer_identity": "admin", "reviewed_at": "2026-12-03T09:00:00+00:00", "evidence_checked": []},
        }
        room = importer._build_document(
            {**common, "name": "Lab 1", "room_number": "L1", "room_type": "Laboratory", "type": "lab", "capacity": 24, "confidence": 0.8},
            "room", 11, {"building": {"id": 7}, "floor": {"id": 2}}, review,
        )
        self.assertEqual(room["name"], "Lab 1")
        self.assertEqual(room["room_type"], "Laboratory")
        self.assertEqual(room["type"], "lab")
        self.assertEqual(room["capacity"], 24)
        self.assertEqual(room["sources"][0]["url"], common["source_url"])
        self.assertEqual(room["confidence"], 0.8)

        equipment = importer._build_document(
            {**common, "name": "Microscope", "equipment_type": "Optical", "quantity": None},
            "equipment", 11, {"building": {"id": 7}, "floor": {"id": 2}, "room": {"id": 3}}, review,
        )
        self.assertEqual(equipment["equipment_type"], "Optical")
        self.assertNotIn("quantity", equipment)
        self.assertEqual(equipment["sources"][0]["evidence"]["source_wording"], "Verified source text")


if __name__ == "__main__":
    unittest.main()
