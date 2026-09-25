"""
tests/unit/test_teams.py
------------------------
Unit tests for datavault/repos/teams.py.
Covers create_post, join requests, the accept_request transaction,
and close_post.
"""

import pytest

from datavault.repos import teams


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_ROLES = [
    {"role_name": "Python/OpenCV dev", "skills": "python, opencv", "slots": 1},
    {"role_name": "Embedded C dev",    "skills": "c, esp32",        "slots": 1},
]


def _make_post(conn, **overrides):
    defaults = dict(
        owner_id=1,
        title="Smart Attendance using ESP32 + Face Recognition",
        description="Hackathon project needing two devs.",
        post_type="hackathon",
        college_id=1,
        team_size=4,
        tags="esp32, opencv, python",
        roles=_ROLES,
    )
    defaults.update(overrides)
    return teams.create_post(conn, **defaults)


def _add_user(conn, user_id, email):
    conn.execute(
        "INSERT INTO users (id, name, email, password_hash, role, college_id) "
        "VALUES (?, ?, ?, 'hash', 'student', 1)",
        (user_id, f"user{user_id}", email),
    )
    conn.commit()


# ---------------------------------------------------------------------------
# Tests: create_post
# ---------------------------------------------------------------------------

def test_create_post_returns_dict_with_roles(conn):
    post = _make_post(conn)
    assert post["id"] is not None
    assert post["status"] == "open"
    assert len(post["roles"]) == 2


def test_create_post_enqueues_add_job(conn):
    post = _make_post(conn)
    job = conn.execute(
        "SELECT * FROM index_jobs WHERE doc_type='P' AND source_id=? AND op='add'",
        (post["id"],),
    ).fetchone()
    assert job is not None


def test_get_post_round_trip(conn):
    post = _make_post(conn)
    fetched = teams.get_post(conn, post["id"])
    assert fetched["id"] == post["id"]
    assert fetched["title"] == post["title"]
    assert len(fetched["roles"]) == 2


def test_get_post_returns_none_for_missing(conn):
    assert teams.get_post(conn, 9999) is None


def test_list_open_returns_open_posts(conn):
    _make_post(conn)
    conn.commit()
    results = teams.list_open(conn)
    assert len(results) == 1
    assert results[0]["status"] == "open"


# ---------------------------------------------------------------------------
# Tests: join requests
# ---------------------------------------------------------------------------

def test_create_join_request(conn):
    post = _make_post(conn)
    conn.commit()
    _add_user(conn, 3, "charlie@sit.edu")
    role_id = post["roles"][0]["id"]
    req = teams.create_join_request(
        conn, post_id=post["id"], role_id=role_id, requester_id=3, note="I know OpenCV."
    )
    conn.commit()
    assert req["status"] == "pending"
    assert req["note"] == "I know OpenCV."


def test_duplicate_pending_request_raises(conn):
    import sqlite3
    post = _make_post(conn)
    conn.commit()
    _add_user(conn, 3, "charlie@sit.edu")
    role_id = post["roles"][0]["id"]
    teams.create_join_request(conn, post_id=post["id"], role_id=role_id, requester_id=3)
    conn.commit()
    with pytest.raises(sqlite3.IntegrityError):
        teams.create_join_request(conn, post_id=post["id"], role_id=role_id, requester_id=3)


def test_reject_request(conn):
    post = _make_post(conn)
    conn.commit()
    _add_user(conn, 3, "charlie@sit.edu")
    role_id = post["roles"][0]["id"]
    req = teams.create_join_request(conn, post_id=post["id"], role_id=role_id, requester_id=3)
    conn.commit()
    teams.reject_request(conn, req["id"])
    conn.commit()
    assert teams.get_join_request(conn, req["id"])["status"] == "rejected"


def test_withdraw_request(conn):
    post = _make_post(conn)
    conn.commit()
    _add_user(conn, 3, "charlie@sit.edu")
    role_id = post["roles"][0]["id"]
    req = teams.create_join_request(conn, post_id=post["id"], role_id=role_id, requester_id=3)
    conn.commit()
    teams.withdraw_request(conn, req["id"])
    conn.commit()
    assert teams.get_join_request(conn, req["id"])["status"] == "withdrawn"


# ---------------------------------------------------------------------------
# Tests: accept_request transaction
# ---------------------------------------------------------------------------

def test_accept_request_updates_member_and_role(conn):
    post = _make_post(conn)
    conn.commit()
    _add_user(conn, 3, "charlie@sit.edu")
    role_id = post["roles"][0]["id"]
    req = teams.create_join_request(conn, post_id=post["id"], role_id=role_id, requester_id=3)
    conn.commit()

    accepted = teams.accept_request(conn, req["id"])
    assert accepted["status"] == "accepted"

    # team_members row inserted
    member = conn.execute(
        "SELECT * FROM team_members WHERE post_id=? AND user_id=3",
        (post["id"],),
    ).fetchone()
    assert member is not None

    # role filled count incremented
    role = conn.execute("SELECT * FROM team_roles WHERE id=?", (role_id,)).fetchone()
    assert role["filled"] == 1


def test_accept_last_slot_closes_post_and_enqueues_reindex(conn):
    """
    Post with two single-slot roles. Accepting both should close the post
    and enqueue a re-index job so the status_factor drops to 0.5.
    """
    post = _make_post(conn)     # two roles, each with slots=1
    conn.commit()
    _add_user(conn, 3, "charlie@sit.edu")
    _add_user(conn, 4, "diana@sit.edu")

    role_0_id = post["roles"][0]["id"]
    role_1_id = post["roles"][1]["id"]

    req0 = teams.create_join_request(conn, post_id=post["id"], role_id=role_0_id, requester_id=3)
    conn.commit()
    req1 = teams.create_join_request(conn, post_id=post["id"], role_id=role_1_id, requester_id=4)
    conn.commit()

    teams.accept_request(conn, req0["id"])
    # Post still open (one slot remains)
    assert teams.get_post(conn, post["id"])["status"] == "open"

    teams.accept_request(conn, req1["id"])
    # Now all slots filled → post closed
    updated_post = teams.get_post(conn, post["id"])
    assert updated_post["status"] == "closed"

    # Re-index job enqueued
    reindex_job = conn.execute(
        "SELECT * FROM index_jobs WHERE doc_type='P' AND source_id=? AND op='add' "
        "ORDER BY id DESC LIMIT 1",
        (post["id"],),
    ).fetchone()
    assert reindex_job is not None


def test_accept_non_pending_request_raises(conn):
    post = _make_post(conn)
    conn.commit()
    _add_user(conn, 3, "charlie@sit.edu")
    role_id = post["roles"][0]["id"]
    req = teams.create_join_request(conn, post_id=post["id"], role_id=role_id, requester_id=3)
    conn.commit()
    teams.reject_request(conn, req["id"])
    conn.commit()
    with pytest.raises(ValueError, match="not pending"):
        teams.accept_request(conn, req["id"])


# ---------------------------------------------------------------------------
# Tests: close_post
# ---------------------------------------------------------------------------

def test_close_post_enqueues_reindex(conn):
    post = _make_post(conn)
    conn.commit()
    teams.close_post(conn, post["id"])
    assert teams.get_post(conn, post["id"])["status"] == "closed"
    job = conn.execute(
        "SELECT * FROM index_jobs WHERE doc_type='P' AND source_id=? AND op='add' "
        "ORDER BY id DESC LIMIT 1",
        (post["id"],),
    ).fetchone()
    assert job is not None
