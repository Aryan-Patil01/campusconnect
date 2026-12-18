"""
tests/unit/test_admin_system_status.py
--------------------------------------
Unit tests for ProcessCore heartbeat health reporting and the Admin
/api/admin/system-status endpoint + admin dashboard widget.
"""

from __future__ import annotations

import pathlib
import sqlite3
import time
from contextlib import contextmanager
from unittest.mock import patch

import bcrypt
import pytest
from fastapi.testclient import TestClient

from processcore import heartbeat
from webverse.app import app

SCHEMA_PATH = pathlib.Path(__file__).resolve().parents[2] / "datavault" / "schema.sql"


def _make_admin_db() -> sqlite3.Connection:
    db = sqlite3.connect(":memory:", check_same_thread=False)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    db.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))

    pw = bcrypt.hashpw(b"AdminPass123", bcrypt.gensalt(rounds=4)).decode()
    db.execute(
        "INSERT INTO users (id, name, email, password_hash, role) "
        "VALUES (1, 'Admin', 'admin@kletech.ac.in', ?, 'admin')",
        (pw,),
    )
    db.execute(
        "INSERT INTO users (id, name, email, password_hash, role) "
        "VALUES (2, 'Student', 'student@kletech.ac.in', ?, 'student')",
        (pw,),
    )
    db.execute(
        "INSERT INTO index_jobs (doc_type, source_id, op, status) "
        "VALUES ('R', 1, 'add', 'indexed'), ('M', 2, 'add', 'pending')"
    )
    db.commit()
    return db


@pytest.fixture
def admin_client():
    db = _make_admin_db()

    @contextmanager
    def _fake_conn():
        yield db

    client = TestClient(app, raise_server_exceptions=True)
    with patch("webverse.routers.admin.get_connection", side_effect=_fake_conn):
        yield client, db
    db.close()


class TestHeartbeatHealthStatus:
    def test_health_status_with_live_array(self):
        hb = heartbeat.Heartbeats()
        heartbeat.beat(hb, heartbeat.SLOT_API)
        heartbeat.beat(hb, heartbeat.SLOT_SEARCH)
        # Set worker-0 to stale timestamp
        hb[heartbeat.SLOT_WORKER_0] = time.monotonic() - 20.0

        statuses = {p["name"]: p for p in heartbeat.health_status(hb, timeout=5.0)}
        assert statuses["P0 Supervisor"]["alive"] is True
        assert statuses["P1 Web/API"]["alive"] is True
        assert statuses["P1 Web/API"]["status"] == "ok"
        assert statuses["P4 Search"]["alive"] is True
        assert statuses["P2 Worker-0"]["alive"] is False
        assert statuses["P2 Worker-0"]["status"] == "stale"
        assert statuses["P3 Indexer"]["alive"] is False
        assert statuses["P3 Indexer"]["status"] == "dead"


class TestAdminSystemStatusEndpoint:
    def test_requires_admin_auth(self, admin_client):
        client, _ = admin_client
        resp = client.get("/api/admin/system-status")
        assert resp.status_code == 403

    def test_supervised_mode_returns_live_processes_and_index_summary(self, admin_client):
        client, _ = admin_client
        login = client.post(
            "/admin/login",
            data={"email": "admin@kletech.ac.in", "password": "AdminPass123"},
            follow_redirects=False,
        )
        assert login.status_code == 303

        hb = heartbeat.Heartbeats()
        for slot in range(heartbeat.N_SLOTS):
            heartbeat.beat(hb, slot)

        heartbeat.set_shared_heartbeats(hb)
        try:
            resp = client.get("/api/admin/system-status")
            assert resp.status_code == 200
            data = resp.json()
            assert data["mode"] == "supervisor"
            assert len(data["processes"]) == 8
            assert all(p["alive"] is True for p in data["processes"])
            assert data["index"]["jobs"]["indexed"] == 1
            assert data["index"]["jobs"]["pending"] == 1
        finally:
            heartbeat.set_shared_heartbeats(None)

    def test_admin_dashboard_renders_status_widget(self, admin_client):
        client, _ = admin_client
        client.post(
            "/admin/login",
            data={"email": "admin@kletech.ac.in", "password": "AdminPass123"},
            follow_redirects=False,
        )
        resp = client.get("/admin")
        assert resp.status_code == 200
        assert 'id="system-status-card"' in resp.text
        assert "/api/admin/system-status" in resp.text
        assert "/api/admin/commit" in resp.text
        assert "Flush Index Now" in resp.text

    def test_admin_commit_uses_send_to_indexer_and_degrades_gracefully(self, admin_client):
        client, _ = admin_client
        client.post(
            "/admin/login",
            data={"email": "admin@kletech.ac.in", "password": "AdminPass123"},
            follow_redirects=False,
        )
        with patch(
            "processcore.ipc.send_to_indexer",
            return_value={"committed": True, "flushed": True, "manifest_version": 9},
        ):
            ok = client.post("/api/admin/commit")
        assert ok.status_code == 200
        assert ok.json()["committed"] is True
        assert ok.json()["manifest_version"] == 9

        with patch("processcore.ipc.send_to_indexer", side_effect=ConnectionRefusedError()):
            off = client.post("/api/admin/commit")
        assert off.status_code == 200
        assert off.json()["committed"] is False
