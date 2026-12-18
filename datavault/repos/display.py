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


# ---------------------------------------------------------------------------
# Search autocomplete suggestions
# ---------------------------------------------------------------------------

def _escape_like(value: str) -> str:
    """Escape SQLite LIKE special wildcards using backslash escape char."""
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def suggest_queries(
    conn: sqlite3.Connection,
    q: str,
    *,
    limit: int = 7,
) -> list[dict]:
    """
    Return up to *limit* typeahead query suggestions matching prefix/substring *q*
    across visible CampusConnect topics (tags/subjects/course codes) and active
    resources, listings, team posts, and published events.
    """
    import re

    raw = q.strip()
    if not raw or limit <= 0:
        return []

    q_lower = raw.lower()
    q_norm = re.sub(r"[-\s_]+", "", q_lower)
    like_raw = f"%{_escape_like(q_lower)}%"
    like_norm = f"%{_escape_like(q_norm)}%"

    sources = [
        (
            "resource",
            "SELECT title, tags, COALESCE(course_code, '') || ',' || COALESCE(subject, '') AS extra "
            "FROM resources WHERE is_hidden = 0 "
            "AND (lower(title) LIKE ? ESCAPE '\\' OR lower(COALESCE(tags,'')) LIKE ? ESCAPE '\\' "
            "OR replace(replace(lower(title), '-', ''), ' ', '') LIKE ? ESCAPE '\\' "
            "OR lower(COALESCE(subject,'')) LIKE ? ESCAPE '\\' "
            "OR lower(COALESCE(course_code,'')) LIKE ? ESCAPE '\\') "
            "LIMIT 40",
            (like_raw, like_raw, like_norm, like_raw, like_raw),
        ),
        (
            "marketplace",
            "SELECT title, tags, COALESCE(category, '') AS extra "
            "FROM listings WHERE status = 'active' "
            "AND (lower(title) LIKE ? ESCAPE '\\' OR lower(COALESCE(tags,'')) LIKE ? ESCAPE '\\' "
            "OR replace(replace(lower(title), '-', ''), ' ', '') LIKE ? ESCAPE '\\') "
            "LIMIT 30",
            (like_raw, like_raw, like_norm),
        ),
        (
            "project",
            "SELECT title, tags, '' AS extra "
            "FROM team_posts WHERE 1=1 "
            "AND (lower(title) LIKE ? ESCAPE '\\' OR lower(COALESCE(tags,'')) LIKE ? ESCAPE '\\' "
            "OR replace(replace(lower(title), '-', ''), ' ', '') LIKE ? ESCAPE '\\') "
            "LIMIT 30",
            (like_raw, like_raw, like_norm),
        ),
        (
            "event",
            "SELECT title, tags, COALESCE(post_type, '') AS extra "
            "FROM events WHERE status = 'published' "
            "AND (lower(title) LIKE ? ESCAPE '\\' OR lower(COALESCE(tags,'')) LIKE ? ESCAPE '\\' "
            "OR replace(replace(lower(title), '-', ''), ' ', '') LIKE ? ESCAPE '\\') "
            "LIMIT 30",
            (like_raw, like_raw, like_norm),
        ),
    ]

    topic_counts: dict[str, int] = {}
    topic_display: dict[str, str] = {}
    item_candidates: list[tuple[str, str]] = []

    def _matches(text: str) -> bool:
        tl = text.lower()
        if q_lower in tl:
            return True
        if q_norm and q_norm in re.sub(r"[-\s_]+", "", tl):
            return True
        return False

    for kind, sql, params in sources:
        for row in conn.execute(sql, params).fetchall():
            title = (row["title"] or "").strip()
            if title and _matches(title):
                item_candidates.append((title, kind))

            raw_tags = [
                t.strip()
                for t in ((row["tags"] or "") + "," + (row["extra"] or "")).split(",")
                if t.strip()
            ]
            matching_row_tags: list[str] = []
            all_clean_tags: list[str] = []
            for tag in raw_tags:
                clean = tag.strip().lower()
                if len(clean) < 2 or clean in {"notes", "other", "project"}:
                    continue
                all_clean_tags.append(clean)
                if _matches(clean):
                    matching_row_tags.append(clean)
                    topic_counts[clean] = topic_counts.get(clean, 0) + 1
                    topic_display.setdefault(clean, tag.strip())

            # Suggest two-word topic combos (e.g. "esp32 iot") grounded in item tags
            if matching_row_tags:
                anchor = matching_row_tags[0]
                for partner in all_clean_tags:
                    if partner != anchor and len(partner) >= 2:
                        combo = f"{anchor} {partner}"
                        topic_counts[combo] = topic_counts.get(combo, 0) + 1
                        topic_display.setdefault(combo, combo)
                        break

    word_re = re.compile(r"\b" + re.escape(q_lower))

    def _rank_key(text: str, kind: str, freq: int) -> tuple:
        tl = text.lower()
        tn = re.sub(r"[-\s_]+", "", tl)
        if tl.startswith(q_lower) or (q_norm and tn.startswith(q_norm)):
            tier = 0
        elif word_re.search(tl):
            tier = 1
        else:
            tier = 2
        is_item = 1 if kind != "topic" else 0
        is_combo = 1 if (kind == "topic" and " " in tl) else 0
        return (tier, is_item, is_combo, -freq, len(tl), tl)

    scored: list[tuple[tuple, str, str]] = []
    for norm_text, freq in topic_counts.items():
        disp = topic_display[norm_text]
        scored.append((_rank_key(disp, "topic", freq), disp, "topic"))
    for title, kind in item_candidates:
        scored.append((_rank_key(title, kind, 1), title, kind))

    scored.sort(key=lambda x: x[0])

    out: list[dict] = []
    seen_keys: set[str] = set()
    for _, text, kind in scored:
        dedup_key = re.sub(r"[-\s_]+", "", text.lower())
        if dedup_key in seen_keys:
            continue
        seen_keys.add(dedup_key)
        out.append({"text": text, "kind": kind})
        if len(out) >= limit:
            break

    return out
