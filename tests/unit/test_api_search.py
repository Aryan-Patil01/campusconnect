"""
tests/unit/test_api_search.py
------------------------------
TestClient tests for GET /api/search (§17.4a).

Strategy
--------
The real P4 Search service runs as a separate process and is not available
during unit tests.  We patch two things at the module boundary:

1. `webverse.routers.search._get_search_conn` — returns a fake Connection
   object whose `send_bytes`/`recv_bytes`/`poll` methods are controlled by
   the test.
2. `webverse.routers.search._invalidate_search_conn` — no-op so the module-
   level cache state doesn't bleed between tests.
3. `datavault.db.get_connection` — returns a context manager wrapping an
   in-memory SQLite DB pre-seeded with display rows.

This lets every test run without any real processes or on-disk files.
"""

import json
import sqlite3
import pathlib
from contextlib import contextmanager
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from webverse.app import app

SCHEMA_PATH = pathlib.Path(__file__).resolve().parents[2] / "datavault" / "schema.sql"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_db():
    """
    Build and return an in-memory SQLite DB with the full schema and a small
    set of display rows used by the enrichment step:
      - 1 college (id=1, SIT)
      - 1 resource  (id=12)
      - 1 listing   (id=7)
      - 1 team_post (id=14, with 1 role)
      - 1 event     (id=5)
    """
    db = sqlite3.connect(":memory:", check_same_thread=False)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    db.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))

    db.execute("INSERT INTO colleges (id, name, short_name) VALUES (1, 'SIT', 'SIT')")
    db.execute(
        "INSERT INTO users (id, name, email, password_hash, role, college_id) "
        "VALUES (1, 'Alice', 'a@sit.edu', 'h', 'student', 1)"
    )

    # Resource id=12
    db.execute(
        "INSERT INTO resources "
        "(id, title, description, resource_type, semester, college_id, "
        " uploader_id, file_path, original_name, size_bytes, sha256, is_hidden, download_count) "
        "VALUES (12, 'ESP32 Lab Manual', 'Getting started guide', "
        "'notes', 6, 1, 1, 'storage/r12.pdf', 'manual.pdf', 12345, "
        "'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa', 0, 42)"
    )

    # Listing id=7 — contact_method + contact_value are NOT NULL
    db.execute(
        "INSERT INTO listings "
        "(id, title, description, category, condition, listing_type, "
        " price_inr, status, college_id, seller_id, contact_method, contact_value) "
        "VALUES (7, 'ESP32 DevKit', 'New board', 'microcontroller', 'new', "
        "'sell', 450, 'active', 1, 1, 'email', 'seller@sit.edu')"
    )

    # Team post id=14 — owner_id (not author_id)
    db.execute(
        "INSERT INTO team_posts (id, title, description, post_type, "
        "status, team_size, college_id, owner_id) "
        "VALUES (14, 'Smart Attendance', 'Face recognition project', "
        "'project', 'open', 4, 1, 1)"
    )
    db.execute(
        "INSERT INTO team_roles (post_id, role_name, slots, filled) "
        "VALUES (14, 'dev', 4, 2)"
    )

    # Event id=5 — admin_id (not author_id); status must be 'published'
    db.execute(
        "INSERT INTO events (id, title, body, post_type, event_date, "
        "link, status, admin_id) "
        "VALUES (5, 'IoT Workshop', 'Hands-on ESP32 session', 'workshop', "
        "'2026-10-10', 'https://example.com', 'published', 1)"
    )

    db.commit()
    return db


def _fake_reply(terms=None, groups=None, status="ok", took_ms=31):
    """Build a mock P4 reply dict."""
    if terms is None:
        terms = ["esp32"]
    if groups is None:
        groups = {
            "R": {"total": 1, "items": [{"doc_id": "R-012", "score": 4.945}]},
            "M": {"total": 1, "items": [{"doc_id": "M-007", "score": 3.819}]},
            "P": {"total": 1, "items": [{"doc_id": "P-014", "score": 2.950}]},
            "E": {"total": 1, "items": [{"doc_id": "E-005", "score": 3.454}]},
        }
    return {
        "request_id": "abcd1234",
        "status":     status,
        "terms":      terms,
        "took_ms":    took_ms,
        "groups":     groups,
    }


