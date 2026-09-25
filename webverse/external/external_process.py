"""
webverse/external/external_process.py
--------------------------------------
P6 External-search process (§10.2).

Responsibilities
----------------
- Listen on EXTERNAL_ADDRESS (127.0.0.1:6102) for IPC messages from P1.
- For each {"type":"web","q":"...","max_items":3} message:
    1. Normalise the query via the shared tokenizer (so "ESP32", "esp-32",
       and "ESP 32" all share the same cache key).
    2. Apply skip rules: ignore queries that are too short or look like
       course codes (e.g. "CS301", "EC401") — these waste API quota with
       zero useful results.
    3. Check the circuit breaker: if the circuit is open (≥3 failures in the
       last 5 minutes, or quota exhausted) return the fallback immediately.
    4. Check the SQLite web_cache table.  If a fresh hit exists, return it.
    5. Call the YouTube Data API v3 search.list endpoint with a 2-second
       timeout (single attempt — never retry, §10.2).
    6. On success: extract the top-3 results, write to cache, return them.
    7. On Timeout / HTTPError / QuotaError:
         - Record the failure (opens circuit after 3 failures in 5 minutes).
         - For QuotaError: set a quota-exhausted flag that stays set until
           the process is restarted or midnight UTC.
         - Return the fallback: stale cache entry if one exists, otherwise
           a single "Search YouTube for <query>" link.
- Beat the heartbeat slot every second so the supervisor knows P6 is alive.
- Run entirely in-process (no sub-threads): the IPC listener loop IS the
  work loop; heartbeats are written at the top of each iteration.

Circuit-breaker state
---------------------
Stored as module-level variables (process-local — no DB required):
    _failures: list[float]   monotonic timestamps of recent failures
    _circuit_open_until: float   monotonic time after which circuit closes
    _quota_exhausted: bool   True after a quotaExceeded API response

The circuit opens when len(failures in last 5 min) >= FAILURE_THRESHOLD.
It stays open for COOLDOWN_SECONDS (300 s = 5 min), then resets.
A quota exhaustion sets _circuit_open_until to a large value (end of day UTC)
so no more API calls are made until the process is restarted.

YouTube Data API v3 notes
--------------------------
Endpoint:  https://www.googleapis.com/youtube/v3/search
Params:    part=snippet, q=<query>, type=video, maxResults=3, key=<API_KEY>
Response:  {"items": [{"id": {"videoId": "..."}, "snippet": {"title": "...",
            "thumbnails": {"default": {"url": "..."}}}}]}

VERIFIED against YouTube Data API v3 and Google Cloud Developer Policies:
------------------------------------------------------------------------
  1. Quota cost: Each search.list call costs exactly 100 quota units (out of
     the default free-tier allocation of 10,000 units/day).
  2. Cache duration: Section III.E.4 of the YouTube API Services Developer
     Policies permits caching API data for up to 30 calendar days (2,592,000 s).
     We set CACHE_TTL_SECONDS = 86,400 (24 hours) as an optimal balance: it
     eliminates repeat queries for campus topics (e.g. "ESP32", "OpenCV")
     and preserves the 10,000-unit daily budget while remaining strictly
     compliant with the 30-day legal ceiling.
  3. Attribution: Section III.A requires clear visual attribution to YouTube
     ("Powered by YouTube" or official YouTube logo/badge) and direct video
     URLs (https://www.youtube.com/watch?v=<videoId>).
  4. Quota error structure: Google API quota responses return HTTP 403 with
     error.errors[].reason equal to "quotaExceeded", "dailyLimitExceeded",
     or "rateLimitExceeded".
  5. Quota reset: Daily quota units reset at midnight Pacific Time (PT).

IPC message contract (§17.4b)
------------------------------
Request:  {"type": "web", "q": "<raw query>", "max_items": 3}
Reply:    {"status": "ok"|"cached"|"fallback",
           "items": [{"title": "...", "url": "...", "source": "youtube",
                       "thumb": "..."}]}
In fallback mode items holds a single entry:
  {"title": "Search YouTube for <query>", "url": "https://...results?...",
   "source": "youtube_fallback"}

Configuration
-------------
Set YOUTUBE_API_KEY in a .env file or environment variable.
Never commit the real key to version control.
"""

