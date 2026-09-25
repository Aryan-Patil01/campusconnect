"""
datavault/repos/events.py
-------------------------
Repository functions for Admin-Only Events & Tech Content (§9.2, §9.3).

Public API
----------
create(conn, *, admin_id, post_type, title, body,
       event_date, link, tags) -> dict
    Inserts an events row with status='draft' (not indexed yet).

get(conn, event_id) -> dict | None

list_published(conn, *, limit=50, offset=0) -> list[dict]

publish(conn, event_id) -> dict
    Sets status='published', records published_at, enqueues an 'add'
    index job — all in one transaction.

unpublish(conn, event_id) -> dict
    Sets status='unpublished' and enqueues a 'delete' index job in one
    transaction (tombstone in the index).

update_draft(conn, event_id, **fields) -> dict
    Allowed fields: post_type, title, body, event_date, link, tags.
    Only works when status='draft' (published content must be unpublished
    first, then re-published to re-index).
"""

import sqlite3


def _row_to_dict(row: sqlite3.Row | None) -> dict | None:
    return dict(row) if row is not None else None


# ---------------------------------------------------------------------------
# Create (draft only — not yet searchable)
# ---------------------------------------------------------------------------

def create(
    conn: sqlite3.Connection,
    *,
    admin_id: int,
    post_type: str,
    title: str,
    body: str,
    event_date: str | None = None,
    link: str | None = None,
    tags: str | None = None,
) -> dict:
    cur = conn.execute(
        """
        INSERT INTO events
            (admin_id, post_type, title, body, event_date, link, tags)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (admin_id, post_type, title, body, event_date, link, tags),
    )
    return get(conn, cur.lastrowid)


# ---------------------------------------------------------------------------
# Read
# ---------------------------------------------------------------------------

def get(conn: sqlite3.Connection, event_id: int) -> dict | None:
    row = conn.execute(
        "SELECT * FROM events WHERE id = ?", (event_id,)
    ).fetchone()
    return _row_to_dict(row)


def list_published(
    conn: sqlite3.Connection,
    *,
    limit: int = 50,
    offset: int = 0,
) -> list[dict]:
    rows = conn.execute(
        """
        SELECT * FROM events
        WHERE status = 'published'
        ORDER BY published_at DESC
        LIMIT ? OFFSET ?
        """,
        (limit, offset),
    ).fetchall()
    return [dict(r) for r in rows]


# ---------------------------------------------------------------------------
# Publish / unpublish (both touch events + index_jobs → one transaction)
# ---------------------------------------------------------------------------

def publish(conn: sqlite3.Connection, event_id: int) -> dict:
    """
    Transition draft → published and enqueue an 'add' index job.
    Re-publishing an already-published event (e.g., after editing) is
    supported: it just enqueues another 'add' job whose new version will
    shadow the old one in the index.
    """
    conn.execute("BEGIN IMMEDIATE")
    try:
        conn.execute(
            """
            UPDATE events
            SET status = 'published',
                published_at = COALESCE(published_at, datetime('now'))
            WHERE id = ?
            """,
            (event_id,),
        )
        conn.execute(
            "INSERT INTO index_jobs (doc_type, source_id, op) VALUES ('E', ?, 'add')",
            (event_id,),
        )
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise

    return get(conn, event_id)


def unpublish(conn: sqlite3.Connection, event_id: int) -> dict:
    """
    Transition published → unpublished and enqueue a 'delete' index job
    (tombstone), matching §9.3 step 5.
    """
    conn.execute("BEGIN IMMEDIATE")
    try:
        conn.execute(
            "UPDATE events SET status = 'unpublished' WHERE id = ?",
            (event_id,),
        )
        conn.execute(
            "INSERT INTO index_jobs (doc_type, source_id, op) VALUES ('E', ?, 'delete')",
            (event_id,),
        )
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise

    return get(conn, event_id)


# ---------------------------------------------------------------------------
# Update draft fields
# ---------------------------------------------------------------------------

_UPDATABLE = frozenset({"post_type", "title", "body", "event_date", "link", "tags"})


def update_draft(
    conn: sqlite3.Connection, event_id: int, **fields
) -> dict:
    bad = set(fields) - _UPDATABLE
    if bad:
        raise ValueError(f"Non-updatable fields: {bad}")
    if not fields:
        return get(conn, event_id)

    # Guard: only allow editing drafts; caller must unpublish first
    row = conn.execute(
        "SELECT status FROM events WHERE id = ?", (event_id,)
    ).fetchone()
    if row and row["status"] != "draft":
        raise ValueError(
            "Only draft events can be edited directly. "
            "Unpublish the event first, edit, then re-publish."
        )

    set_clause = ", ".join(f"{k} = ?" for k in fields)
    values = list(fields.values()) + [event_id]
    conn.execute(
        f"UPDATE events SET {set_clause} WHERE id = ?", values
    )
    return get(conn, event_id)
