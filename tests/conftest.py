"""Shared test setup: every test file gets its own temporary database."""
import pytest

import db
import seed


@pytest.fixture(scope="module", autouse=True)
def database(tmp_path_factory):
    original = db.DB_PATH
    db.DB_PATH = tmp_path_factory.mktemp("db") / "test.db"
    seed.seed()
    yield
    db.DB_PATH = original
