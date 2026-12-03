import unittest

from scripts.migrate_optional_infrastructure_fields import apply_migration, inspect_migration


class UpdateResult:
    def __init__(self, modified_count):
        self.modified_count = modified_count


class FakeCollection:
    def __init__(self, documents):
        self.documents = [dict(document) for document in documents]
        self.indexes = {"_id_": {"key": [("_id", 1)], "unique": True}}

    def count_documents(self, query):
        if not query:
            return len(self.documents)
        field, condition = next(iter(query.items()))
        if isinstance(condition, dict) and "$exists" in condition:
            exists = condition["$exists"]
            return sum((field in document) == exists for document in self.documents)
        return sum(document.get(field) == condition for document in self.documents)

    def find(self, query, projection):
        result = []
        for document in self.documents:
            item = dict(document)
            for field, include in projection.items():
                if include == 0:
                    item.pop(field, None)
                elif include == 1 and field not in item:
                    item.pop(field, None)
            result.append(item)
        return result

    def index_information(self):
        return self.indexes

    def create_index(self, keys, name, unique):
        self.indexes[name] = {"key": keys, "unique": unique}
        return name

    def update_many(self, query, update):
        field, condition = next(iter(query.items()))
        value_field, value = next(iter(update["$set"].items()))
        modified = 0
        for document in self.documents:
            if condition.get("$exists") is False and field not in document:
                document[value_field] = value.copy() if isinstance(value, list) else value
                modified += 1
        return UpdateResult(modified)


class FakeDatabase:
    def __init__(self):
        self.collections = {
            "buildings": FakeCollection([]),
            "floors": FakeCollection([]),
            "rooms": FakeCollection([
                {"id": 1, "building_id": 7, "name": "Lab A", "type": "lab", "sources": [{"url": "https://example.edu", "fetched_at": None, "evidence": "Existing"}]},
                {"id": 2, "building_id": 7, "name": "Lab A"},
            ]),
            "equipment": FakeCollection([
                {"id": 1, "building_id": 7, "name": "Microscope", "equipment_type": "Optical", "quantity": 4},
            ]),
        }

    def __getitem__(self, name):
        return self.collections[name]


class OptionalInfrastructureMigrationTests(unittest.TestCase):
    def test_dry_run_is_read_only_and_reports_duplicate_groups(self):
        database = FakeDatabase()
        before = [dict(document) for document in database["rooms"].documents]
        plan = inspect_migration(database)
        self.assertEqual(database["rooms"].documents, before)
        self.assertEqual(plan["collections"]["rooms"]["missing_fields"]["type"], 1)
        self.assertEqual(
            plan["collections"]["rooms"]["duplicates"]["building_id,name"][0]["count"],
            2,
        )
        self.assertTrue(all(not index["unique"] for index in plan["indexes"].values()))

    def test_second_apply_changes_nothing_and_preserves_existing_values(self):
        database = FakeDatabase()
        first = apply_migration(database)
        self.assertGreater(first["added_fields"]["rooms"]["sources"], 0)
        self.assertEqual(first["created_non_unique_indexes"], [
            "optional_room_type_non_unique", "optional_equipment_quantity_non_unique",
        ])
        self.assertEqual(database["rooms"].documents[0]["type"], "lab")
        self.assertEqual(database["rooms"].documents[0]["sources"][0]["evidence"], "Existing")
        second = apply_migration(database)
        self.assertTrue(all(
            count == 0
            for collection_fields in second["added_fields"].values()
            for count in collection_fields.values()
        ))
        self.assertEqual(second["created_non_unique_indexes"], [])
        self.assertEqual(database["equipment"].documents[0]["quantity"], 4)
        self.assertIsNone(database["equipment"].documents[0]["confidence"])


if __name__ == "__main__":
    unittest.main()