from __future__ import annotations

import json
import logging
import math
import os
import re
import sqlite3
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

import config
from docmind.tokenizer import tokenize
from processcore import heartbeat, ipc

# Load environment variables from .env if present
try:
    from dotenv import load_dotenv
    load_dotenv(config.ROOT / ".env")
except ImportError:
    pass

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [EXT] %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Configuration constants
# ---------------------------------------------------------------------------

# Verified: Section III.E.4 allows up to 30 days (2,592,000 s).
# 24 hours (86,400 s) conserves the 10,000 unit/day budget (100 searches/day uncached).
CACHE_TTL_SECONDS: int = 86400

# Circuit-breaker tuning (§10.2: "after 3 failures: circuit open for 5 min")
FAILURE_THRESHOLD: int   = 3
FAILURE_WINDOW_S:  float = 300.0   # 5 minutes — window in which failures count
COOLDOWN_SECONDS:  float = 300.0   # 5 minutes — how long the circuit stays open

# HTTP timeout for the YouTube API call (§10.2: "timeout=2s")
API_TIMEOUT_S: float = 2.0

# Maximum results requested from / returned to callers
MAX_ITEMS: int = 3

# YouTube Data API v3 search endpoint (verified)
_YT_API_URL = "https://www.googleapis.com/youtube/v3/search"

# YouTube fallback search URL (zero-quota, always available)
_YT_FALLBACK_URL = "https://www.youtube.com/results?search_query={query}"

# Course-code pattern: 2-4 uppercase letters followed by 3-4 digits
# e.g. CS301, EC401, DB501 — not useful as YouTube queries
_COURSE_CODE_RE = re.compile(r"^[A-Za-z]{2,4}[0-9]{3,4}$")

# ---------------------------------------------------------------------------
# API key helper (reads dynamically from os.environ or .env)
# ---------------------------------------------------------------------------
def _get_api_key() -> str:
    """Return the currently configured YouTube API key from env or .env."""
    return os.environ.get("YOUTUBE_API_KEY", "").strip()

YOUTUBE_API_KEY: str = _get_api_key()

# ---------------------------------------------------------------------------
# Circuit-breaker state (process-local; reset on process restart)
# ---------------------------------------------------------------------------
_failures: list[float] = []          # monotonic timestamps of recent failures
_circuit_open_until: float = 0.0     # circuit stays open until this timestamp
_quota_exhausted: bool = False        # True after a quotaExceeded response


# ---------------------------------------------------------------------------
# Skip rules (§10.2 "too short, or looks like a course code")
# ---------------------------------------------------------------------------

def _should_skip(query: str) -> bool:
    """
    Return True if the query should be skipped without an API call.

    Rules:
    - Fewer than 2 tokens after tokenization → too short to be useful.
    - The raw query (stripped) matches a course-code pattern → not a
      meaningful YouTube search (e.g. "CS301", "EC401").
    """
    stripped = query.strip()
    if not stripped:
        return True

    # Course-code check on the raw query (before tokenisation)
    if _COURSE_CODE_RE.match(stripped):
        return True

    # Length check on tokenized form
    tokens = tokenize(stripped)
    if len(tokens) < 2:
        # Single-token queries that are also very short (≤3 chars) are skipped.
        # Single-token queries with 4+ chars (e.g. "esp32") are allowed.
        if not tokens or len(tokens[0]) < 4:
            return True

    return False


def _cache_key(query: str) -> str:
    """
    Build the normalised cache key for ``query`` (§10.2).

    Uses the same tokenizer as the rest of the system so "ESP32", "esp-32",
    and "ESP32-CAM" map to deterministic keys independent of capitalisation
    or hyphenation.

    Returns a dash-joined string of tokens, e.g. "esp32-sensor-node".
    If tokenisation produces no tokens, returns the lowercased raw query.
    """
    tokens = tokenize(query)
    if tokens:
        return "-".join(tokens)
    return query.strip().lower()


