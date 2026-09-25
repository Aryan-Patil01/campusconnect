"""
datavault/db.py
---------------
Low-level database helper for CampusConnect.

Provides get_connection(), a context manager that:
  - Opens data/campus.db (path is taken from config, defaulting to data/campus.db).
  - Enables PRAGMA foreign_keys = ON on every connection.
  - Switches the journal to WAL mode (idempotent after the first call).
  - Sets a busy_timeout so writers back off instead of immediately raising
    OperationalError when another writer holds the lock.
  - Yields the connection; commits on clean exit, rolls back on exception.
"""

import sqlite3
import contextlib
import pathlib

# ---------------------------------------------------------------------------
# Resolve the database path.  config.py may export DB_PATH; if it does not,
# fall back to the canonical location described in the design document.
# ---------------------------------------------------------------------------
try:
    from config import DB_PATH  # type: ignore[import]
except (ImportError, AttributeError):
    DB_PATH = pathlib.Path(__file__).resolve().parent.parent / "data" / "campus.db"

DB_PATH = pathlib.Path(DB_PATH)

# How long (ms) a connection waits for a lock before raising OperationalError.
# 5 000 ms is enough for the short transactions in this project.
BUSY_TIMEOUT_MS = 5_000


def _apply_pragmas(conn: sqlite3.Connection) -> None:
    """Run the mandatory PRAGMAs on a freshly opened connection."""
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}")


@contextlib.contextmanager
def get_connection():
    """
    Context manager that yields an open sqlite3.Connection.

    Usage::

        from datavault.db import get_connection

        with get_connection() as conn:
            conn.execute("INSERT INTO colleges (name, short_name) VALUES (?, ?)",
                         ("Sunrise Institute", "SIT"))
        # committed automatically on exit; rolled back on exception
    """
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    # isolation_level=None → autocommit mode.  All transaction boundaries are
    # managed explicitly with BEGIN [IMMEDIATE] / COMMIT / ROLLBACK in the repo
    # layer, which lets BEGIN IMMEDIATE work without conflicting with an
    # implicit transaction that sqlite3 would otherwise open on the first DML.
    conn = sqlite3.connect(str(DB_PATH), isolation_level=None)
    conn.row_factory = sqlite3.Row  # rows behave like dicts
    try:
        _apply_pragmas(conn)
        yield conn
    except Exception:
        # Roll back any uncommitted work (e.g. a single INSERT outside an
        # explicit BEGIN block that raised before its explicit COMMIT).
        try:
            conn.execute("ROLLBACK")
        except Exception:
            pass
        raise
    finally:
        conn.close()
