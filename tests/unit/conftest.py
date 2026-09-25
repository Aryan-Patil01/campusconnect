"""
tests/unit/conftest.py
----------------------
Shared pytest fixtures for unit tests of the DataVault repo layer.

The `conn` fixture creates a fresh in-memory SQLite database from
datavault/schema.sql for every test function that requests it.
It also inserts the minimum seed rows that every repo needs:
  - one colleges row  (id=1, name="SIT")
  - two users rows    (id=1 student, id=2 admin)

Using ':memory:' means each test is perfectly isolated with zero
filesystem side-effects.
"""

import pathlib
import sqlite3

import pytest

SCHEMA_PATH = pathlib.Path(__file__).resolve().parents[2] / "datavault" / "schema.sql"


@pytest.fixture
def conn():
    """
    Yield a sqlite3.Connection backed by an in-memory database that has
    the full CampusConnect schema loaded and a minimal set of seed rows.
    The connection is closed (and the DB discarded) after each test.
    """
    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")

    # Load schema — executescript issues an implicit COMMIT first, which is
    # fine because there is nothing to commit on a brand-new in-memory DB.
    db.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))

    # Seed: one college
    db.execute(
        "INSERT INTO colleges (id, name, short_name) VALUES (1, 'Sunrise Institute', 'SIT')"
    )
    # Seed: one student user (id=1) and one admin user (id=2)
    db.execute(
        "INSERT INTO users (id, name, email, password_hash, role, college_id) "
        "VALUES (1, 'Alice', 'alice@sit.edu', 'hash', 'student', 1)"
    )
    db.execute(
        "INSERT INTO users (id, name, email, password_hash, role) "
        "VALUES (2, 'Admin', 'admin@sit.edu', 'hash', 'admin')"
    )
    db.commit()

    yield db
    db.close()