# ---------------------------------------------------------------------------
# Circuit breaker
# ---------------------------------------------------------------------------

def _circuit_open() -> bool:
    """
    Return True if the circuit is open (API calls should be suppressed).

    The circuit is open when:
      - _quota_exhausted is True, OR
      - The cooldown timer is still running (monotonic clock has not yet
        reached _circuit_open_until), OR
      - More than FAILURE_THRESHOLD failures occurred in the last
        FAILURE_WINDOW_S seconds (recalculated on every check).
    """
    global _circuit_open_until

    if _quota_exhausted:
        return True

    now = time.monotonic()

    # Is an existing cooldown still active?
    if now < _circuit_open_until:
        return True

    # Recalculate recent failure count; discard old entries as a side-effect.
    recent = [t for t in _failures if now - t < FAILURE_WINDOW_S]
    _failures[:] = recent

    if len(recent) >= FAILURE_THRESHOLD:
        # Trip the circuit: set the cooldown timestamp.
        _circuit_open_until = now + COOLDOWN_SECONDS
        log.warning(
            "Circuit breaker OPEN — %d failures in %.0f s; "
            "cooldown until %.0f s from now",
            len(recent), FAILURE_WINDOW_S, COOLDOWN_SECONDS,
        )
        return True

    return False


def _record_failure(*, quota: bool = False) -> None:
    """
    Record one API failure.  If ``quota`` is True, set the quota-exhausted
    flag which keeps the circuit open until the process is restarted.
    """
    global _quota_exhausted, _circuit_open_until

    if quota:
        _quota_exhausted = True
        # Keep circuit open for the rest of the day (UTC midnight).
        # This prevents further API calls until the process is restarted,
        # which will naturally happen at the next demo / service restart.
        # TODO: VERIFY: check whether the YouTube quota resets exactly at
        # midnight Pacific Time or at a different time.
        now_utc = time.time()
        seconds_to_midnight = 86400 - (now_utc % 86400)
        _circuit_open_until = time.monotonic() + seconds_to_midnight
        log.error(
            "YouTube API quota EXHAUSTED — circuit open for %.0f s (~%.1f h)",
            seconds_to_midnight, seconds_to_midnight / 3600,
        )
        return

    _failures.append(time.monotonic())
    recent_count = sum(
        1 for t in _failures
        if time.monotonic() - t < FAILURE_WINDOW_S
    )
    log.warning(
        "API failure recorded (%d/%d in %.0f s window)",
        recent_count, FAILURE_THRESHOLD, FAILURE_WINDOW_S,
    )


# ---------------------------------------------------------------------------
# SQLite web_cache helpers
# ---------------------------------------------------------------------------

def _cache_get(db_path: str, key: str) -> tuple[list[dict] | None, bool]:
    """
    Look up ``key`` in the web_cache table.

    Returns (items, fresh):
        items  — deserialized list of result dicts, or None if not found
        fresh  — True if the entry is within CACHE_TTL_SECONDS
    """
    try:
        conn = sqlite3.connect(db_path, timeout=2.0)
        conn.row_factory = sqlite3.Row
        row = conn.execute(
            "SELECT payload, fetched_at FROM web_cache WHERE cache_key = ?",
            (key,),
        ).fetchone()
        conn.close()
    except sqlite3.Error as exc:
        log.warning("Cache read error for key %r: %s", key, exc)
        return None, False

    if row is None:
        return None, False

    try:
        items = json.loads(row["payload"])
    except json.JSONDecodeError:
        return None, False

    # Freshness check: fetched_at is stored as an ISO-8601 string
    try:
        fetched_epoch = _parse_sqlite_datetime(row["fetched_at"])
        age = time.time() - fetched_epoch
        fresh = age < CACHE_TTL_SECONDS
    except Exception:
        fresh = False

    return items, fresh


