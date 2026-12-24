"""Database: creates the tables and opens connections."""
import sqlite3
from pathlib import Path

DB_PATH = Path(__file__).parent / "twiggy.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS restaurants (
    id          TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    city        TEXT NOT NULL,
    cuisine     TEXT NOT NULL,
    description TEXT NOT NULL,      -- untrusted text: never sent to the AI
    lat         REAL NOT NULL,
    lng         REAL NOT NULL,
    rating      REAL NOT NULL,
    open_hours  TEXT NOT NULL,
    is_open     INTEGER NOT NULL,   -- 1 = open, 0 = closed
    price_band  INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS dishes (
    id            TEXT PRIMARY KEY,
    restaurant_id TEXT NOT NULL REFERENCES restaurants(id),
    name          TEXT NOT NULL,
    veg_type      TEXT NOT NULL,    -- veg, egg or nonveg
    jain_friendly INTEGER NOT NULL,
    spice_level   INTEGER NOT NULL,
    allergens     TEXT NOT NULL,    -- separated by ';', for example 'dairy;gluten'
    price         INTEGER NOT NULL, -- rupees
    prep_minutes  INTEGER NOT NULL,
    rating        REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS dishes_by_restaurant ON dishes(restaurant_id);
CREATE INDEX IF NOT EXISTS restaurants_by_city ON restaurants(city);
"""


def connect():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row  # lets us write row["name"]
    return conn


def query(sql, params=()):
    """Run a SELECT and return a list of dictionaries."""
    conn = connect()
    try:
        return [dict(row) for row in conn.execute(sql, params)]
    finally:
        conn.close()
