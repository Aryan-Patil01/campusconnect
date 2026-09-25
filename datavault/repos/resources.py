"""
datavault/repos/resources.py
----------------------------
Repository functions for the Student Resource Hub (§6.1, §6.3, §6.4).

All writes that touch more than one table (create → enqueue job, hide →
enqueue delete job, bookmark) are wrapped in a single transaction by
passing the same sqlite3.Connection through the call.

Public API
----------
create(conn, *, uploader_id, title, description, resource_type,
       course_code, subject, semester, department, college_id,
       tags, file_path, original_name, size_bytes, sha256)
    -> dict  (the new row as returned by get())

get(conn, resource_id) -> dict | None

list_by_college(conn, college_id, *, semester=None, limit=50, offset=0)
    -> list[dict]

set_index_state(conn, resource_id, state) -> None

increment_download(conn, resource_id) -> None

hide(conn, resource_id) -> None
    Marks is_hidden=1 and enqueues a delete index job in the same transaction.

add_bookmark(conn, user_id, resource_id) -> None
remove_bookmark(conn, user_id, resource_id) -> None
list_bookmarks(conn, user_id) -> list[dict]
"""

import sqlite3


# ---------------------------------------------------------------------------
# Internal helper
# ---------------------------------------------------------------------------

def _row_to_dict(row: sqlite3.Row | None) -> dict | None:
    return dict(row) if row is not None else None


# ---------------------------------------------------------------------------
# Create
# ---------------------------------------------------------------------------

def create(
    conn: sqlite3.Connection,
    *,
    uploader_id: int,
    title: str,
    description: str | None,
    resource_type: str,
    course_code: str | None,
    subject: str | None,
    semester: int | None,
    department: str | None,
    college_id: int,
    tags: str | None,
    file_path: str,
    original_name: str,
    size_bytes: int,
    sha256: str,
) -> dict:
    """
    Insert a resources row (index_state='queued') and an index_jobs row
    in a single transaction.  Returns the newly created resource dict.

    Raises sqlite3.IntegrityError (UNIQUE constraint on sha256) if a
    duplicate file is submitted – the caller should convert this to a
    409 response.
    """
    conn.execute("BEGIN IMMEDIATE")
    try:
        cur = conn.execute(
            """
            INSERT INTO resources
                (uploader_id, title, description, resource_type,
                 course_code, subject, semester, department,
                 college_id, tags, file_path, original_name,
                 size_bytes, sha256)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                uploader_id, title, description, resource_type,
                course_code, subject, semester, department,
                college_id, tags, file_path, original_name,
                size_bytes, sha256,
            ),
        )
        resource_id = cur.lastrowid
        conn.execute(
            "INSERT INTO index_jobs (doc_type, source_id, op) VALUES ('R', ?, 'add')",
            (resource_id,),
        )
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise

    return get(conn, resource_id)


# ---------------------------------------------------------------------------
# Read
# ---------------------------------------------------------------------------

def get(conn: sqlite3.Connection, resource_id: int) -> dict | None:
    row = conn.execute(
        "SELECT * FROM resources WHERE id = ?", (resource_id,)
    ).fetchone()
    return _row_to_dict(row)


def list_by_college(
    conn: sqlite3.Connection,
    college_id: int,
    *,
    semester: int | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[dict]:
    if semester is not None:
        rows = conn.execute(
            """
            SELECT * FROM resources
            WHERE college_id = ? AND semester = ? AND is_hidden = 0
            ORDER BY created_at DESC
            LIMIT ? OFFSET ?
            """,
            (college_id, semester, limit, offset),
        ).fetchall()
    else:
        rows = conn.execute(
            """
            SELECT * FROM resources
            WHERE college_id = ? AND is_hidden = 0
            ORDER BY created_at DESC
            LIMIT ? OFFSET ?
            """,
            (college_id, limit, offset),
        ).fetchall()
    return [dict(r) for r in rows]


# ---------------------------------------------------------------------------
# Update
# ---------------------------------------------------------------------------

def set_index_state(
    conn: sqlite3.Connection, resource_id: int, state: str
) -> None:
    """Update index_state; called by the indexer/worker pipeline."""
    conn.execute(
        "UPDATE resources SET index_state = ? WHERE id = ?",
        (state, resource_id),
    )


def increment_download(conn: sqlite3.Connection, resource_id: int) -> None:
    conn.execute(
        "UPDATE resources SET download_count = download_count + 1 WHERE id = ?",
        (resource_id,),
    )


def hide(conn: sqlite3.Connection, resource_id: int) -> None:
    """
    Mark the resource hidden and enqueue a delete index job in one
    transaction so the indexer always tombstones what the DB has hidden.
    """
    conn.execute("BEGIN IMMEDIATE")
    try:
        conn.execute(
            "UPDATE resources SET is_hidden = 1 WHERE id = ?",
            (resource_id,),
        )
        conn.execute(
            "INSERT INTO index_jobs (doc_type, source_id, op) VALUES ('R', ?, 'delete')",
            (resource_id,),
        )
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise


# ---------------------------------------------------------------------------
# Bookmarks
# ---------------------------------------------------------------------------

def add_bookmark(
    conn: sqlite3.Connection, user_id: int, resource_id: int
) -> None:
    """Idempotent: silently ignores if the bookmark already exists."""
    conn.execute(
        "INSERT OR IGNORE INTO bookmarks (user_id, resource_id) VALUES (?, ?)",
        (user_id, resource_id),
    )


def remove_bookmark(
    conn: sqlite3.Connection, user_id: int, resource_id: int
) -> None:
    conn.execute(
        "DELETE FROM bookmarks WHERE user_id = ? AND resource_id = ?",
        (user_id, resource_id),
    )


def list_bookmarks(conn: sqlite3.Connection, user_id: int) -> list[dict]:
    rows = conn.execute(
        """
        SELECT r.*
        FROM resources r
        JOIN bookmarks b ON b.resource_id = r.id
        WHERE b.user_id = ? AND r.is_hidden = 0
        ORDER BY b.created_at DESC
        """,
        (user_id,),
    ).fetchall()
    return [dict(r) for r in rows]