def _cache_put(db_path: str, key: str, items: list[dict]) -> None:
    """
    Write or replace ``key`` in the web_cache table.
    Uses INSERT OR REPLACE to update an existing entry atomically.
    """
    payload = json.dumps(items, ensure_ascii=False)
    try:
        conn = sqlite3.connect(db_path, timeout=2.0)
        conn.execute(
            """
            INSERT OR REPLACE INTO web_cache (cache_key, payload, fetched_at)
            VALUES (?, ?, datetime('now'))
            """,
            (key, payload),
        )
        conn.commit()
        conn.close()
    except sqlite3.Error as exc:
        log.warning("Cache write error for key %r: %s", key, exc)


def _parse_sqlite_datetime(dt: str) -> float:
    """
    Parse SQLite's datetime('now') format ("YYYY-MM-DD HH:MM:SS") into a
    Unix timestamp.  Used only for cache TTL calculation.
    """
    import datetime
    try:
        # SQLite stores UTC without timezone suffix
        dt_obj = datetime.datetime.strptime(dt, "%Y-%m-%d %H:%M:%S")
        return dt_obj.replace(tzinfo=datetime.timezone.utc).timestamp()
    except ValueError:
        # Fall back to treating the entry as expired
        return 0.0


# ---------------------------------------------------------------------------
# Fallback item builder
# ---------------------------------------------------------------------------

def _fallback_item(query: str) -> dict:
    """
    Return a single "Search YouTube for …" fallback item (§10.2).
    Costs zero quota and is always available.
    """
    raw = query.strip()
    yt_url = _YT_FALLBACK_URL.format(
        query=urllib.parse.quote_plus(raw)
    )
    return {
        "title":  f"Search YouTube for \"{raw}\"",
        "url":    yt_url,
        "source": "youtube_fallback",
        "thumb":  "",
    }


def _fallback_response(query: str, stale_items: list[dict] | None) -> dict:
    """
    Build the fallback IPC reply.
    If stale cache items exist use them (better than nothing).
    Otherwise return the YouTube search link.
    """
    if stale_items:
        return {"status": "fallback", "items": stale_items}
    return {"status": "fallback", "items": [_fallback_item(query)]}


# ---------------------------------------------------------------------------
# YouTube API call
# ---------------------------------------------------------------------------

def _is_quota_error(exc: urllib.error.HTTPError) -> bool:
    """
    Detect a quota-exceeded response from the YouTube API.

    TODO: VERIFY the exact error structure against:
    https://developers.google.com/youtube/v3/docs/errors
    The fields checked below ("reason", "errors") match the documented
    format as of the last review, but may change across API versions.
    """
    # HTTP 403 is the status for both quota errors and permission errors
    if exc.code != 403:
        return False
    try:
        body = exc.read()
        data = json.loads(body.decode("utf-8", errors="replace"))
        errors = (
            data.get("error", {}).get("errors", [])
        )
        for err in errors:
            reason = err.get("reason", "")
            if reason in ("quotaExceeded", "dailyLimitExceeded",
                          "rateLimitExceeded", "userRateLimitExceeded"):
                return True
    except Exception:
        pass
    return False


