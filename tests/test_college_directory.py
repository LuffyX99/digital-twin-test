import unittest
from unittest.mock import patch

import college_directory


class CollegeDirectoryTests(unittest.TestCase):
    @patch("college_directory._request_json")
    def test_search_labels_directory_data_unverified_and_exposes_provenance(self, request_json):
        request_json.side_effect = [
            {"search": [{
                "id": "Q123",
                "label": "Example University",
                "description": "A university in Example City",
            }]},
            {"entities": {
                "Q123": {
                    "claims": {
                        "P856": [{
                            "mainsnak": {"datavalue": {"value": "https://example.edu/"}},
                        }],
                    },
                },
            }},
        ]

        results = college_directory.search_colleges("Example University")

        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["entity_id"], "Q123")
        self.assertEqual(results[0]["verification_status"], "Not independently verified")
        self.assertEqual(results[0]["official_websites"], ["https://example.edu/"])
        self.assertIn("Wikidata", results[0]["directory_source"])

    @patch("college_directory._request_json")
    def test_invalid_entity_id_does_not_make_directory_request(self, request_json):
        self.assertIsNone(college_directory.get_college("not-an-entity"))
        request_json.assert_not_called()


if __name__ == "__main__":
    unittest.main()
