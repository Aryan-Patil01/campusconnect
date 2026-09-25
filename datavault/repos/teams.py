"""
datavault/repos/teams.py
------------------------
Repository functions for the Project & Hackathon Team Finder (§8.1–8.3).

Public API
----------
create_post(conn, *, owner_id, title, description, post_type, college_id,
            team_size, tags, join_by, event_id, roles) -> dict
    roles is a list of dicts: [{role_name, skills, slots}, ...]
    Inserts team_posts + team_roles + index_jobs in one transaction.

get_post(conn, post_id) -> dict | None
    Includes a 'roles' key with the role rows.

list_open(conn, *, college_id=None, limit=50, offset=0) -> list[dict]

create_join_request(conn, *, post_id, role_id, requester_id, note) -> dict
    Raises IntegrityError if a pending request already exists for the same
    (post_id, requester_id) pair (partial unique index in schema).

accept_request(conn, request_id) -> dict
    THE critical transaction (§8.2, §16.2 viva Q3):
      BEGIN IMMEDIATE
      1. Re-read post status — abort if not 'open'.
      2. Re-read role slots/filled — abort if no free slot.
      3. INSERT team_members.
      4. UPDATE team_roles SET filled = filled + 1.
      5. If role fully filled: check whether ALL roles are full → close post.
      6. If post closed: enqueue re-index job (status factor 0.5).
      7. UPDATE join_requests SET status='accepted'.
      COMMIT
    Returns the updated join_request row.

reject_request(conn, request_id) -> None
withdraw_request(conn, request_id) -> None

get_join_request(conn, request_id) -> dict | None
list_requests_for_post(conn, post_id) -> list[dict]

close_post(conn, post_id) -> None
    Owner manually closes; enqueues re-index job.
"""

import sqlite3


def _row_to_dict(row: sqlite3.Row | None) -> dict | None:
    return dict(row) if row is not None else None


# ---------------------------------------------------------------------------
# Create post + roles (multi-table transaction)
# ---------------------------------------------------------------------------

def create_post(
    conn: sqlite3.Connection,
    *,
    owner_id: int,
    title: str,
    description: str | None,
    post_type: str,
    college_id: int,
    team_size: int,
    tags: str | None = None,
    join_by: str | None = None,
    event_id: int | None = None,
    roles: list[dict],
) -> dict:
    """
    Insert team_posts, all team_roles rows, and an index_jobs 'add' row
    in a single transaction.
    """
    conn.execute("BEGIN IMMEDIATE")
    try:
        cur = conn.execute(
            """
            INSERT INTO team_posts
                (owner_id, title, description, post_type, college_id,
                 team_size, tags, join_by, event_id)
            VALUES (?,?,?,?,?,?,?,?,?)
            """,
            (owner_id, title, description, post_type, college_id,
             team_size, tags, join_by, event_id),
        )
        post_id = cur.lastrowid

        for role in roles:
            conn.execute(
                """
                INSERT INTO team_roles (post_id, role_name, skills, slots)
                VALUES (?, ?, ?, ?)
                """,
                (post_id, role["role_name"], role.get("skills"), role["slots"]),
            )

        conn.execute(
            "INSERT INTO index_jobs (doc_type, source_id, op) VALUES ('P', ?, 'add')",
            (post_id,),
        )
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise

    return get_post(conn, post_id)


# ---------------------------------------------------------------------------
# Read
# ---------------------------------------------------------------------------

def get_post(conn: sqlite3.Connection, post_id: int) -> dict | None:
    row = conn.execute(
        "SELECT * FROM team_posts WHERE id = ?", (post_id,)
    ).fetchone()
    if row is None:
        return None
    result = dict(row)
    result["roles"] = [
        dict(r) for r in conn.execute(
            "SELECT * FROM team_roles WHERE post_id = ?", (post_id,)
        ).fetchall()
    ]
    return result


