"""
tests/unit/test_external_process.py
-----------------------------------
Unit tests for webverse/external/external_process.py:
- Query skip rules (course codes, short tokens)
- Cache key generation
- Quota error detection & circuit breaker
- Local SQLite web_cache storage & retrieval
- Live and fallback web query handling
"""

import json
import sqlite3
import tempfile
import time
import urllib.error
from unittest.mock import MagicMock, patch

import pytest

from webverse.external import external_process as ext


@pytest.fixture
def tmp_db():
    """Create a temporary SQLite database with web_cache table."""
    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
        db_path = f.name
    conn = sqlite3.connect(db_path)
    conn.execute(
        """
        CREATE TABLE web_cache (
            cache_key TEXT PRIMARY KEY,
            payload TEXT NOT NULL,
            fetched_at TEXT NOT NULL DEFAULT (datetime('now'))
        )
        """
    )
    conn.commit()
    conn.close()
    return db_path


def test_should_skip_rules():
    # Empty / whitespace
    assert ext._should_skip("") is True
    assert ext._should_skip("   ") is True

    # Course codes
    assert ext._should_skip("CS301") is True
    assert ext._should_skip("EC4001") is True
    assert ext._should_skip("db501") is True

    # Too short (< 4 chars single token)
    assert ext._should_skip("c") is True
    assert ext._should_skip("py") is True

    # Valid queries (>= 4 chars single token or multi-token)
    assert ext._should_skip("esp32") is False
    assert ext._should_skip("digital signal processing") is False
    assert ext._should_skip("drone obstacle avoidance") is False


def test_cache_key_generation():
    k1 = ext._cache_key("ESP32")
    k2 = ext._cache_key("esp-32")
    k3 = ext._cache_key("ESP32 ")
    assert k1 == "esp32"
    assert k1 == k3


def test_is_quota_error():
    err_body = json.dumps({
        "error": {
            "code": 403,
            "errors": [{"reason": "quotaExceeded", "domain": "youtube.quota"}]
        }
    }).encode("utf-8")

    class MockHTTPError(urllib.error.HTTPError):
        def __init__(self, code, body):
            self.code = code
            self._body = body
        def read(self):
            return self._body

    quota_err = MockHTTPError(403, err_body)
    assert ext._is_quota_error(quota_err) is True

    perm_err_body = json.dumps({
        "error": {"code": 403, "errors": [{"reason": "forbidden"}]}
    }).encode("utf-8")
    assert ext._is_quota_error(MockHTTPError(403, perm_err_body)) is False
    assert ext._is_quota_error(MockHTTPError(500, b"Internal Error")) is False


def test_fallback_query_when_no_api_key(tmp_db):
    with patch.dict("os.environ", {"YOUTUBE_API_KEY": ""}):
        reply = ext.handle_web_query("esp32 robotics", max_items=3, db_path=tmp_db)
        assert reply["status"] == "fallback"
        assert len(reply["items"]) == 1
        assert "youtube_fallback" in reply["items"][0]["source"]
        assert "esp32" in reply["items"][0]["url"]


def test_live_query_with_mocked_api_and_caching(tmp_db):
    mock_response = {
        "items": [
            {
                "id": {"videoId": "dQw4w9WgXcQ"},
                "snippet": {
                    "title": "ESP32 Tutorial for Beginners",
                    "thumbnails": {"default": {"url": "https://i.ytimg.com/vi/dQw4w9WgXcQ/default.jpg"}}
                }
            }
        ]
    }

    mock_resp_obj = MagicMock()
    mock_resp_obj.read.return_value = json.dumps(mock_response).encode("utf-8")
    mock_resp_obj.__enter__.return_value = mock_resp_obj

    with patch.dict("os.environ", {"YOUTUBE_API_KEY": "AIzaSyFakeTestKey12345"}), \
         patch("urllib.request.urlopen", return_value=mock_resp_obj) as mock_urlopen:
        # First query: should call API and cache
        reply1 = ext.handle_web_query("esp32 tutorial", max_items=3, db_path=tmp_db)
        assert reply1["status"] == "ok"
        assert len(reply1["items"]) == 1
        assert reply1["items"][0]["title"] == "ESP32 Tutorial for Beginners"
        assert "dQw4w9WgXcQ" in reply1["items"][0]["url"]
        assert mock_urlopen.call_count == 1

        # Second query: should hit SQLite cache (0 API calls)
        reply2 = ext.handle_web_query("esp32 tutorial", max_items=3, db_path=tmp_db)
        assert reply2["status"] == "cached"
        assert reply2["items"][0]["title"] == "ESP32 Tutorial for Beginners"
        assert mock_urlopen.call_count == 1  # Unchanged!


def test_circuit_breaker_cooldown(tmp_db):
    ext._failures.clear()
    ext._circuit_open_until = 0.0
    ext._quota_exhausted = False

    # Simulate 3 failures
    ext._record_failure()
    ext._record_failure()
    ext._record_failure()

    assert ext._circuit_open() is True

    # When circuit is open, fallback is returned immediately without network call
    reply = ext.handle_web_query("esp32 tutorial", max_items=3, db_path=tmp_db)
    assert reply["status"] == "fallback"

    # Reset circuit
    ext._failures.clear()
    ext._circuit_open_until = 0.0
    ext._quota_exhausted = False
