"""Loads the dataset into the database. Safe to run again: python seed.py"""
import json
from pathlib import Path

import accounts
import db

DATA = Path(__file__).parent / "data"


def seed():
    restaurants = json.loads((DATA / "restaurants.json").read_text())
    dishes = json.loads((DATA / "dishes.json").read_text())

    # The database stores allergens as text, so join each list: "dairy;gluten"
    for dish in dishes:
        dish["allergens"] = ";".join(dish["allergens"])
        dish["jain_friendly"] = int(dish["jain_friendly"])  # True/False -> 1/0
    for restaurant in restaurants:
        restaurant["is_open"] = int(restaurant["is_open"])

    db.create_tables()
    with db.transaction() as conn:
        conn.executemany(
            """INSERT INTO restaurants VALUES
               (:id, :name, :city, :cuisine, :description, :lat, :lng,
                :rating, :open_hours, :is_open, :price_band)
               ON CONFLICT DO NOTHING""",
            restaurants,
        )
        conn.executemany(
            """INSERT INTO dishes VALUES
               (:id, :restaurant_id, :name, :veg_type, :jain_friendly,
                :spice_level, :allergens, :price, :prep_minutes, :rating)
               ON CONFLICT DO NOTHING""",
            dishes,
        )
    return len(restaurants), len(dishes)


# Public test logins, listed in the README so anyone can try the app
DEMO_PASSWORD = "twiggy-demo"
DEMO_USERS = {
    "veg@twiggy.test": ("veg", ["peanut"], "Bengaluru", 500),
    "jain@twiggy.test": ("jain", [], "Mumbai", 400),
    "nonveg@twiggy.test": ("nonveg", ["shellfish"], "Hyderabad", 2500),
}


def seed_demo_users():
    for email, profile in DEMO_USERS.items():
        try:
            accounts.create_user(accounts.clean_profile(*profile), email, DEMO_PASSWORD)
        except ValueError:
            pass  # already there from an earlier run


if __name__ == "__main__":
    r, d = seed()
    place = "Postgres" if db.DATABASE_URL else "SQLite"
    print(f"Loaded {r} restaurants and {d} dishes into {place}")
    seed_demo_users()
    print(f"Test logins ready: {', '.join(DEMO_USERS)}")