def _make_fake_conn(reply_dict: dict):
    """
    Return a fake multiprocessing Connection that sends one reply.
    send_bytes → no-op (captured), poll → True, recv_bytes → JSON reply.
    """
    fake = MagicMock()
    fake.poll.return_value = True
    fake.recv_bytes.return_value = json.dumps(reply_dict).encode()
    return fake


@contextmanager
def _patch_search(reply_dict: dict, db=None):
    """
    Context manager that patches:
      - _get_search_conn  → fake connection returning reply_dict
      - _invalidate_search_conn → no-op
      - datavault.db.get_connection → in-memory DB
    """
    if db is None:
        db = _make_db()

    fake_conn = _make_fake_conn(reply_dict)

    @contextmanager
    def _fake_get_connection():
        yield db

    with patch("webverse.routers.search._get_search_conn", return_value=fake_conn), \
         patch("webverse.routers.search._invalidate_search_conn"), \
         patch("webverse.routers.search.get_connection", side_effect=_fake_get_connection):
        yield fake_conn


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def client():
    return TestClient(app, raise_server_exceptions=True)


@pytest.fixture
def db():
    return _make_db()


# ---------------------------------------------------------------------------
# Tests — empty / blank queries (no IPC)
# ---------------------------------------------------------------------------

class TestEmptyQuery:
    def test_blank_string(self, client):
        resp = client.get("/api/search?q=")
        assert resp.status_code == 200
        body = resp.json()
        assert body["normalized_terms"] == []
        for g in ("resources", "marketplace", "projects", "events"):
            assert body["groups"][g] == {"total": 0, "items": []}

    def test_whitespace_only(self, client):
        resp = client.get("/api/search?q=   ")
        assert resp.status_code == 200
        assert resp.json()["normalized_terms"] == []

    def test_missing_q(self, client):
        resp = client.get("/api/search")
        assert resp.status_code == 200
        assert resp.json()["groups"]["resources"]["total"] == 0


# ---------------------------------------------------------------------------
# Tests — successful full round-trip
# ---------------------------------------------------------------------------

class TestFullRoundTrip:
    def test_response_shape(self, client, db):
        with _patch_search(_fake_reply(), db):
            resp = client.get("/api/search?q=esp32")
        assert resp.status_code == 200
        body = resp.json()
        assert body["query"] == "esp32"
        assert body["normalized_terms"] == ["esp32"]
        assert body["took_ms"] == 31
        assert set(body["groups"].keys()) == {
            "resources", "marketplace", "projects", "events"
        }

    def test_resource_item_shape(self, client, db):
        with _patch_search(_fake_reply(), db):
            body = client.get("/api/search?q=esp32").json()
        items = body["groups"]["resources"]["items"]
        assert len(items) == 1
        item = items[0]
        assert item["doc_id"] == "R-012"
        assert item["title"] == "ESP32 Lab Manual"
        assert item["score"] == 4.945
        assert item["college"] == "SIT"
        assert item["semester"] == 6
        assert "snippet" in item

    def test_marketplace_item_shape(self, client, db):
        with _patch_search(_fake_reply(), db):
            body = client.get("/api/search?q=esp32").json()
        items = body["groups"]["marketplace"]["items"]
        assert len(items) == 1
        item = items[0]
        assert item["doc_id"] == "M-007"
        assert item["title"] == "ESP32 DevKit"
        assert item["price_inr"] == 450
        assert item["college"] == "SIT"

    def test_project_item_shape(self, client, db):
        with _patch_search(_fake_reply(), db):
            body = client.get("/api/search?q=esp32").json()
        items = body["groups"]["projects"]["items"]
        assert len(items) == 1
        item = items[0]
        assert item["doc_id"] == "P-014"
        assert item["status"] == "open"
        assert "2/4" in item["snippet"]

    def test_event_item_shape(self, client, db):
        with _patch_search(_fake_reply(), db):
            body = client.get("/api/search?q=esp32").json()
        items = body["groups"]["events"]["items"]
        assert len(items) == 1
        item = items[0]
        assert item["doc_id"] == "E-005"
        assert item["title"] == "IoT Workshop"
        assert item["event_date"] == "2026-10-10"
        assert item["post_type"] == "workshop"
        assert item["link"] == "https://example.com"
        assert "ESP32" in item["snippet"]

    def test_totals_match_items_length(self, client, db):
        with _patch_search(_fake_reply(), db):
            body = client.get("/api/search?q=esp32").json()
        for g in body["groups"].values():
            assert g["total"] == len(g["items"])

    def test_ipc_message_sent(self, client, db):
        """Verify send_bytes was called with a valid §17.4b message."""
        with _patch_search(_fake_reply(), db) as fake_conn:
            client.get("/api/search?q=esp32")
        fake_conn.send_bytes.assert_called_once()
        payload = json.loads(fake_conn.send_bytes.call_args[0][0].decode())
        assert payload["type"] == "search"
        assert payload["q"] == "esp32"
        assert "request_id" in payload
        assert payload["top_k"] == 5


