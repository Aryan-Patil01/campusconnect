"""
datavault/repos/listings.py
---------------------------
Repository functions for the Student Marketplace (§7.1, §7.2).

Public API
----------
create(conn, *, seller_id, title, description, category, condition,
       listing_type, price_inr, college_id, tags, contact_method,
       contact_value, photo_path) -> dict

get(conn, listing_id) -> dict | None

list_active(conn, *, college_id=None, price_max=None, limit=50, offset=0)
    -> list[dict]

update(conn, listing_id, **fields) -> dict
    Allowed updatable fields: title, description, category, condition,
    listing_type, price_inr, tags, photo_path.
    Re-enqueues an 'add' index job (new version shadows old in the index).

mark_sold(conn, listing_id) -> None
    Sets status='sold' and enqueues a 'delete' index job in one transaction.

record_contact(conn, listing_id, buyer_id) -> dict
    Logs a contact_events row (idempotent on UNIQUE constraint).
    Returns the seller's contact details.

contact_count(conn, listing_id) -> int
    How many distinct buyers have revealed contact details.
"""

import sqlite3


def _row_to_dict(row: sqlite3.Row | None) -> dict | None:
    return dict(row) if row is not None else None


# ---------------------------------------------------------------------------
# Create
# ---------------------------------------------------------------------------

def create(
    conn: sqlite3.Connection,
    *,
    seller_id: int,
    title: str,
    description: str | None,
    category: str,
    condition: str,
    listing_type: str = "sell",
    price_inr: int = 0,
    college_id: int,
    tags: str | None = None,
    contact_method: str,
    contact_value: str,
    photo_path: str | None = None,
) -> dict:
    """
    Insert a listings row (status='active') and an index_jobs 'add' row
    in a single transaction.
    """
    conn.execute("BEGIN IMMEDIATE")
    try:
        cur = conn.execute(
            """
            INSERT INTO listings
                (seller_id, title, description, category, condition,
                 listing_type, price_inr, college_id, tags,
                 contact_method, contact_value, photo_path)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                seller_id, title, description, category, condition,
                listing_type, price_inr, college_id, tags,
                contact_method, contact_value, photo_path,
            ),
        )
        listing_id = cur.lastrowid
        conn.execute(
            "INSERT INTO index_jobs (doc_type, source_id, op) VALUES ('M', ?, 'add')",
            (listing_id,),
        )
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise

    return get(conn, listing_id)


# ---------------------------------------------------------------------------
# Read
# ---------------------------------------------------------------------------

def get(conn: sqlite3.Connection, listing_id: int) -> dict | None:
    row = conn.execute(
        "SELECT * FROM listings WHERE id = ?", (listing_id,)
    ).fetchone()
    return _row_to_dict(row)


def list_active(
    conn: sqlite3.Connection,
    *,
    college_id: int | None = None,
    price_max: int | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[dict]:
    clauses = ["status = 'active'"]
    params: list = []
    if college_id is not None:
        clauses.append("college_id = ?")
        params.append(college_id)
    if price_max is not None:
        clauses.append("price_inr <= ?")
        params.append(price_max)
    where = " AND ".join(clauses)
    params += [limit, offset]
    rows = conn.execute(
        f"SELECT * FROM listings WHERE {where} ORDER BY created_at DESC LIMIT ? OFFSET ?",
        params,
    ).fetchall()
    return [dict(r) for r in rows]


# ---------------------------------------------------------------------------
# Update
# ---------------------------------------------------------------------------

_UPDATABLE = frozenset(
    {"title", "description", "category", "condition",
     "listing_type", "price_inr", "tags", "photo_path"}
)


def update(
    conn: sqlite3.Connection, listing_id: int, **fields
) -> dict:
    """
    Update allowed fields and re-enqueue an 'add' index job so the indexer
    writes a new version (newest segment wins).
    """
    bad = set(fields) - _UPDATABLE
    if bad:
        raise ValueError(f"Non-updatable fields: {bad}")
    if not fields:
        return get(conn, listing_id)

    set_clause = ", ".join(f"{k} = ?" for k in fields)
    set_clause += ", updated_at = datetime('now')"
    values = list(fields.values()) + [listing_id]

    conn.execute("BEGIN IMMEDIATE")
    try:
        conn.execute(
            f"UPDATE listings SET {set_clause} WHERE id = ?", values
        )
        conn.execute(
            "INSERT INTO index_jobs (doc_type, source_id, op) VALUES ('M', ?, 'add')",
            (listing_id,),
        )
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise

    return get(conn, listing_id)


def mark_sold(conn: sqlite3.Connection, listing_id: int) -> None:
    """
    Set status='sold' and enqueue a 'delete' index job (tombstone) in one
    transaction — matching the walkthrough for M-023 in §5.2.
    """
    conn.execute("BEGIN IMMEDIATE")
    try:
        conn.execute(
            "UPDATE listings SET status = 'sold', updated_at = datetime('now') WHERE id = ?",
            (listing_id,),
        )
        conn.execute(
            "INSERT INTO index_jobs (doc_type, source_id, op) VALUES ('M', ?, 'delete')",
            (listing_id,),
        )
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise


# ---------------------------------------------------------------------------
# Contact-seller
# ---------------------------------------------------------------------------

def record_contact(
    conn: sqlite3.Connection, listing_id: int, buyer_id: int
) -> dict:
    """
    Log a contact_events row and return the seller's contact details.
    The UNIQUE(listing_id, buyer_id) constraint makes this idempotent;
    a second call raises IntegrityError which the caller converts to 409.
    """
    conn.execute(
        "INSERT INTO contact_events (listing_id, buyer_id) VALUES (?, ?)",
        (listing_id, buyer_id),
    )
    row = conn.execute(
        "SELECT contact_method, contact_value FROM listings WHERE id = ?",
        (listing_id,),
    ).fetchone()
    return dict(row) if row else {}


def contact_count(conn: sqlite3.Connection, listing_id: int) -> int:
    row = conn.execute(
        "SELECT COUNT(*) FROM contact_events WHERE listing_id = ?",
        (listing_id,),
    ).fetchone()
    return row[0]
