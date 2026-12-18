"""
webverse/routers/search.py
--------------------------
Search and web-results endpoints (§17.4a):
  GET /api/search?q=&category=&college=&semester=&price_max=&page=
  GET /api/web?q=
  GET /   → redirect to /search
  GET /search → serve search.html template

/api/search forwards to the P4 Search service via IPC (§11.3) and
enriches the ranked doc_ids with display data from DataVault (§5.3 step 5).

IPC connection is lazily established and cached as module-level state
(one persistent connection per service pair, §11.3).
"""

import pathlib
import secrets

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

import config
from processcore import ipc
from datavault.db import get_connection
from datavault.repos import display

router = APIRouter(tags=["search"])

_TEMPLATES = Jinja2Templates(
    directory=str(pathlib.Path(__file__).resolve().parents[1] / "templates")
)

# ---------------------------------------------------------------------------
# Lazy IPC connection to P4 Search service (§11.3 — one persistent conn)
# ---------------------------------------------------------------------------

import threading

_search_conn = None    # module-level; None until first successful connect
_external_conn = None  # module-level; None until first successful connect
_search_lock = threading.Lock()
_external_lock = threading.Lock()


def _get_search_conn():
    """
    Return the cached IPC connection to P4, reconnecting if it was lost.
    Raises ConnectionRefusedError if P4 is not reachable.
    """
    global _search_conn
    if _search_conn is None:
        authkey = ipc.make_authkey(config.IPC_SECRET)
        _search_conn = ipc.open_client(
            ipc.SERVER_ADDRESS, authkey, timeout=2.0
        )
    return _search_conn


def _invalidate_search_conn():
    global _search_conn
    if _search_conn is not None:
        try:
            _search_conn.close()
        except Exception:
            pass
    _search_conn = None


def _get_external_conn():
    """
    Return the cached IPC connection to P6, reconnecting if it was lost.
    Raises ConnectionRefusedError if P6 is not reachable.
    """
    global _external_conn
    if _external_conn is None:
        authkey = ipc.make_authkey(config.IPC_SECRET)
        _external_conn = ipc.open_client(
            ipc.EXTERNAL_ADDRESS, authkey, timeout=2.0
        )
    return _external_conn


def _invalidate_external_conn():
    global _external_conn
    if _external_conn is not None:
        try:
            _external_conn.close()
        except Exception:
            pass
    _external_conn = None


# ---------------------------------------------------------------------------
# Internal: map single-letter category codes → public group names
# ---------------------------------------------------------------------------

_CAT_TO_GROUP = {
    "R": "resources",
    "M": "marketplace",
    "P": "projects",
    "E": "events",
}

# ---------------------------------------------------------------------------
# Internal: build one display item from ranked entry + DB row
# ---------------------------------------------------------------------------

def _resource_item(entry: dict, row: dict) -> dict:
    return {
        "doc_id":   entry["doc_id"],
        "title":    row["title"],
        "score":    entry["score"],
        "college":  row.get("college"),
        "semester": row.get("semester"),
        "snippet":  row.get("description", ""),
    }


def _marketplace_item(entry: dict, row: dict) -> dict:
    return {
        "doc_id":    entry["doc_id"],
        "title":     row["title"],
        "score":     entry["score"],
        "college":   row.get("college"),
        "price_inr": row.get("price_inr"),
    }


def _project_item(entry: dict, row: dict) -> dict:
    filled      = row.get("filled", 0)
    total_slots = row.get("total_slots", 0)
    needs_parts = []
    if row.get("description"):
        needs_parts.append(row["description"][:80])
    team_str = f"Team {filled}/{total_slots}"
    snippet  = " · ".join(filter(None, needs_parts + [team_str]))
    return {
        "doc_id":  entry["doc_id"],
        "title":   row["title"],
        "score":   entry["score"],
        "status":  row.get("status", "open"),
        "snippet": snippet,
    }


def _event_item(entry: dict, row: dict) -> dict:
    body = row.get("body") or ""
    snippet = body[:140] + ("…" if len(body) > 140 else "")
    return {
        "doc_id":     entry["doc_id"],
        "title":      row["title"],
        "score":      entry["score"],
        "event_date": row.get("event_date"),
        "post_type":  row.get("post_type"),
        "snippet":    snippet,
        "link":       row.get("link"),
    }


_ITEM_BUILDERS = {
    "R": _resource_item,
    "M": _marketplace_item,
    "P": _project_item,
    "E": _event_item,
}

