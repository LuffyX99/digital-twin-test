import unittest
from unittest.mock import patch

from services.iot_pipeline import ingest_reading


class SensorCollegeBindingTests(unittest.TestCase):
    @patch("services.iot_pipeline.verified_location", return_value=None)
    @patch("services.iot_pipeline.database.insert")
    def test_unverified_college_location_cannot_register_a_real_sensor(
        self, insert, verified_location
    ):
        payload = {
            "sensor_key": "test-sensor-1",
            "college_entity_id": "Q123",
            "sensor_type": "Temperature",
            "value": 24.5,
            "building_id": 45,
        }

        with self.assertRaisesRegex(ValueError, "verified college"):
            ingest_reading(payload)

        verified_location.assert_called_once_with(45, "Q123")
        insert.assert_not_called()

    @patch("services.iot_pipeline.verified_location")
    @patch("services.iot_pipeline.database.update_one")
    @patch("services.iot_pipeline.database.insert")
    @patch("services.iot_pipeline.database.find_one", return_value=None)
    def test_offline_registration_does_not_create_a_reading_or_fake_value(
        self, find_one, insert, update_one, verified_location
    ):
        verified_location.return_value = {"campus": {"id": 8}}
        inserted = {}

        def capture_insert(collection, document):
            inserted["collection"] = collection
            inserted["document"] = document
            return 45

        insert.side_effect = capture_insert
        result = ingest_reading({
            "sensor_key": "authorized-sensor",
            "college_entity_id": "Q123",
            "sensor_type": "Light Status",
            "building_id": 45,
            "room_id": 7,
            "status": "Offline",
        }, allow_registration=True)

        self.assertEqual(result["status"], "Offline")
        self.assertEqual(inserted["collection"], "sensors")
        self.assertIsNone(inserted["document"]["last_value"])
        self.assertIsNone(inserted["document"]["last_seen_at"])
        insert.assert_called_once()
        update_one.assert_not_called()
        find_one.assert_called_once()

    @patch("services.iot_pipeline.verified_location", return_value={"campus": {"id": 8}})
    @patch("services.iot_pipeline.database.insert")
    @patch("services.iot_pipeline.database.find_one", return_value=None)
    def test_unregistered_sensor_cannot_start_ingesting_readings(
        self, find_one, insert, verified_location
    ):
        with self.assertRaisesRegex(ValueError, "not registered"):
            ingest_reading({
                "sensor_key": "unknown-sensor",
                "college_entity_id": "Q123",
                "sensor_type": "Temperature",
                "value": 24.5,
                "building_id": 45,
                "room_id": 7,
            })

        insert.assert_not_called()
        find_one.assert_called_once()
        self.assertEqual(verified_location.call_count, 2)


if __name__ == "__main__":
    unittest.main()
