"""Shared test setup. Tests never touch your real data.

python -m pytest                    uses a temporary SQLite file
TEST_POSTGRES=1 python -m pytest    uses a temporary area in your Postgres
"""
import os

import pytest

import db
import seed

if not os.getenv("TEST_POSTGRES"):
    db.DATABASE_URL = ""


@pytest.fixture(scope="module", autouse=True)
def database(tmp_path_factory):
    db.DB_PATH = tmp_path_factory.mktemp("db") / "test.db"
    if db.DATABASE_URL:
        db.PG_SCHEMA = "twiggy_test"
        with db.transaction() as conn:
            conn.execute("DROP SCHEMA IF EXISTS twiggy_test CASCADE")
            conn.execute("CREATE SCHEMA twiggy_test")
    seed.seed()
    yield
    if db.DATABASE_URL:
        with db.transaction() as conn:
            conn.execute("DROP SCHEMA twiggy_test CASCADE")
