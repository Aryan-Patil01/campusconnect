"""
tests/unit/test_listings.py
---------------------------
Unit tests for datavault/repos/listings.py.
"""

import sqlite3

import pytest

from datavault.repos import listings


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_listing(conn, **overrides):
    defaults = dict(
        seller_id=1,
        title="ESP32 DevKit V1 (30-pin) – Brand New",
        description="Unused ESP32 DevKit.",
        category="microcontroller",
        condition="new",
        listing_type="sell",
        price_inr=450,
        college_id=1,
        tags="esp32, microcontroller",
        contact_method="email",
        contact_value="alice@sit.edu",
    )
    defaults.update(overrides)
    return listings.create(conn, **defaults)


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

def test_create_returns_dict_with_id(conn):
    lst = _make_listing(conn)
    assert isinstance(lst, dict)
    assert lst["id"] is not None
    assert lst["title"] == "ESP32 DevKit V1 (30-pin) – Brand New"


def test_create_sets_status_active(conn):
    lst = _make_listing(conn)
    assert lst["status"] == "active"


def test_create_enqueues_add_job(conn):
    lst = _make_listing(conn)
    job = conn.execute(
        "SELECT * FROM index_jobs WHERE doc_type='M' AND source_id=? AND op='add'",
        (lst["id"],),
    ).fetchone()
    assert job is not None
    assert job["status"] == "pending"


def test_get_round_trip(conn):
    lst = _make_listing(conn)
    fetched = listings.get(conn, lst["id"])
    assert fetched["id"] == lst["id"]
    assert fetched["price_inr"] == 450


def test_get_returns_none_for_missing(conn):
    assert listings.get(conn, 9999) is None


def test_list_active_returns_only_active(conn):
    lst = _make_listing(conn)
    conn.commit()
    listings.mark_sold(conn, lst["id"])
    results = listings.list_active(conn)
    assert all(item["status"] == "active" for item in results)


def test_list_active_price_max_filter(conn):
    _make_listing(conn, price_inr=300)
    _make_listing(conn, price_inr=600, contact_value="b@x.com")
    conn.commit()
    results = listings.list_active(conn, price_max=400)
    assert len(results) == 1
    assert results[0]["price_inr"] == 300


def test_update_allowed_fields(conn):
    lst = _make_listing(conn)
    conn.commit()
    updated = listings.update(conn, lst["id"], price_inr=400, description="Slightly used.")
    conn.commit()
    assert updated["price_inr"] == 400
    assert updated["description"] == "Slightly used."


def test_update_requeues_add_job(conn):
    lst = _make_listing(conn)
    conn.commit()
    listings.update(conn, lst["id"], price_inr=400)
    jobs = conn.execute(
        "SELECT * FROM index_jobs WHERE doc_type='M' AND source_id=? AND op='add'",
        (lst["id"],),
    ).fetchall()
    # One from create, one from update
    assert len(jobs) == 2


def test_update_rejects_forbidden_field(conn):
    lst = _make_listing(conn)
    conn.commit()
    with pytest.raises(ValueError, match="Non-updatable"):
        listings.update(conn, lst["id"], status="sold")


def test_mark_sold_sets_status_and_enqueues_delete(conn):
    lst = _make_listing(conn)
    conn.commit()
    listings.mark_sold(conn, lst["id"])
    sold = listings.get(conn, lst["id"])
    assert sold["status"] == "sold"
    job = conn.execute(
        "SELECT * FROM index_jobs WHERE doc_type='M' AND source_id=? AND op='delete'",
        (lst["id"],),
    ).fetchone()
    assert job is not None


def test_record_contact_returns_contact_details(conn):
    lst = _make_listing(conn)
    conn.commit()
    # Add a second user as buyer
    conn.execute(
        "INSERT INTO users (id, name, email, password_hash, role, college_id) "
        "VALUES (3, 'Bob', 'bob@sit.edu', 'hash', 'student', 1)"
    )
    conn.commit()
    details = listings.record_contact(conn, lst["id"], buyer_id=3)
    conn.commit()
    assert details["contact_method"] == "email"
    assert details["contact_value"] == "alice@sit.edu"


def test_record_contact_idempotent_raises_on_duplicate(conn):
    lst = _make_listing(conn)
    conn.execute(
        "INSERT INTO users (id, name, email, password_hash, role, college_id) "
        "VALUES (3, 'Bob', 'bob@sit.edu', 'hash', 'student', 1)"
    )
    conn.commit()
    listings.record_contact(conn, lst["id"], buyer_id=3)
    conn.commit()
    with pytest.raises(sqlite3.IntegrityError):
        listings.record_contact(conn, lst["id"], buyer_id=3)


def test_contact_count(conn):
    lst = _make_listing(conn)
    conn.execute(
        "INSERT INTO users (id, name, email, password_hash, role, college_id) "
        "VALUES (3, 'Bob', 'bob@sit.edu', 'hash', 'student', 1)"
    )
    conn.commit()
    assert listings.contact_count(conn, lst["id"]) == 0
    listings.record_contact(conn, lst["id"], buyer_id=3)
    conn.commit()
    assert listings.contact_count(conn, lst["id"]) == 1
