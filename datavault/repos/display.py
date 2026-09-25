"""
datavault/repos/display.py
---------------------------
Batched display-data queries for the search results page (§5.3 step 5).

The Search+Ranking pipeline returns a list of doc_ids per category
("R-012", "M-007", …).  These functions translate that into the rich
display rows the browser needs — titles, snippets, prices, live team
status — with a single  WHERE id IN (...)  query per category.

The index *finds*; the database holds the truth.

Public API
----------
get_resources(conn, ids)   -> dict[int, dict]
get_listings(conn, ids)    -> dict[int, dict]
get_team_posts(conn, ids)  -> dict[int, dict]
get_events(conn, ids)      -> dict[int, dict]

Each function returns {source_id: display_dict}.
Missing or hidden rows are silently absent from the result (the search
result for that doc_id will be dropped by the caller).
"""

import sqlite3


# ---------------------------------------------------------------------------
# Internal helper
# ---------------------------------------------------------------------------

def _in_clause(ids: list[int]) -> tuple[str, list]:
    """
    Build a SQL  IN (?,?,...)  clause and the matching parameter list.
    Returns ('', []) for an empty id list so callers can short-circuit.
    """
    if not ids:
        return "", []
    placeholders = ",".join("?" * len(ids))
    return f"({placeholders})", list(ids)


# ---------------------------------------------------------------------------
# Resources (doc_type "R")
# ---------------------------------------------------------------------------

def get_resources(
    conn: sqlite3.Connection,
    ids: list[int],
) -> "dict[int, dict]":
    """
    Return display dicts for a list of resource IDs.

    Output shape per item:
        {
            "id": 12,
            "title": "...",
            "description": "...",   # used as snippet
            "resource_type": "notes",
            "semester": 6,
            "college": "SIT",       # short_name from colleges
            "download_count": 42,
        }

    Hidden resources are excluded.
    """
    if not ids:
        return {}

    clause, params = _in_clause(ids)
    rows = conn.execute(
        f"""
        SELECT r.id,
               r.title,
               r.description,
               r.resource_type,
               r.semester,
               r.download_count,
               c.short_name  AS college
        FROM   resources r
        LEFT   JOIN colleges c ON c.id = r.college_id
        WHERE  r.id IN {clause}
          AND  r.is_hidden = 0
        """,
        params,
    ).fetchall()

    return {row["id"]: dict(row) for row in rows}


# ---------------------------------------------------------------------------
# Listings (doc_type "M")
# ---------------------------------------------------------------------------

def get_listings(
    conn: sqlite3.Connection,
    ids: list[int],
) -> "dict[int, dict]":
    """
    Return display dicts for a list of listing IDs.

    Output shape per item:
        {
            "id": 7,
            "title": "...",
            "description": "...",
            "category": "microcontroller",
            "condition": "new",
            "listing_type": "sell",
            "price_inr": 450,
            "status": "active",
            "college": "SIT",
        }

    Only active listings are returned; sold/removed are excluded.
    """
    if not ids:
        return {}

    clause, params = _in_clause(ids)
    rows = conn.execute(
        f"""
        SELECT l.id,
               l.title,
               l.description,
               l.category,
               l.condition,
               l.listing_type,
               l.price_inr,
               l.status,
               c.short_name  AS college
        FROM   listings l
        LEFT   JOIN colleges c ON c.id = l.college_id
        WHERE  l.id IN {clause}
          AND  l.status = 'active'
        """,
        params,
    ).fetchall()

    return {row["id"]: dict(row) for row in rows}


# ---------------------------------------------------------------------------
# Team posts (doc_type "P")
# ---------------------------------------------------------------------------

def get_team_posts(
    conn: sqlite3.Connection,
    ids: list[int],
) -> "dict[int, dict]":
    """
    Return display dicts for a list of team_post IDs, including live
    slot counts aggregated from team_roles.

    Output shape per item:
        {
            "id": 14,
            "title": "...",
            "description": "...",
            "post_type": "project",
            "status": "open",
            "college": "SIT",
            "team_size": 4,
            "filled": 2,        # total filled slots across all roles
            "total_slots": 4,   # total slots across all roles
        }
    """
    if not ids:
        return {}

    clause, params = _in_clause(ids)
    rows = conn.execute(
        f"""
        SELECT tp.id,
               tp.title,
               tp.description,
               tp.post_type,
               tp.status,
               tp.team_size,
               c.short_name   AS college,
               COALESCE(SUM(tr.filled), 0)  AS filled,
               COALESCE(SUM(tr.slots),  0)  AS total_slots
        FROM   team_posts tp
        LEFT   JOIN colleges c   ON c.id  = tp.college_id
        LEFT   JOIN team_roles tr ON tr.post_id = tp.id
        WHERE  tp.id IN {clause}
        GROUP  BY tp.id
        """,
        params,
    ).fetchall()

    return {row["id"]: dict(row) for row in rows}


# ---------------------------------------------------------------------------
# Events (doc_type "E")
# ---------------------------------------------------------------------------

def get_events(
    conn: sqlite3.Connection,
    ids: list[int],
) -> "dict[int, dict]":
    """
    Return display dicts for a list of event IDs.

    Output shape per item:
        {
            "id": 5,
            "title": "...",
            "body": "...",      # used as snippet
            "post_type": "workshop",
            "event_date": "2026-10-10",
            "link": "https://...",
            "status": "published",
        }

    Only published events are returned.
    """
    if not ids:
        return {}

    clause, params = _in_clause(ids)
    rows = conn.execute(
        f"""
        SELECT id,
               title,
               body,
               post_type,
               event_date,
               link,
               status
        FROM   events
        WHERE  id IN {clause}
          AND  status = 'published'
        """,
        params,
    ).fetchall()

    return {row["id"]: dict(row) for row in rows}
