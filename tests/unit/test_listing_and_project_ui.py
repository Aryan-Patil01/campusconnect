"""
tests/unit/test_listing_and_project_ui.py
----------------------------------------
Regression tests for listing/project/resource detail pages:
  - Visiting /listings/{id} as a logged-in buyer must NOT fire an automatic
    POST /contact on page load (first manual click must succeed with 200).
  - Revisiting /listings/{id} after contact reveal displays prior_contact.
  - Visiting /projects/{id} uses session state rather than probing role_id=0.
  - College labels render college name/short name instead of raw numeric ID.
"""

from __future__ import annotations

import pathlib
import sqlite3
from contextlib import contextmanager
from unittest.mock import patch

import bcrypt
import pytest
from fastapi.testclient import TestClient

from datavault.repos import listings as lst_repo
from datavault.repos import resources as res_repo
from datavault.repos import teams as teams_repo
from webverse.app import app

SCHEMA_PATH = pathlib.Path(__file__).resolve().parents[2] / "datavault" / "schema.sql"


def _make_ui_db():
    db = sqlite3.connect(":memory:", isolation_level=None, check_same_thread=False)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    db.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))

    db.execute(
        "INSERT INTO colleges (id, name, short_name) "
        "VALUES (1, 'KLE Technological University', 'KLE')"
    )
    pw = bcrypt.hashpw(b"Password1!", bcrypt.gensalt(rounds=4)).decode()
    db.execute(
        "INSERT INTO users (id, name, email, password_hash, role, college_id) "
        "VALUES (1, 'Seller', 'seller@kletech.ac.in', ?, 'student', 1)",
        (pw,),
    )
    db.execute(
        "INSERT INTO users (id, name, email, password_hash, role, college_id) "
        "VALUES (2, 'Buyer', 'buyer@kletech.ac.in', ?, 'student', 1)",
        (pw,),
    )
    lst = lst_repo.create(
        db,
        seller_id=1,
        title="ESP32 DevKit V1",
        description="Board for lab",
        category="microcontroller",
        condition="like_new",
        listing_type="sell",
        price_inr=350,
        college_id=1,
        tags="esp32",
        contact_method="email",
        contact_value="seller@kletech.ac.in",
    )
    res = res_repo.create(
        db,
        uploader_id=1,
        title="OS IPC Notes",
        description="Notes",
        resource_type="notes",
        course_code="CS501",
        subject="OS",
        semester=5,
        department="CSE",
        college_id=1,
        tags="os",
        file_path="storage/r.pdf",
        original_name="os.pdf",
        size_bytes=500,
        sha256="d" * 64,
    )
    post = teams_repo.create_post(
        db,
        owner_id=1,
        title="KLE Search Team",
        description="Team",
        post_type="project",
        college_id=1,
        team_size=4,
        tags="python",
        roles=[{"role_name": "Dev", "skills": "python", "slots": 1}],
    )
    return db, lst["id"], res["id"], post["id"]


@pytest.fixture
def ui_env():
    db, lst_id, res_id, post_id = _make_ui_db()

    @contextmanager
    def _fake_conn():
        yield db

    client = TestClient(app, raise_server_exceptions=True)
    with patch("webverse.routers.auth.get_connection", side_effect=_fake_conn), \
         patch("webverse.routers.listings.get_connection", side_effect=_fake_conn), \
         patch("webverse.routers.projects.get_connection", side_effect=_fake_conn), \
         patch("webverse.routers.resources.get_connection", side_effect=_fake_conn):
        yield client, db, lst_id, res_id, post_id
    db.close()


def test_listing_page_does_not_auto_reveal_or_log_contact(ui_env):
    client, db, lst_id, _, _ = ui_env
    login = client.post(
        "/api/auth/login",
        data={"email": "buyer@kletech.ac.in", "password": "Password1!"},
    )
    assert login.status_code == 200

    page = client.get(f"/listings/{lst_id}")
    assert page.status_code == 200
    assert "checkSeller" not in page.text
    assert "KLE Technological University (KLE)" in page.text
    assert db.execute("SELECT COUNT(*) FROM contact_events").fetchone()[0] == 0

    # First click on Contact Seller succeeds cleanly (not 409)
    reveal = client.post(f"/api/listings/{lst_id}/contact")
    assert reveal.status_code == 200
    assert reveal.json()["contact_value"] == "seller@kletech.ac.in"

    # Revisiting the page now includes prior_contact for immediate display
    revisit = client.get(f"/listings/{lst_id}")
    assert revisit.status_code == 200
    assert "seller@kletech.ac.in" in revisit.text
    assert 'document.getElementById("contact-box").style.display = "block"' in revisit.text
    assert 'document.getElementById("report-form").style.display = "block"' in revisit.text


def test_resource_and_project_pages_render_college_name_and_no_probe(ui_env):
    client, _, _, res_id, post_id = ui_env
    res_page = client.get(f"/resources/{res_id}")
    assert res_page.status_code == 200
    assert "KLE Technological University (KLE)" in res_page.text

    proj_page = client.get(f"/projects/{post_id}")
    assert proj_page.status_code == 200
    assert "KLE Technological University (KLE)" in proj_page.text
    assert "role_id: 0" not in proj_page.text
    assert 'document.getElementById("join-form").style.display = "block"' in proj_page.text
    assert 'document.getElementById("requests-panel").style.display = "block"' in proj_page.text