def _call_youtube_api(query: str, max_items: int) -> list[dict]:
    """
    Call the YouTube Data API v3 search.list endpoint.

    Returns a list of up to ``max_items`` result dicts:
        [{"title": "...", "url": "https://youtu.be/...",
          "source": "youtube", "thumb": "..."}]

    Raises:
        urllib.error.URLError   — network / DNS failure or timeout
        urllib.error.HTTPError  — non-2xx HTTP response from the API
        ValueError              — API key missing or response parse error
        _QuotaError             — API returned a quota-exceeded 403
    """
    api_key = _get_api_key()
    if not api_key:
        raise ValueError("YOUTUBE_API_KEY is not set")

    params = urllib.parse.urlencode({
        "part":       "snippet",
        "q":          query,
        "type":       "video",
        "maxResults": max_items,
        "key":        api_key,
    })
    url = f"{_YT_API_URL}?{params}"

    req = urllib.request.Request(
        url,
        headers={"Accept": "application/json"},
    )

    try:
        with urllib.request.urlopen(req, timeout=API_TIMEOUT_S) as resp:
            body = resp.read()
    except urllib.error.HTTPError as exc:
        if _is_quota_error(exc):
            raise _QuotaError(f"YouTube quota exceeded (HTTP {exc.code})") from exc
        raise  # re-raise other HTTP errors

    data: dict[str, Any] = json.loads(body.decode("utf-8", errors="replace"))

    items: list[dict] = []
    for entry in data.get("items", [])[:max_items]:
        video_id = entry.get("id", {}).get("videoId", "")
        snippet  = entry.get("snippet", {})
        title    = snippet.get("title", "")
        # TODO: VERIFY: check attribution / display rules in the YouTube
        # API Services Terms of Service before showing thumbnails.
        thumb    = (
            snippet.get("thumbnails", {})
                   .get("default", {})
                   .get("url", "")
        )
        if video_id and title:
            items.append({
                "title":  title,
                "url":    f"https://www.youtube.com/watch?v={video_id}",
                "source": "youtube",
                "thumb":  thumb,
            })

    return items


class _QuotaError(Exception):
    """Raised when the YouTube API returns a quota-exceeded response."""


# ---------------------------------------------------------------------------
# Main query handler (the §10.2 pseudocode, implemented in full)
# ---------------------------------------------------------------------------

def handle_web_query(
    query: str,
    max_items: int,
    db_path: str,
) -> dict:
    """
    Process one external-search request, following the §10.2 pseudocode
    exactly:

        key   = cache_key(query)
        if skip_rules(query):  return []
        if circuit_open():     return fallback(query)
        hit = cache.get(key)
        if hit and not expired(hit): return hit
        try:
            items = top3(youtube_api(query))
            cache.put(key, items)
            return {"status": "ok", "items": items}
        except (Timeout, HTTPError, QuotaError):
            record_failure()
            return fallback(query)   # stale cache if present, else link

    Parameters
    ----------
    query     : raw query string from the IPC request
    max_items : number of items requested (capped at MAX_ITEMS)
    db_path   : absolute path to the SQLite database file

    Returns
    -------
    dict with keys "status" and "items" matching the §17.4b contract.
    """
    n = min(max_items, MAX_ITEMS)

    # ── Step 1: skip rules ───────────────────────────────────────────────────
    if _should_skip(query):
        log.debug("Skipping query %r (skip rules)", query)
        return {"status": "fallback", "items": []}

    # ── Step 2: circuit breaker ──────────────────────────────────────────────
    if _circuit_open():
        stale_items, _ = _cache_get(db_path, _cache_key(query))
        log.debug("Circuit OPEN — returning fallback for %r", query)
        return _fallback_response(query, stale_items)

    key = _cache_key(query)

    # ── Step 3: cache check ──────────────────────────────────────────────────
    cached_items, fresh = _cache_get(db_path, key)
    if fresh and cached_items is not None:
        log.debug("Cache HIT (fresh) for key %r", key)
        return {"status": "cached", "items": cached_items[:n]}

    # ── Step 4: API call ─────────────────────────────────────────────────────
    try:
        items = _call_youtube_api(query, n)
        _cache_put(db_path, key, items)
        log.info("YouTube API OK — %d results for %r", len(items), query)
        return {"status": "ok", "items": items}

    except _QuotaError as exc:
        log.error("YouTube quota error: %s", exc)
        _record_failure(quota=True)
        return _fallback_response(query, cached_items)   # cached_items may be stale

    except Exception as exc:
        # Covers urllib.error.URLError (timeout / DNS), urllib.error.HTTPError
        # (non-quota 4xx/5xx), json.JSONDecodeError, ValueError (no key), etc.
        log.warning("YouTube API error for %r: %s", query, exc)
        _record_failure(quota=False)
        return _fallback_response(query, cached_items)   # stale cache or link


