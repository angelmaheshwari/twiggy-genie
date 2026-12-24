"""Database: creates the tables and opens connections."""
import sqlite3
from contextlib import contextmanager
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

CREATE TABLE IF NOT EXISTS users (
    id            TEXT PRIMARY KEY,
    email         TEXT UNIQUE,      -- empty for automated test users
    password_hash TEXT,
    diet          TEXT NOT NULL,
    allergens     TEXT NOT NULL,    -- separated by ';'
    budget        INTEGER NOT NULL, -- usual limit for one order, in rupees
    city          TEXT NOT NULL,
    address       TEXT NOT NULL,
    lat           REAL NOT NULL,
    lng           REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS tokens (
    token_hash TEXT PRIMARY KEY,    -- we never store the token itself
    user_id    TEXT NOT NULL REFERENCES users(id),
    expires_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS cart_items (
    user_id  TEXT NOT NULL REFERENCES users(id),
    dish_id  TEXT NOT NULL REFERENCES dishes(id),
    quantity INTEGER NOT NULL,
    PRIMARY KEY (user_id, dish_id)
);
CREATE TABLE IF NOT EXISTS confirmations (
    id         TEXT PRIMARY KEY,
    user_id    TEXT NOT NULL REFERENCES users(id),
    snapshot   TEXT NOT NULL,       -- exactly what the user was shown
    expires_at REAL NOT NULL,
    used       INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS orders (
    id            TEXT PRIMARY KEY,
    user_id       TEXT NOT NULL REFERENCES users(id),
    restaurant_id TEXT NOT NULL REFERENCES restaurants(id),
    total         INTEGER NOT NULL,
    address       TEXT NOT NULL,
    eta_minutes   INTEGER NOT NULL,
    placed_at     REAL NOT NULL,
    cancelled     INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS order_items (
    order_id TEXT NOT NULL REFERENCES orders(id),
    dish_id  TEXT NOT NULL REFERENCES dishes(id),
    name     TEXT NOT NULL,         -- copied, so old orders never change
    price    INTEGER NOT NULL,
    quantity INTEGER NOT NULL,
    PRIMARY KEY (order_id, dish_id)
);
CREATE INDEX IF NOT EXISTS orders_by_user ON orders(user_id);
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


@contextmanager
def transaction():
    """A group of changes that all succeed together or are all undone."""
    conn = connect()
    conn.isolation_level = None  # we control the start and end ourselves
    try:
        conn.execute("BEGIN IMMEDIATE")
        yield conn
        conn.execute("COMMIT")
    except BaseException:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()
