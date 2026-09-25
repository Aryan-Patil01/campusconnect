"""
tests/concurrency/test_race_accept.py
--------------------------------------
Race-condition test for the §8.2 "Accept" transaction.

What is tested
--------------
Two threads simultaneously call accept_request() for the LAST free slot in a
role.  Because accept_request() opens a ``BEGIN IMMEDIATE`` transaction and
re-checks ``role.filled < role.slots`` inside that transaction, only one write
can win; the second writer finds the slot taken and raises ValueError.

The HTTP endpoint maps that ValueError to 409.  This test verifies the
DB-layer guarantee directly (no HTTP layer needed) so it can run without
uvicorn.

Test structure
--------------
Setup (shared real on-disk SQLite file via tmp_path):
  - Full schema loaded from datavault/schema.sql
  - 1 college, 3 users (owner + 2 requesters)
  - 1 team post with 1 role, slots=1
  - 2 pending join_requests (req_a and req_b) for that role from different users

Race:
  - Thread A: accept_request(conn_a, req_a["id"])
  - Thread B: accept_request(conn_b, req_b["id"])
  Both threads start, release a barrier at the same instant, then run.

Assertions:
  - Exactly one call succeeded (returned a dict with status='accepted').
  - The other raised ValueError.
  - team_roles.filled == 1  (not 2, not 0).
  - team_members has exactly 1 row for the post.
  - The winning join_request has status='accepted'.
  - The losing join_request still has status='pending'
    (accept_request rolls back on failure).

SQLite WAL + BEGIN IMMEDIATE guarantee
--------------------------------------
SQLite WAL mode allows multiple concurrent readers but only one writer at a
time.  BEGIN IMMEDIATE acquires a reserved lock immediately, which blocks any
other BEGIN IMMEDIATE until the first transaction commits or rolls back.
``PRAGMA busy_timeout = 5000`` (set in datavault/db.py) lets the second thread
wait up to 5 s rather than failing instantly.  With that timeout the losing
thread always gets through the lock and then fails the filled-slot check rather
than raising OperationalError.

Why two separate connection objects?
SQLite connections are not thread-safe (even with check_same_thread=False the
underlying C library state is per-connection).  Each thread opens its own
connection to the same file, which is the normal SQLite concurrency model.
"""

from __future__ import annotations

import pathlib
import sqlite3
import threading
import time

import pytest

SCHEMA_PATH = pathlib.Path(__file__).resolve().parents[2] / "datavault" / "schema.sql"

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _open_conn(db_path: pathlib.Path) -> sqlite3.Connection:
    """Open a connection with the same settings as datavault/db.py."""
    conn = sqlite3.connect(str(db_path), isolation_level=None,
                           check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA busy_timeout = 5000")
    return conn


def _setup_db(db_path: pathlib.Path) -> dict:
    """
    Create schema + seed data.  Returns a dict with post_id, role_id,
    req_a_id, req_b_id so tests don't have to re-query.
    """
    conn = _open_conn(db_path)
    conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))

    # College
    conn.execute(
        "INSERT INTO colleges (id, name, short_name) VALUES (1, 'SIT', 'SIT')"
    )
    # Users: 1=owner, 2=requester-A, 3=requester-B
    for uid, name, email in [
        (1, "Owner",       "owner@sit.edu"),
        (2, "RequesterA",  "req_a@sit.edu"),
        (3, "RequesterB",  "req_b@sit.edu"),
    ]:
        conn.execute(
            "INSERT INTO users (id, name, email, password_hash, role, college_id) "
            "VALUES (?, ?, ?, 'hash', 'student', 1)",
            (uid, name, email),
        )

    # Team post: 1 slot in the single role
    conn.execute(
        "INSERT INTO team_posts "
        "(id, owner_id, title, post_type, team_size, college_id) "
        "VALUES (1, 1, 'Last-Slot Race Test', 'project', 2, 1)"
    )
    conn.execute(
        "INSERT INTO team_roles (id, post_id, role_name, slots, filled) "
        "VALUES (1, 1, 'dev', 1, 0)"
    )
    conn.execute(
        "INSERT INTO index_jobs (doc_type, source_id, op) VALUES ('P', 1, 'add')"
    )

    # Two pending requests — one from each requester, both for the same role
    conn.execute(
        "INSERT INTO join_requests (id, post_id, role_id, requester_id) "
        "VALUES (1, 1, 1, 2)"   # req_a: requester 2
    )
    conn.execute(
        "INSERT INTO join_requests (id, post_id, role_id, requester_id) "
        "VALUES (2, 1, 1, 3)"   # req_b: requester 3
    )
    # isolation_level=None → autocommit; executescript() already committed
    # the schema, and each DML above auto-committed immediately.
    conn.close()

    return {"post_id": 1, "role_id": 1, "req_a_id": 1, "req_b_id": 2}


# ---------------------------------------------------------------------------
# The actual test
# ---------------------------------------------------------------------------

