import database
from services.demo_data import DEMO_CAMPUS_KEY, ensure_demo_data


if __name__ == "__main__":
    database.init_db()
    result = ensure_demo_data()
    campus = database.find_one("campuses", {"demo_seed_key": DEMO_CAMPUS_KEY})
    print(
        f"Seeded {campus['name']} (DEMO / SIMULATED), "
        f"campus id {result['campus_id']}."
    )