# ---------------------------------------------------------------------------
# Tests — filters are forwarded in the IPC message
# ---------------------------------------------------------------------------

class TestFilters:
    def _get_ipc_payload(self, client, db, url):
        with _patch_search(_fake_reply(), db) as fake_conn:
            client.get(url)
        return json.loads(fake_conn.send_bytes.call_args[0][0].decode())

    def test_college_filter(self, client, db):
        payload = self._get_ipc_payload(
            client, db, "/api/search?q=esp32&college=SIT"
        )
        assert payload["filters"]["college"] == "SIT"

    def test_semester_filter(self, client, db):
        payload = self._get_ipc_payload(
            client, db, "/api/search?q=esp32&semester=6"
        )
        assert payload["filters"]["semester"] == 6

    def test_price_max_filter(self, client, db):
        payload = self._get_ipc_payload(
            client, db, "/api/search?q=esp32&price_max=500"
        )
        assert payload["filters"]["price_max"] == 500

    def test_no_filters_when_absent(self, client, db):
        payload = self._get_ipc_payload(client, db, "/api/search?q=esp32")
        assert payload["filters"] == {}


# ---------------------------------------------------------------------------
# Tests — missing DB rows are silently dropped
# ---------------------------------------------------------------------------

class TestMissingDbRows:
    def test_doc_id_not_in_db_is_dropped(self, client, db):
        """R-999 doesn't exist in DB — should be dropped from output."""
        reply = _fake_reply(
            groups={
                "R": {"total": 2, "items": [
                    {"doc_id": "R-012", "score": 4.9},
                    {"doc_id": "R-999", "score": 1.1},   # not in DB
                ]},
                "M": {"total": 0, "items": []},
                "P": {"total": 0, "items": []},
                "E": {"total": 0, "items": []},
            }
        )
        with _patch_search(reply, db):
            body = client.get("/api/search?q=esp32").json()
        items = body["groups"]["resources"]["items"]
        assert len(items) == 1
        assert items[0]["doc_id"] == "R-012"

    def test_malformed_doc_id_is_dropped(self, client, db):
        """doc_id without a dash or non-numeric suffix is silently skipped."""
        reply = _fake_reply(
            groups={
                "R": {"total": 1, "items": [{"doc_id": "BADID", "score": 1.0}]},
                "M": {"total": 0, "items": []},
                "P": {"total": 0, "items": []},
                "E": {"total": 0, "items": []},
            }
        )
        with _patch_search(reply, db):
            body = client.get("/api/search?q=esp32").json()
        assert body["groups"]["resources"]["items"] == []


# ---------------------------------------------------------------------------
# Tests — empty groups from P4
# ---------------------------------------------------------------------------

