"""Database: SQLite on a laptop, Postgres (Neon) when DATABASE_URL is set."""
import atexit
import os
import re
import sqlite3
from contextlib import contextmanager
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()  # reads secrets from the .env file, if there is one
DATABASE_URL = os.getenv("DATABASE_URL", "")
DB_PATH = Path(__file__).parent / "twiggy.db"
PG_SCHEMA = "public"  # the tests switch this, so they never touch real data
_pool = None

SCHEMA = """
CREATE TABLE IF NOT EXISTS restaurants (
    id          TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    city        TEXT NOT NULL,
    cuisine     TEXT NOT NULL,
    description TEXT NOT NULL,      -- untrusted text: never sent to the AI
    lat         DOUBLE PRECISION NOT NULL,
    lng         DOUBLE PRECISION NOT NULL,
    rating      DOUBLE PRECISION NOT NULL,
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
    rating        DOUBLE PRECISION NOT NULL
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
    lat           DOUBLE PRECISION NOT NULL,
    lng           DOUBLE PRECISION NOT NULL
);
CREATE TABLE IF NOT EXISTS tokens (
    token_hash TEXT PRIMARY KEY,    -- we never store the token itself
    user_id    TEXT NOT NULL REFERENCES users(id),
    expires_at DOUBLE PRECISION NOT NULL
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
    expires_at DOUBLE PRECISION NOT NULL,
    used       INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS orders (
    id            TEXT PRIMARY KEY,
    user_id       TEXT NOT NULL REFERENCES users(id),
    restaurant_id TEXT NOT NULL REFERENCES restaurants(id),
    total         INTEGER NOT NULL,
    address       TEXT NOT NULL,
    eta_minutes   INTEGER NOT NULL,
    placed_at     DOUBLE PRECISION NOT NULL,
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
CREATE TABLE IF NOT EXISTS chats (
    user_id  TEXT PRIMARY KEY REFERENCES users(id),
    messages TEXT NOT NULL          -- the conversation with Genie, as JSON
);
CREATE INDEX IF NOT EXISTS orders_by_user ON orders(user_id);
"""


class PostgresConnection:
    """Lets the same SQL run on both databases.

    We write values as ? or :name (SQLite style). Postgres wants %s or %(name)s.
    """

    def __init__(self, conn):
        self.conn = conn

    @staticmethod
    def translate(sql):
        sql = sql.replace("%", "%%").replace("?", "%s")
        return re.sub(r":(\w+)", r"%(\1)s", sql)

    def execute(self, sql, params=()):
        return self.conn.execute(self.translate(sql), params)

    def executemany(self, sql, rows):
        with self.conn.cursor() as cursor:
            cursor.executemany(self.translate(sql), rows)


def postgres_pool():
    """Keep a few connections open, because opening one each time is slow."""
    global _pool
    if _pool is None:
        from psycopg.rows import dict_row
        from psycopg_pool import ConnectionPool
        _pool = ConnectionPool(
            DATABASE_URL, min_size=1, max_size=8, open=True,
            check=ConnectionPool.check_connection,  # replace connections that dropped
            kwargs={"row_factory": dict_row, "prepare_threshold": None})
        atexit.register(_pool.close)  # close neatly when the program ends
    return _pool


@contextmanager
def transaction():
    """A group of changes that all succeed together or are all undone."""
    if DATABASE_URL:
        with postgres_pool().connection() as conn:  # commits, or undoes on error
            if PG_SCHEMA != "public":
                conn.execute(f"SET LOCAL search_path TO {PG_SCHEMA}")
            yield PostgresConnection(conn)
        return

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row  # lets us write row["name"]
    conn.isolation_level = None     # we control the start and end ourselves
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


def query(sql, params=()):
    """Run a SELECT and return a list of dictionaries."""
    with transaction() as conn:
        return [dict(row) for row in conn.execute(sql, params)]


def create_tables():
    statements = re.sub(r"--.*", "", SCHEMA).split(";")  # drop comments, then split
    with transaction() as conn:
        for statement in statements:
            if statement.strip():
                conn.execute(statement)
