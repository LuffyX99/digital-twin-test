import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from services import alert_service


class AlertSourcePolicyTests(unittest.TestCase):
    @patch.object(alert_service.database, "update_one")
    @patch.object(alert_service.database, "insert")
    @patch.object(alert_service.database, "find")
    def test_simulated_emergency_and_threshold_data_never_create_alerts(
        self, find, insert, update_one
    ):
        find.side_effect = [
            [{
                "id": 1, "building_id": 1, "room_id": 1,
                "sensor_type": "Fire", "last_value": 1, "source": "Simulated",
                "status": "Online",
            }, {
                "id": 2, "building_id": 1, "room_id": 1,
                "sensor_type": "Temperature", "last_value": 99, "source": "Simulated",
                "status": "Online",
            }],
            [{"id": 1, "building_id": 1, "room_type": "Classroom", "occupancy": 0}],
            [],
            [],
        ]

        created = alert_service.evaluate_alerts()

        self.assertEqual(created, 0)
        insert.assert_not_called()
        update_one.assert_not_called()

    @patch.object(alert_service.database, "update_one")
    @patch.object(alert_service.database, "insert", return_value=7)
    @patch.object(alert_service.database, "find")
    def test_real_water_leak_sensor_creates_source_attributed_alert(
        self, find, insert, update_one
    ):
        find.side_effect = [
            [{
                "id": 3, "building_id": 1, "room_id": 1,
                "sensor_type": "Water Leak", "last_value": 1, "source": "Real",
                "external_key": "authorized-leak-1", "status": "Online",
                "last_seen_at": datetime.now(timezone.utc).replace(tzinfo=None).isoformat(),
            }],
            [{"id": 1, "building_id": 1, "room_type": "Classroom"}],
            [],
            [],
        ]
        emitted = []

        with patch.object(alert_service, "is_authorized_sensor", return_value=True):
            created = alert_service.evaluate_alerts(emitted.append)

        self.assertEqual(created, 1)
        self.assertEqual(emitted[0]["data_source"], "Real")
        self.assertEqual(emitted[0]["sensor_id"], 3)
        insert.assert_called_once()
        update_one.assert_called_once()

    @patch.object(alert_service, "is_authorized_sensor", return_value=True)
    @patch.object(alert_service.database, "update_one")
    @patch.object(alert_service.database, "insert")
    @patch.object(alert_service.database, "find")
    def test_seeded_room_device_flags_do_not_create_malfunction_alerts(
        self, find, insert, update_one, is_authorized_sensor
    ):
        find.side_effect = [
            [{
                "id": 5, "building_id": 1, "room_id": 1,
                "sensor_type": "Light Status", "last_value": 1, "source": "Real",
                "status": "Online",
                "last_seen_at": datetime.now(timezone.utc).replace(tzinfo=None).isoformat(),
            }],
            [{
                "id": 1, "building_id": 1, "room_type": "Classroom",
                "lights_on": 0,
            }],
            [],
            [],
        ]

        created = alert_service.evaluate_alerts()

        self.assertEqual(created, 0)
        insert.assert_not_called()
        update_one.assert_not_called()
        is_authorized_sensor.assert_called_once()


if __name__ == "__main__":
    unittest.main()
