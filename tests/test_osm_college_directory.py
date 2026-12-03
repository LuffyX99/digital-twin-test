import io
import json
import unittest
from unittest.mock import patch

from services.osm_college_directory import fetch_bengaluru_colleges


class OpenStreetMapCollegeDirectoryTests(unittest.TestCase):
    @patch("services.osm_college_directory.urlopen")
    def test_only_bengaluru_college_listings_with_odbl_provenance_are_returned(self, urlopen):
        response_data = [
            {
                "category": "amenity",
                "type": "college",
                "name": "Example College",
                "osm_type": "way",
                "osm_id": 321,
                "lat": "12.9716",
                "lon": "77.5946",
                "display_name": "Example College, Bengaluru, Karnataka, India",
                "address": {"city": "Bengaluru", "state": "Karnataka", "country": "India"},
                "licence": "Data © OpenStreetMap contributors, ODbL 1.0",
                "extratags": {"website": "https://example.edu"},
            },
            {
                "category": "amenity",
                "type": "college",
                "name": "Other City College",
                "osm_type": "node",
                "osm_id": 322,
                "lat": "12.9716",
                "lon": "77.5946",
                "display_name": "Other City College, Mysuru, Karnataka, India",
                "address": {"city": "Mysuru", "state": "Karnataka", "country": "India"},
                "licence": "Data © OpenStreetMap contributors, ODbL 1.0",
            },
            {
                "category": "amenity",
                "type": "college",
                "name": "Example College Hostel",
                "osm_type": "node",
                "osm_id": 323,
                "lat": "12.9716",
                "lon": "77.5946",
                "display_name": "Example College Hostel, Bengaluru, Karnataka, India",
                "address": {"city": "Bengaluru", "state": "Karnataka", "country": "India"},
                "licence": "Data © OpenStreetMap contributors, ODbL 1.0",
            },
        ]
        urlopen.return_value.__enter__.return_value = io.BytesIO(
            json.dumps(response_data).encode("utf-8"),
        )

        results = fetch_bengaluru_colleges()

        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["name"], "Example College")
        self.assertEqual(results[0]["osm_id"], 321)
        self.assertEqual(results[0]["location_source_url"], "https://www.openstreetmap.org/way/321")
        self.assertEqual(results[0]["website"], "https://example.edu")


if __name__ == "__main__":
    unittest.main()
