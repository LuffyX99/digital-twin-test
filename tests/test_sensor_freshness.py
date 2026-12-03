import unittest
from datetime import datetime, timedelta, timezone

from services.college_integration import is_fresh_sensor


class SensorFreshnessTests(unittest.TestCase):
    def test_only_recent_online_numeric_readings_are_fresh(self):
        now = datetime.now(timezone.utc)
        recent = {
            "status": "Online",
            "last_value": 23.5,
            "last_seen_at": (now - timedelta(seconds=20)).isoformat(),
        }
        stale = {
            **recent,
            "last_seen_at": (now - timedelta(seconds=91)).isoformat(),
        }
        offline = {**recent, "status": "Offline"}
        missing_value = {**recent, "last_value": None}

        self.assertTrue(is_fresh_sensor(recent, now=now, max_age_seconds=90))
        self.assertFalse(is_fresh_sensor(stale, now=now, max_age_seconds=90))
        self.assertFalse(is_fresh_sensor(offline, now=now, max_age_seconds=90))
        self.assertFalse(is_fresh_sensor(missing_value, now=now, max_age_seconds=90))


if __name__ == "__main__":
    unittest.main()