_DISPLAY_FETCHERS = {
    "R": display.get_resources,
    "M": display.get_listings,
    "P": display.get_team_posts,
    "E": display.get_events,
}


# ---------------------------------------------------------------------------
# Page routes
# ---------------------------------------------------------------------------

_DEFAULT_TOPICS = ["esp32", "dbms", "opencv", "operating systems", "arduino", "python", "mqtt", "robotics"]


def _portal_overview(conn) -> dict:
    """Gather lightweight portal stats and highlights for / and /search."""
    colleges = [
        dict(r)
        for r in conn.execute(
            "SELECT id, name, short_name FROM colleges ORDER BY name"
        ).fetchall()
    ]
    stats = {
        "resources": conn.execute("SELECT COUNT(*) FROM resources WHERE is_hidden = 0").fetchone()[0],
        "listings":  conn.execute("SELECT COUNT(*) FROM listings WHERE status = 'active'").fetchone()[0],
        "projects":  conn.execute("SELECT COUNT(*) FROM team_posts WHERE status = 'open'").fetchone()[0],
        "events":    conn.execute("SELECT COUNT(*) FROM events WHERE status = 'published'").fetchone()[0],
        "colleges":  len(colleges),
    }
    recent_events = [
        dict(r)
        for r in conn.execute(
            "SELECT id, title, post_type, event_date, link, body "
            "FROM events WHERE status = 'published' ORDER BY id DESC LIMIT 4"
        ).fetchall()
    ]
    recent_resources = [
        dict(r)
        for r in conn.execute(
            "SELECT r.id, r.title, r.resource_type, r.semester, r.download_count, c.short_name AS college "
            "FROM resources r LEFT JOIN colleges c ON c.id = r.college_id "
            "WHERE r.is_hidden = 0 ORDER BY r.download_count DESC, r.id DESC LIMIT 4"
        ).fetchall()
    ]
    recent_projects = [
        dict(r)
        for r in conn.execute(
            "SELECT tp.id, tp.title, tp.post_type, tp.team_size, c.short_name AS college, "
            "COALESCE(SUM(tr.filled), 0) AS filled, COALESCE(SUM(tr.slots), 0) AS total_slots "
            "FROM team_posts tp "
            "LEFT JOIN colleges c ON c.id = tp.college_id "
            "LEFT JOIN team_roles tr ON tr.post_id = tp.id "
            "WHERE tp.status = 'open' GROUP BY tp.id ORDER BY tp.id DESC LIMIT 3"
        ).fetchall()
    ]
    return {
        "colleges":         colleges,
        "stats":            stats,
        "recent_events":    recent_events,
        "recent_resources": recent_resources,
        "recent_projects":  recent_projects,
        "popular_topics":   _DEFAULT_TOPICS,
    }


@router.get("/", include_in_schema=False)
async def root(request: Request):
    """Render the CampusConnect portal landing page (index.html)."""
    with get_connection() as conn:
        ctx = _portal_overview(conn)
    return _TEMPLATES.TemplateResponse(request, "index.html", ctx)


@router.get("/search", include_in_schema=False)
async def search_page(request: Request):
    """Render the search UI (search.html)."""
    with get_connection() as conn:
        ctx = _portal_overview(conn)
    return _TEMPLATES.TemplateResponse(request, "search.html", ctx)


# ---------------------------------------------------------------------------
# API routes
# ---------------------------------------------------------------------------

@router.get("/api/suggest")
async def api_suggest(q: str = "", limit: int = 7):
    """
    Return lightweight typeahead suggestions matching *q* from live campus
    topics and active content in DataVault.
    """
    capped_limit = max(1, min(limit, 10))
    if not q.strip():
        return {"query": q, "suggestions": []}

    with get_connection() as db_conn:
        suggestions = display.suggest_queries(db_conn, q, limit=capped_limit)

    return {"query": q, "suggestions": suggestions}


