"""Loads the dataset into the database. Run once: python seed.py"""
import json
from pathlib import Path

import db

DATA = Path(__file__).parent / "data"


def seed():
    restaurants = json.loads((DATA / "restaurants.json").read_text())
    dishes = json.loads((DATA / "dishes.json").read_text())

    # The database stores allergens as text, so join each list: "dairy;gluten"
    for dish in dishes:
        dish["allergens"] = ";".join(dish["allergens"])

    conn = db.connect()
    conn.executescript(db.SCHEMA)
    with conn:  # save everything, or nothing if there is an error
        conn.executemany(
            """INSERT OR REPLACE INTO restaurants VALUES
               (:id, :name, :city, :cuisine, :description, :lat, :lng,
                :rating, :open_hours, :is_open, :price_band)""",
            restaurants,
        )
        conn.executemany(
            """INSERT OR REPLACE INTO dishes VALUES
               (:id, :restaurant_id, :name, :veg_type, :jain_friendly,
                :spice_level, :allergens, :price, :prep_minutes, :rating)""",
            dishes,
        )
    conn.close()
    return len(restaurants), len(dishes)


if __name__ == "__main__":
    r, d = seed()
    print(f"Loaded {r} restaurants and {d} dishes")