class TestRaceAccept:
    """
    Fire two simultaneous Accept calls for the last slot; assert exactly one
    wins and the other gets a 409-equivalent ValueError.
    """

    def test_exactly_one_accept_wins(self, tmp_path):
        """
        Core race assertion: exactly one of (req_a, req_b) is accepted;
        the other's transaction rolls back cleanly.
        """
        db_path = tmp_path / "campus.db"
        ids     = _setup_db(db_path)

        from datavault.repos.teams import accept_request

        results:    list[dict | None]      = [None, None]   # accepted row or None
        exceptions: list[Exception | None] = [None, None]
        barrier = threading.Barrier(2)   # both threads release simultaneously

        def _do_accept(thread_idx: int, req_id: int) -> None:
            conn = _open_conn(db_path)
            try:
                barrier.wait()   # synchronize start
                results[thread_idx] = accept_request(conn, req_id)
            except (ValueError, sqlite3.OperationalError) as exc:
                exceptions[thread_idx] = exc
            finally:
                conn.close()

        t_a = threading.Thread(target=_do_accept, args=(0, ids["req_a_id"]))
        t_b = threading.Thread(target=_do_accept, args=(1, ids["req_b_id"]))

        t_a.start()
        t_b.start()
        t_a.join(timeout=15)
        t_b.join(timeout=15)

        assert not t_a.is_alive(), "Thread A did not finish in time"
        assert not t_b.is_alive(), "Thread B did not finish in time"

        wins   = [r for r in results    if r is not None]
        losses = [e for e in exceptions if e is not None]

        assert len(wins)   == 1, (
            f"Expected exactly 1 winner, got {len(wins)}.  "
            f"results={results}  exceptions={exceptions}"
        )
        assert len(losses) == 1, (
            f"Expected exactly 1 loser (ValueError), got {len(losses)}.  "
            f"results={results}  exceptions={exceptions}"
        )

        # The winner must report status='accepted'
        assert wins[0]["status"] == "accepted", f"Winner row: {wins[0]}"

    def test_filled_count_is_exactly_one(self, tmp_path):
        """
        After the race, team_roles.filled must be 1 — not 0 (both lost) or 2
        (both won, which would violate the CHECK constraint).
        """
        db_path = tmp_path / "campus.db"
        ids     = _setup_db(db_path)

        from datavault.repos.teams import accept_request
        barrier = threading.Barrier(2)

        def _accept(req_id: int) -> None:
            conn = _open_conn(db_path)
            try:
                barrier.wait()
                accept_request(conn, req_id)
            except (ValueError, sqlite3.OperationalError):
                pass
            finally:
                conn.close()

        threads = [
            threading.Thread(target=_accept, args=(ids["req_a_id"],)),
            threading.Thread(target=_accept, args=(ids["req_b_id"],)),
        ]
        for t in threads: t.start()
        for t in threads: t.join(timeout=15)

        verify = _open_conn(db_path)
        row = verify.execute(
            "SELECT filled FROM team_roles WHERE id = ?", (ids["role_id"],)
        ).fetchone()
        verify.close()

        assert row["filled"] == 1, (
            f"team_roles.filled should be 1 after the race, got {row['filled']}"
        )

    def test_team_members_has_exactly_one_row(self, tmp_path):
        """team_members must have exactly one row for the post — no double-insert."""
        db_path = tmp_path / "campus.db"
        ids     = _setup_db(db_path)

        from datavault.repos.teams import accept_request
        barrier = threading.Barrier(2)

        def _accept(req_id: int) -> None:
            conn = _open_conn(db_path)
            try:
                barrier.wait()
                accept_request(conn, req_id)
            except (ValueError, sqlite3.OperationalError):
                pass
            finally:
                conn.close()

        threads = [
            threading.Thread(target=_accept, args=(ids["req_a_id"],)),
            threading.Thread(target=_accept, args=(ids["req_b_id"],)),
        ]
        for t in threads: t.start()
        for t in threads: t.join(timeout=15)

        verify = _open_conn(db_path)
        count = verify.execute(
            "SELECT COUNT(*) FROM team_members WHERE post_id = ?",
            (ids["post_id"],),
        ).fetchone()[0]
        verify.close()

        assert count == 1, (
            f"team_members should have exactly 1 row, found {count}"
        )

    def test_losing_request_stays_pending(self, tmp_path):
        """
        The loser's transaction must have rolled back completely — their
        join_request row must still be 'pending' (not corrupted to 'accepted').
        """
        db_path = tmp_path / "campus.db"
        ids     = _setup_db(db_path)

        from datavault.repos.teams import accept_request
        barrier   = threading.Barrier(2)
        winner_id: list[int] = []    # which req_id won

        def _accept(req_id: int) -> None:
            conn = _open_conn(db_path)
            try:
                barrier.wait()
                accept_request(conn, req_id)
                winner_id.append(req_id)
            except (ValueError, sqlite3.OperationalError):
                pass
            finally:
                conn.close()

        threads = [
            threading.Thread(target=_accept, args=(ids["req_a_id"],)),
            threading.Thread(target=_accept, args=(ids["req_b_id"],)),
        ]
        for t in threads: t.start()
        for t in threads: t.join(timeout=15)

        assert len(winner_id) == 1, f"Expected 1 winner, got {winner_id}"

        loser_req_id = (
            ids["req_b_id"] if winner_id[0] == ids["req_a_id"]
            else ids["req_a_id"]
        )

        verify = _open_conn(db_path)
        row = verify.execute(
            "SELECT status FROM join_requests WHERE id = ?", (loser_req_id,)
        ).fetchone()
        verify.close()

        assert row["status"] == "pending", (
            f"Loser request {loser_req_id} should still be 'pending', "
            f"got '{row['status']}'"
        )
