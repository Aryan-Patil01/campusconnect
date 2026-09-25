"""
datavault/repos/jobs.py
-----------------------
Repository functions for the index_jobs durable job ledger (§11.2B, §13).

The ledger is the crash-safe buffer between the API server and the indexer.
Every job enqueued here will be retried up to 3 times if a worker dies.

Public API
----------
enqueue(conn, doc_type, source_id, op) -> dict
    Insert a new index_jobs row with status='pending'.
    doc_type is one of 'R', 'M', 'P', 'E'.
    op is 'add' or 'delete'.

claim(conn, worker_id, *, limit=1) -> list[dict]
    Atomically move up to `limit` 'pending' jobs to 'processing' and
    record which worker claimed them.  Returns the claimed rows.
    Uses BEGIN IMMEDIATE so two workers can't claim the same job.

mark_extracted(conn, job_id, spool_path) -> None
    Worker finished extraction; indexer still needs to flush.

mark_indexed(conn, job_ids) -> None
    Indexer confirms the jobs are in the segment.

mark_failed(conn, job_id, error) -> None
    Increment attempts; if attempts >= 3 set status='failed', else
    reset to 'pending' so the next dispatcher tick retries it.

get(conn, job_id) -> dict | None

list_pending(conn, *, limit=50) -> list[dict]
    Pending jobs ordered by id (FIFO).

requeue_lost(conn, worker_id) -> int
    Reset any 'processing' jobs claimed by a dead worker back to
    'pending'.  Returns the number of jobs reset.
    Called by the supervisor when a worker is restarted (§11.5).
"""

import sqlite3

MAX_ATTEMPTS = 3


def _row_to_dict(row: sqlite3.Row | None) -> dict | None:
    return dict(row) if row is not None else None


# ---------------------------------------------------------------------------
# Enqueue
# ---------------------------------------------------------------------------

def enqueue(
    conn: sqlite3.Connection,
    doc_type: str,
    source_id: int,
    op: str,
) -> dict:
    """
    Insert a new pending job.  Callers that also write the source row
    (e.g., resources.create) do this inside their own transaction; callers
    that only need to enqueue (e.g., publish) call this standalone.
    """
    cur = conn.execute(
        """
        INSERT INTO index_jobs (doc_type, source_id, op)
        VALUES (?, ?, ?)
        """,
        (doc_type, source_id, op),
    )
    return get(conn, cur.lastrowid)


# ---------------------------------------------------------------------------
# Claim (atomic, single-writer, FIFO)
# ---------------------------------------------------------------------------

def claim(
    conn: sqlite3.Connection,
    worker_id: str,
    *,
    limit: int = 1,
) -> list[dict]:
    """
    Claim up to `limit` pending jobs for the given worker.

    BEGIN IMMEDIATE ensures that two concurrent processes (e.g., two
    dispatcher ticks that overlap on a fast machine) cannot claim the
    same row — one will block on the lock and re-read after the other
    commits, at which point the rows are already 'processing'.
    """
    conn.execute("BEGIN IMMEDIATE")
    try:
        rows = conn.execute(
            """
            SELECT id FROM index_jobs
            WHERE status = 'pending'
            ORDER BY id
            LIMIT ?
            """,
            (limit,),
        ).fetchall()

        if not rows:
            conn.execute("COMMIT")
            return []

        ids = [r[0] for r in rows]
        placeholders = ",".join("?" * len(ids))
        conn.execute(
            f"""
            UPDATE index_jobs
            SET status = 'processing',
                claimed_by = ?,
                updated_at = datetime('now')
            WHERE id IN ({placeholders})
            """,
            [worker_id] + ids,
        )
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise

    return [get(conn, job_id) for job_id in ids]


# ---------------------------------------------------------------------------
# Progress updates
# ---------------------------------------------------------------------------

def mark_extracted(
    conn: sqlite3.Connection, job_id: int, spool_path: str
) -> None:
    conn.execute(
        """
        UPDATE index_jobs
        SET status = 'extracted',
            spool_path = ?,
            updated_at = datetime('now')
        WHERE id = ?
        """,
        (spool_path, job_id),
    )


def mark_indexed(conn: sqlite3.Connection, job_ids: list[int]) -> None:
    if not job_ids:
        return
    placeholders = ",".join("?" * len(job_ids))
    conn.execute(
        f"""
        UPDATE index_jobs
        SET status = 'indexed', updated_at = datetime('now')
        WHERE id IN ({placeholders})
        """,
        job_ids,
    )


def mark_failed(
    conn: sqlite3.Connection, job_id: int, error: str
) -> None:
    """
    Increment attempt counter.  If below MAX_ATTEMPTS, reset to 'pending'
    so the dispatcher retries it; otherwise set permanently to 'failed'.
    """
    conn.execute(
        """
        UPDATE index_jobs
        SET attempts = attempts + 1,
            error = ?,
            status = CASE WHEN attempts + 1 >= ? THEN 'failed' ELSE 'pending' END,
            claimed_by = NULL,
            updated_at = datetime('now')
        WHERE id = ?
        """,
        (error, MAX_ATTEMPTS, job_id),
    )


# ---------------------------------------------------------------------------
# Read
# ---------------------------------------------------------------------------

def get(conn: sqlite3.Connection, job_id: int) -> dict | None:
    row = conn.execute(
        "SELECT * FROM index_jobs WHERE id = ?", (job_id,)
    ).fetchone()
    return _row_to_dict(row)


def list_pending(
    conn: sqlite3.Connection, *, limit: int = 50
) -> list[dict]:
    rows = conn.execute(
        "SELECT * FROM index_jobs WHERE status = 'pending' ORDER BY id LIMIT ?",
        (limit,),
    ).fetchall()
    return [dict(r) for r in rows]


# ---------------------------------------------------------------------------
# Recovery helper
# ---------------------------------------------------------------------------

def requeue_lost(conn: sqlite3.Connection, worker_id: str) -> int:
    """
    Reset in-flight jobs from a dead worker back to 'pending' so the
    dispatcher can reassign them.  Returns the number of rows affected.
    """
    cur = conn.execute(
        """
        UPDATE index_jobs
        SET status = 'pending',
            claimed_by = NULL,
            updated_at = datetime('now')
        WHERE status = 'processing' AND claimed_by = ?
        """,
        (worker_id,),
    )
    return cur.rowcount