class TestEmptyGroups:
    def test_all_empty_groups(self, client, db):
        reply = _fake_reply(
            terms=["rare"],
            groups={
                "R": {"total": 0, "items": []},
                "M": {"total": 0, "items": []},
                "P": {"total": 0, "items": []},
                "E": {"total": 0, "items": []},
            },
        )
        with _patch_search(reply, db):
            body = client.get("/api/search?q=rare").json()
        assert body["normalized_terms"] == ["rare"]
        for g in body["groups"].values():
            assert g["total"] == 0
            assert g["items"] == []


# ---------------------------------------------------------------------------
# Tests — 503 on IPC failure
# ---------------------------------------------------------------------------

class TestIpcFailure:
    def test_connection_refused_returns_503(self, client):
        with patch(
            "webverse.routers.search._get_search_conn",
            side_effect=ConnectionRefusedError("no server"),
        ), patch("webverse.routers.search._invalidate_search_conn"):
            resp = client.get("/api/search?q=esp32")
        assert resp.status_code == 503
        body = resp.json()
        assert body["error"]["code"] == "search_unavailable"

    def test_timeout_returns_503(self, client):
        """poll() returns False → recv_message raises TimeoutError on 2nd attempt."""
        fake_conn = MagicMock()
        fake_conn.poll.return_value = False   # triggers TimeoutError in recv_message

        # First attempt: fake conn is returned but poll() → TimeoutError
        # Second attempt: _get_search_conn raises ConnectionRefusedError (no retry left)
        call_count = 0
        def _side_effect():
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                return fake_conn
            raise ConnectionRefusedError("still down")

        with patch("webverse.routers.search._get_search_conn", side_effect=_side_effect), \
             patch("webverse.routers.search._invalidate_search_conn"):
            resp = client.get("/api/search?q=esp32")
        assert resp.status_code == 503

    def test_eof_returns_503(self, client):
        fake_conn = MagicMock()
        fake_conn.poll.return_value = True
        fake_conn.recv_bytes.side_effect = EOFError("pipe closed")

        call_count = 0
        def _side_effect():
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                return fake_conn
            raise ConnectionRefusedError("still down")

        with patch("webverse.routers.search._get_search_conn", side_effect=_side_effect), \
             patch("webverse.routers.search._invalidate_search_conn"):
            resp = client.get("/api/search?q=esp32")
        assert resp.status_code == 503
        assert resp.json()["error"]["code"] == "search_unavailable"


# ---------------------------------------------------------------------------
# Tests — 503 on non-ok status from P4
# ---------------------------------------------------------------------------

class TestP4ErrorStatus:
    def test_error_status_returns_503(self, client, db):
        reply = {
            "request_id": "x",
            "status":     "error",
            "message":    "index corrupt",
            "terms":      [],
            "took_ms":    0,
            "groups":     {},
        }
        with _patch_search(reply, db):
            resp = client.get("/api/search?q=test")
        assert resp.status_code == 503
        assert resp.json()["error"]["code"] == "search_error"

    def test_partial_status_is_accepted(self, client, db):
        """'partial' is a valid status — enrichment should proceed."""
        reply = _fake_reply(status="partial")
        with _patch_search(reply, db):
            resp = client.get("/api/search?q=esp32")
        assert resp.status_code == 200


# ---------------------------------------------------------------------------
# Tests — page / category params are passed through (smoke)
# ---------------------------------------------------------------------------

class TestQueryPassthrough:
    def test_category_param(self, client, db):
        with _patch_search(_fake_reply(), db) as fake_conn:
            client.get("/api/search?q=esp32&category=R")
        payload = json.loads(fake_conn.send_bytes.call_args[0][0].decode())
        assert payload["filters"].get("category") == "R"


# ---------------------------------------------------------------------------
# Tests — search page HTML empty-state & 503 UI markers
# ---------------------------------------------------------------------------