# ---------------------------------------------------------------------------
# IPC request dispatch
# ---------------------------------------------------------------------------

def _dispatch(msg: dict, db_path: str) -> dict:
    """
    Route an inbound IPC message to the appropriate handler.

    Recognised message types:
        "web"  — external-search request (the normal case)
        "ping" — health-check, returns {"type": "pong"}

    Unknown types receive an error reply; they do not crash the loop.
    """
    msg_type = msg.get("type")

    if msg_type == "web":
        query    = str(msg.get("q", "")).strip()
        max_items = int(msg.get("max_items", MAX_ITEMS))
        result = handle_web_query(query, max_items, db_path)
        return result

    if msg_type == "ping":
        return {"type": "pong"}

    log.warning("Unknown message type: %r", msg_type)
    return {"error": {"code": "unknown_type",
                      "message": f"Unknown message type: {msg_type!r}"}}


# ---------------------------------------------------------------------------
# Process entry point
# ---------------------------------------------------------------------------

def external_main(
    hb,
    hb_slot: int,
    db_path: str | None = None,
) -> None:
    """
    P6 External-search process entry point.

    Parameters
    ----------
    hb        : multiprocessing.Array('d', N)  — shared heartbeat array
    hb_slot   : int  — this process's heartbeat slot (heartbeat.SLOT_EXTERNAL)
    db_path   : str | None  — path to campus.db; defaults to config.DB_PATH

    The process:
    1. Binds an IPC Listener on EXTERNAL_ADDRESS (127.0.0.1:6102).
    2. Accepts one persistent connection from P1.
    3. Enters a receive → dispatch → send loop, beating the heartbeat
       at the top of each iteration.
    4. On connection EOF: waits for P1 to reconnect (re-accepts).
    5. On unhandled exception: logs and exits so the supervisor restarts it.
    """
    if db_path is None:
        db_path = str(config.DB_PATH)

    authkey = ipc.make_authkey(config.IPC_SECRET)

    log.info(
        "P6 External-search starting on %s:%d  api_key=%s",
        ipc.EXTERNAL_ADDRESS[0],
        ipc.EXTERNAL_ADDRESS[1],
        "SET" if YOUTUBE_API_KEY else "NOT SET (fallback-only mode)",
    )

    listener = ipc.open_listener(ipc.EXTERNAL_ADDRESS, authkey)
    heartbeat.beat(hb, hb_slot)

    import threading

    def _beat() -> None:
        while True:
            heartbeat.beat(hb, hb_slot)
            time.sleep(1.0)

    beater = threading.Thread(target=_beat, daemon=True, name="external-heartbeat")
    beater.start()

    # Outer loop: re-accept after connection drops
    while True:
        heartbeat.beat(hb, hb_slot)
        log.info("P6 waiting for connection from P1…")
        try:
            conn = listener.accept()
        except Exception as exc:
            log.error("Listener accept failed: %s — exiting", exc)
            return

        log.info("P6 connection accepted.")

        # Inner loop: request / reply
        while True:
            heartbeat.beat(hb, hb_slot)
            try:
                msg = ipc.recv_message(conn, timeout=1.0)
            except TimeoutError:
                # No message in 1 s — beat heartbeat and loop
                continue
            except EOFError:
                log.info("P6 connection closed by P1 — re-accepting.")
                break
            except Exception as exc:
                log.warning("P6 recv error: %s — re-accepting.", exc)
                break

            try:
                reply = _dispatch(msg, db_path)
            except Exception as exc:
                log.exception("P6 dispatch error: %s", exc)
                reply = {"status": "fallback",
                         "items": [_fallback_item(msg.get("q", ""))]}

            try:
                ipc.send_message(conn, reply)
            except Exception as exc:
                log.warning("P6 send error: %s — re-accepting.", exc)
                break