def list_open(
    conn: sqlite3.Connection,
    *,
    college_id: int | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[dict]:
    if college_id is not None:
        rows = conn.execute(
            """
            SELECT * FROM team_posts
            WHERE status = 'open' AND college_id = ?
            ORDER BY created_at DESC LIMIT ? OFFSET ?
            """,
            (college_id, limit, offset),
        ).fetchall()
    else:
        rows = conn.execute(
            """
            SELECT * FROM team_posts
            WHERE status = 'open'
            ORDER BY created_at DESC LIMIT ? OFFSET ?
            """,
            (limit, offset),
        ).fetchall()
    return [dict(r) for r in rows]


# ---------------------------------------------------------------------------
# Join requests
# ---------------------------------------------------------------------------

def create_join_request(
    conn: sqlite3.Connection,
    *,
    post_id: int,
    role_id: int,
    requester_id: int,
    note: str | None = None,
) -> dict:
    cur = conn.execute(
        """
        INSERT INTO join_requests (post_id, role_id, requester_id, note)
        VALUES (?, ?, ?, ?)
        """,
        (post_id, role_id, requester_id, note),
    )
    return get_join_request(conn, cur.lastrowid)


def get_join_request(
    conn: sqlite3.Connection, request_id: int
) -> dict | None:
    row = conn.execute(
        "SELECT * FROM join_requests WHERE id = ?", (request_id,)
    ).fetchone()
    return _row_to_dict(row)


def list_requests_for_post(
    conn: sqlite3.Connection, post_id: int
) -> list[dict]:
    rows = conn.execute(
        "SELECT * FROM join_requests WHERE post_id = ? ORDER BY created_at",
        (post_id,),
    ).fetchall()
    return [dict(r) for r in rows]


# ---------------------------------------------------------------------------
# Accept request — the critical multi-table transaction (§8.2, §16.2)
# ---------------------------------------------------------------------------

def accept_request(
    conn: sqlite3.Connection, request_id: int
) -> dict:
    """
    BEGIN IMMEDIATE so no other writer can interleave between our checks
    and our writes — this is the race condition demo from §16.2 viva Q3.
    """
    conn.execute("BEGIN IMMEDIATE")
    try:
        req = conn.execute(
            "SELECT * FROM join_requests WHERE id = ?", (request_id,)
        ).fetchone()
        if req is None:
            raise ValueError(f"Join request {request_id} not found")
        if req["status"] != "pending":
            raise ValueError(
                f"Request {request_id} is '{req['status']}', not pending"
            )

        post = conn.execute(
            "SELECT * FROM team_posts WHERE id = ?", (req["post_id"],)
        ).fetchone()
        if post["status"] != "open":
            raise ValueError(
                f"Team post {req['post_id']} is not open (status: {post['status']})"
            )

        role = conn.execute(
            "SELECT * FROM team_roles WHERE id = ?", (req["role_id"],)
        ).fetchone()
        if role["filled"] >= role["slots"]:
            # This is the case where a concurrent accept already took the
            # last slot; the CHECK constraint would also catch it, but we
            # raise early with a clear message.
            raise ValueError(
                f"No free slots in role '{role['role_name']}' "
                f"({role['filled']}/{role['slots']})"
            )

        # 3. Add to team members
        conn.execute(
            """
            INSERT INTO team_members (post_id, user_id, role_id)
            VALUES (?, ?, ?)
            """,
            (req["post_id"], req["requester_id"], req["role_id"]),
        )

        # 4. Increment filled count (CHECK filled <= slots acts as safety net)
        conn.execute(
            "UPDATE team_roles SET filled = filled + 1 WHERE id = ?",
            (req["role_id"],),
        )

        # 5. Check whether the post should be closed (all roles fully filled)
        open_slots = conn.execute(
            """
            SELECT SUM(slots - filled) FROM team_roles WHERE post_id = ?
            """,
            (req["post_id"],),
        ).fetchone()[0]
        post_closed = open_slots is not None and open_slots <= 0

        if post_closed:
            conn.execute(
                "UPDATE team_posts SET status = 'closed' WHERE id = ?",
                (req["post_id"],),
            )
            # 6. Enqueue re-index so the status_factor drops to 0.5
            conn.execute(
                "INSERT INTO index_jobs (doc_type, source_id, op) VALUES ('P', ?, 'add')",
                (req["post_id"],),
            )

        # 7. Mark the request accepted
        conn.execute(
            """
            UPDATE join_requests
            SET status = 'accepted', decided_at = datetime('now')
            WHERE id = ?
            """,
            (request_id,),
        )

        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise

    return get_join_request(conn, request_id)


def reject_request(conn: sqlite3.Connection, request_id: int) -> None:
    conn.execute(
        """
        UPDATE join_requests
        SET status = 'rejected', decided_at = datetime('now')
        WHERE id = ? AND status = 'pending'
        """,
        (request_id,),
    )


def withdraw_request(conn: sqlite3.Connection, request_id: int) -> None:
    conn.execute(
        """
        UPDATE join_requests
        SET status = 'withdrawn', decided_at = datetime('now')
        WHERE id = ? AND status = 'pending'
        """,
        (request_id,),
    )


# ---------------------------------------------------------------------------
# Close post (owner action)
# ---------------------------------------------------------------------------

def close_post(conn: sqlite3.Connection, post_id: int) -> None:
    """
    Owner manually closes the post and enqueues a re-index job so the
    search process picks up the reduced status_factor (0.5).
    """
    conn.execute("BEGIN IMMEDIATE")
    try:
        conn.execute(
            "UPDATE team_posts SET status = 'closed' WHERE id = ?",
            (post_id,),
        )
        conn.execute(
            "INSERT INTO index_jobs (doc_type, source_id, op) VALUES ('P', ?, 'add')",
            (post_id,),
        )
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
