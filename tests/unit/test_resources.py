"""
tests/unit/test_resources.py
----------------------------
Unit tests for datavault/repos/resources.py.
Each test receives a fresh in-memory database via the `conn` fixture
defined in conftest.py.
"""

import sqlite3

import pytest

from datavault.repos import resources


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_resource(conn, **overrides):
    defaults = dict(
        uploader_id=1,
        title="ESP32 Getting Started – IoT Lab Manual",
        description="Intro to ESP32 with IoT examples.",
        resource_type="lab-manual",
        course_code="CS601",
        subject="IoT",
        semester=6,
        department="CS",
        college_id=1,
        tags="esp32, iot, lab",
        file_path="storage/resources/2026/abc.pdf",
        original_name="esp32_lab.pdf",
        size_bytes=204800,
        sha256="deadbeef" * 8,
    )
    defaults.update(overrides)
    return resources.create(conn, **defaults)


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

def test_create_returns_dict_with_id(conn):
    r = _make_resource(conn)
    assert isinstance(r, dict)
    assert r["id"] is not None
    assert r["title"] == "ESP32 Getting Started – IoT Lab Manual"


def test_create_sets_index_state_queued(conn):
    r = _make_resource(conn)
    assert r["index_state"] == "queued"


def test_create_enqueues_add_job(conn):
    r = _make_resource(conn)
    job = conn.execute(
        "SELECT * FROM index_jobs WHERE doc_type='R' AND source_id=? AND op='add'",
        (r["id"],),
    ).fetchone()
    assert job is not None
    assert job["status"] == "pending"


def test_get_round_trip(conn):
    r = _make_resource(conn)
    fetched = resources.get(conn, r["id"])
    assert fetched["id"] == r["id"]
    assert fetched["sha256"] == r["sha256"]


def test_get_returns_none_for_missing(conn):
    assert resources.get(conn, 9999) is None


def test_duplicate_sha256_raises(conn):
    _make_resource(conn)
    with pytest.raises(sqlite3.IntegrityError):
        _make_resource(conn)   # same sha256


def test_set_index_state(conn):
    r = _make_resource(conn)
    resources.set_index_state(conn, r["id"], "indexed")
    conn.commit()
    assert resources.get(conn, r["id"])["index_state"] == "indexed"


def test_increment_download(conn):
    r = _make_resource(conn)
    resources.increment_download(conn, r["id"])
    conn.commit()
    assert resources.get(conn, r["id"])["download_count"] == 1


def test_hide_sets_flag_and_enqueues_delete_job(conn):
    r = _make_resource(conn)
    conn.commit()  # commit the create first (hide opens its own transaction)
    resources.hide(conn, r["id"])
    assert resources.get(conn, r["id"])["is_hidden"] == 1
    job = conn.execute(
        "SELECT * FROM index_jobs WHERE doc_type='R' AND source_id=? AND op='delete'",
        (r["id"],),
    ).fetchone()
    assert job is not None


def test_list_by_college_filters_hidden(conn):
    r = _make_resource(conn)
    conn.commit()
    resources.hide(conn, r["id"])
    results = resources.list_by_college(conn, college_id=1)
    assert all(item["is_hidden"] == 0 for item in results)


def test_list_by_college_semester_filter(conn):
    _make_resource(conn, sha256="aa" * 32, semester=6)
    _make_resource(conn, sha256="bb" * 32, semester=7)
    conn.commit()
    results = resources.list_by_college(conn, college_id=1, semester=6)
    assert len(results) == 1
    assert results[0]["semester"] == 6


def test_bookmark_add_and_list(conn):
    r = _make_resource(conn)
    conn.commit()
    resources.add_bookmark(conn, user_id=1, resource_id=r["id"])
    conn.commit()
    bookmarks = resources.list_bookmarks(conn, user_id=1)
    assert len(bookmarks) == 1
    assert bookmarks[0]["id"] == r["id"]


def test_bookmark_idempotent(conn):
    r = _make_resource(conn)
    conn.commit()
    resources.add_bookmark(conn, user_id=1, resource_id=r["id"])
    resources.add_bookmark(conn, user_id=1, resource_id=r["id"])  # no error
    conn.commit()
    assert len(resources.list_bookmarks(conn, user_id=1)) == 1


def test_bookmark_remove(conn):
    r = _make_resource(conn)
    conn.commit()
    resources.add_bookmark(conn, user_id=1, resource_id=r["id"])
    conn.commit()
    resources.remove_bookmark(conn, user_id=1, resource_id=r["id"])
    conn.commit()
    assert resources.list_bookmarks(conn, user_id=1) == []