@router.get("/api/search")
async def api_search(
    q: str = "",
    category: str | None = None,
    college: str | None = None,
    semester: int | None = None,
    price_max: int | None = None,
    page: int = 1,
):
    """
    Grouped internal search results (§17.4a).

    Forwards to P4 Search service via IPC (§11.3), then enriches each
    ranked doc_id with display data from DataVault (§5.3 step 5).

    Response shape:
      {"query": q, "normalized_terms": [...], "took_ms": N,
       "groups": {
         "resources":   {"total": N, "items": [...]},
         "marketplace": {"total": N, "items": [...]},
         "projects":    {"total": N, "items": [...]},
         "events":      {"total": N, "items": [...]}
       }}
    """
    # Empty query → return empty groups immediately (no IPC needed)
    if not q.strip():
        return {
            "query": q,
            "normalized_terms": [],
            "took_ms": 0,
            "groups": {
                "resources":   {"total": 0, "items": []},
                "marketplace": {"total": 0, "items": []},
                "projects":    {"total": 0, "items": []},
                "events":      {"total": 0, "items": []},
            },
        }

    # Build IPC request (§17.4b)
    request_id = secrets.token_hex(4)
    filters: dict = {}
    if category:
        filters["category"] = category
    if college:
        filters["college"] = college
    if semester is not None:
        filters["semester"] = semester
    if price_max is not None:
        filters["price_max"] = price_max

    msg = {
        "type":       "search",
        "request_id": request_id,
        "q":          q,
        "filters":    filters,
        "top_k":      5,
    }

    # Send to P4, reconnecting once on transport errors
    for attempt in range(2):
        try:
            with _search_lock:
                conn  = _get_search_conn()
                reply = ipc.request(conn, msg, timeout=3.0)
            break
        except (ConnectionRefusedError, OSError, EOFError, TimeoutError) as exc:
            _invalidate_search_conn()
            if attempt == 1:
                return JSONResponse(
                    status_code=503,
                    content={"error": {
                        "code": "search_unavailable",
                        "message": "Search service is starting up — please try again in a moment.",
                    }},
                )

    # Non-ok status from P4
    if reply.get("status") not in ("ok", "partial"):
        return JSONResponse(
            status_code=503,
            content={"error": {"code": "search_error",
                               "message": reply.get("message", "unknown")}},
        )

    raw_groups = reply.get("groups", {})
    terms      = reply.get("terms", [])
    took_ms    = reply.get("took_ms", 0)

    # Enrich each category group with display data from DataVault
    output_groups: dict = {}

    with get_connection() as db_conn:
        for cat, group_name in _CAT_TO_GROUP.items():
            raw_items = raw_groups.get(cat, {}).get("items", [])
            if not raw_items:
                output_groups[group_name] = {"total": 0, "items": []}
                continue

            # Parse source IDs from doc_id strings like "R-012" → 12
            id_map = {}   # source_id → ranked entry
            for entry in raw_items:
                doc_id = entry.get("doc_id", "")
                try:
                    source_id = int(doc_id.split("-", 1)[1])
                    id_map[source_id] = entry
                except (IndexError, ValueError):
                    continue

            # Batch-fetch display rows from DB
            fetch = _DISPLAY_FETCHERS[cat]
            rows  = fetch(db_conn, list(id_map.keys()))

            # Build output items in ranked order (missing DB rows are dropped)
            builder = _ITEM_BUILDERS[cat]
            items: list[dict] = []
            for entry in raw_items:
                doc_id = entry.get("doc_id", "")
                try:
                    source_id = int(doc_id.split("-", 1)[1])
                except (IndexError, ValueError):
                    continue
                if source_id in rows:
                    items.append(builder(entry, rows[source_id]))

            output_groups[group_name] = {"total": len(items), "items": items}

    return {
        "query":            q,
        "normalized_terms": terms,
        "took_ms":          took_ms,
        "groups":           output_groups,
    }


@router.get("/api/web")
async def api_web(q: str = ""):
    """
    External (YouTube / web) results for query q (§17.4a, §10.2).

    Forwards to P6 External-search process via IPC (EXTERNAL_ADDRESS
    127.0.0.1:6102).  Falls back to an empty list if P6 is unavailable
    so the main search results are never blocked by external-search issues.

    Response shape:
      {"status": "ok"|"cached"|"fallback",
       "items": [{"title": ..., "url": ..., "source": "youtube"|"youtube_fallback",
                  "thumb": "..."}]}
    """
    if not q.strip():
        return {"status": "fallback", "items": []}

    msg = {"type": "web", "q": q, "max_items": 3}

    # Try P6; reconnect once on transport errors; silently degrade if P6 is
    # unavailable (the browser call is best-effort, §10.2 "Separate process").
    for attempt in range(2):
        try:
            with _external_lock:
                conn  = _get_external_conn()
                reply = ipc.request(conn, msg, timeout=2.5)   # §10.2: 2.5 s budget
            return reply
        except (ConnectionRefusedError, OSError, EOFError, TimeoutError):
            _invalidate_external_conn()
            if attempt == 1:
                # P6 not reachable — return empty fallback silently
                return {"status": "fallback", "items": []}

    return {"status": "fallback", "items": []}
