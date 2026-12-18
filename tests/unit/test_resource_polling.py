"""
tests/unit/test_resource_polling.py
-----------------------------------
Tests for resource detail auto-polling badge, /api/resources/{id}/index_state,
and indexer_process._mark_indexed_db syncing resources.index_state.
"""

from __future__ import annotations

import pathlib
import sqlite3
from contextlib import contextmanager
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from datavault.repos import resources as res_repo
from processcore.indexer_process import _mark_indexed_db
from webverse.app import app

SCHEMA_PATH = pathlib.Path(__file__).resolve().parents[2] / "datavault" / "schema.sql"


@pytest.fixture
def temp_db(tmp_path):
    db_path = tmp_path / "campus.db"
    conn = sqlite3.connect(str(db_path), isolation_level=None, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
    conn.execute("INSERT INTO colleges (id, name, short_name) VALUES (1, 'KLE', 'KLE')")
    conn.execute(
        "INSERT INTO users (id, name, email, password_hash, role, college_id) "
        "VALUES (1, 'Aryan', 'aryan@kletech.ac.in', 'h', 'student', 1)"
    )
    row = res_repo.create(
        conn,
        uploader_id=1,
        title="RTOS Notes",
        description="Lecture notes",
        resource_type="notes",
        course_code="CS501",
        subject="OS",
        semester=5,
        department="CSE",
        college_id=1,
        tags="rtos",
        file_path="storage/r1.pdf",
        original_name="rtos.pdf",
        size_bytes=1024,
        sha256="c" * 64,
    )
    yield db_path, conn, row["id"]
    conn.close()


def test_resource_page_renders_polling_badge_and_spinner(temp_db):
    _, conn, rid = temp_db

    @contextmanager
    def _fake_conn():
        yield conn

    client = TestClient(app, raise_server_exceptions=True)
    with patch("webverse.routers.resources.get_connection", side_effect=_fake_conn):
        resp = client.get(f"/resources/{rid}")

    assert resp.status_code == 200
    assert 'id="state-badge"' in resp.text
    assert 'id="poll-spinner"' in resp.text
    assert "/index_state" in resp.text
    assert "pollIndexState" in resp.text


def test_index_state_endpoint_reflects_mark_indexed_db(temp_db):
    db_path, conn, rid = temp_db
    job_id = conn.execute(
        "SELECT id FROM index_jobs WHERE doc_type='R' AND source_id=?", (rid,)
    ).fetchone()["id"]

    @contextmanager
    def _fake_conn():
        yield conn

    client = TestClient(app, raise_server_exceptions=True)
    with patch("webverse.routers.resources.get_connection", side_effect=_fake_conn):
        before = client.get(f"/api/resources/{rid}/index_state")
        assert before.status_code == 200
        assert before.json() == {"index_state": "queued"}

        _mark_indexed_db(db_path, [job_id])

        after = client.get(f"/api/resources/{rid}/index_state")
        assert after.status_code == 200
        assert after.json() == {"index_state": "indexed"}