class TestSearchPageHtml:
    def test_search_page_contains_empty_state_and_503_handling(self, client, db):
        @contextmanager
        def _fake_get_connection():
            yield db

        with patch("webverse.routers.search.get_connection", side_effect=_fake_get_connection):
            resp = client.get("/search")

        assert resp.status_code == 200
        html = resp.text
        assert 'id="empty-state"' in html
        assert 'id="error-banner"' in html
        assert 'id="suggest-box"' in html
        assert "/api/suggest" in html
        assert 'class="yt-attribution"' in html
        assert "Powered by" in html
        assert "YouTube" in html
        assert "No results found for" in html
        assert "Search service is starting up" in html
        assert "(groups[key].total || 0) > 0" in html

    def test_home_portal_and_stylesheet_serve_200(self, client, db):
        @contextmanager
        def _fake_get_connection():
            yield db

        with patch("webverse.routers.search.get_connection", side_effect=_fake_get_connection):
            home = client.get("/")
        assert home.status_code == 200
        assert "/static/css/campusconnect.css" in home.text
        assert 'id="hero-q"' in home.text

        css = client.get("/static/css/campusconnect.css")
        assert css.status_code == 200
        assert "--cc-primary" in css.text


class TestSearchSuggestEndpoint:
    def test_empty_query_returns_empty_suggestions(self, client):
        resp = client.get("/api/suggest?q=")
        assert resp.status_code == 200
        assert resp.json()["suggestions"] == []

    def test_suggest_matches_prefix_and_respects_visibility(self, client, db):
        # Add hidden resource, sold listing, and unpublished event that should NOT be suggested
        db.execute(
            "INSERT INTO resources "
            "(id, title, tags, resource_type, college_id, uploader_id, file_path, original_name, size_bytes, sha256, is_hidden) "
            "VALUES (99, 'ESP32 Hidden Secret', 'esp32', 'notes', 1, 1, 'storage/h.pdf', 'h.pdf', 100, "
            "'bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb', 1)"
        )
        db.execute(
            "INSERT INTO listings "
            "(id, title, tags, category, condition, listing_type, price_inr, status, college_id, seller_id, contact_method, contact_value) "
            "VALUES (99, 'ESP32 Sold Board', 'esp32', 'microcontroller', 'used', 'sell', 200, 'sold', 1, 1, 'email', 's@sit.edu')"
        )
        db.execute(
            "INSERT INTO events (id, title, body, post_type, status, admin_id) "
            "VALUES (99, 'ESP32 Draft Meetup', 'draft', 'workshop', 'draft', 1)"
        )
        db.commit()

        @contextmanager
        def _fake_get_connection():
            yield db

        with patch("webverse.routers.search.get_connection", side_effect=_fake_get_connection):
            resp = client.get("/api/suggest?q=es")

        assert resp.status_code == 200
        texts = [s["text"] for s in resp.json()["suggestions"]]
        assert "ESP32 Lab Manual" in texts
        assert "ESP32 DevKit" in texts
        assert "ESP32 Hidden Secret" not in texts
        assert "ESP32 Sold Board" not in texts
        assert "ESP32 Draft Meetup" not in texts

    def test_suggest_handles_hyphen_and_wildcards_safely(self, client, db):
        @contextmanager
        def _fake_get_connection():
            yield db

        with patch("webverse.routers.search.get_connection", side_effect=_fake_get_connection):
            r1 = client.get("/api/suggest?q=esp-32")
            r2 = client.get("/api/suggest?q=%_%';DROP TABLE resources;--")

        assert r1.status_code == 200
        assert any("esp32" in s["text"].lower() for s in r1.json()["suggestions"])
        assert r2.status_code == 200
        assert r2.json()["suggestions"] == []

    def test_503_message_is_user_friendly(self, client):
        with patch(
            "webverse.routers.search._get_search_conn",
            side_effect=ConnectionRefusedError("raw socket error"),
        ), patch("webverse.routers.search._invalidate_search_conn"):
            resp = client.get("/api/search?q=esp32")

        assert resp.status_code == 503
        body = resp.json()
        assert body["error"]["code"] == "search_unavailable"
        assert "starting up" in body["error"]["message"].lower()
