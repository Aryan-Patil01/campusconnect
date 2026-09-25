"""
tests/unit/test_events.py
-------------------------
Unit tests for datavault/repos/events.py.
"""

import pytest

from datavault.repos import events


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_event(conn, **overrides):
    defaults = dict(
        admin_id=2,
        post_type="workshop",
        title="IoT & ESP32 Hands-on Workshop",
        body="Two-day workshop covering ESP32 basics.",
        event_date="2026-10-10",
        link="https://sit.edu/events/esp32-workshop",
        tags="esp32, iot, workshop",
    )
    defaults.update(overrides)
    return events.create(conn, **defaults)


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

def test_create_returns_dict_with_id(conn):
    ev = _make_event(conn)
    assert ev["id"] is not None
    assert ev["title"] == "IoT & ESP32 Hands-on Workshop"


def test_create_status_is_draft(conn):
    ev = _make_event(conn)
    assert ev["status"] == "draft"


def test_create_does_not_enqueue_job(conn):
    ev = _make_event(conn)
    job = conn.execute(
        "SELECT * FROM index_jobs WHERE doc_type='E' AND source_id=?",
        (ev["id"],),
    ).fetchone()
    # drafts are not indexed
    assert job is None


def test_get_round_trip(conn):
    ev = _make_event(conn)
    fetched = events.get(conn, ev["id"])
    assert fetched["id"] == ev["id"]
    assert fetched["post_type"] == "workshop"


def test_get_returns_none_for_missing(conn):
    assert events.get(conn, 9999) is None


def test_publish_sets_status_and_enqueues_add_job(conn):
    ev = _make_event(conn)
    conn.commit()
    published = events.publish(conn, ev["id"])
    assert published["status"] == "published"
    assert published["published_at"] is not None
    job = conn.execute(
        "SELECT * FROM index_jobs WHERE doc_type='E' AND source_id=? AND op='add'",
        (ev["id"],),
    ).fetchone()
    assert job is not None


def test_unpublish_sets_status_and_enqueues_delete_job(conn):
    ev = _make_event(conn)
    conn.commit()
    events.publish(conn, ev["id"])
    events.unpublish(conn, ev["id"])
    unpublished = events.get(conn, ev["id"])
    assert unpublished["status"] == "unpublished"
    job = conn.execute(
        "SELECT * FROM index_jobs WHERE doc_type='E' AND source_id=? AND op='delete'",
        (ev["id"],),
    ).fetchone()
    assert job is not None


def test_list_published_only_shows_published(conn):
    ev1 = _make_event(conn)
    conn.commit()
    ev2 = _make_event(conn, title="SmartCampus IoT Hackathon 2026",
                      post_type="hackathon")
    conn.commit()
    events.publish(conn, ev1["id"])
    # ev2 stays as draft
    results = events.list_published(conn)
    assert len(results) == 1
    assert results[0]["id"] == ev1["id"]


def test_update_draft_changes_fields(conn):
    ev = _make_event(conn)
    conn.commit()
    updated = events.update_draft(conn, ev["id"], title="Updated Workshop Title")
    conn.commit()
    assert updated["title"] == "Updated Workshop Title"


def test_update_draft_rejects_bad_field(conn):
    ev = _make_event(conn)
    conn.commit()
    with pytest.raises(ValueError, match="Non-updatable"):
        events.update_draft(conn, ev["id"], status="published")


def test_update_draft_rejects_published_event(conn):
    ev = _make_event(conn)
    conn.commit()
    events.publish(conn, ev["id"])
    with pytest.raises(ValueError, match="Unpublish"):
        events.update_draft(conn, ev["id"], title="Should not work")


def test_publish_is_idempotent_for_published_at(conn):
    """Re-publishing should not overwrite the original published_at."""
    ev = _make_event(conn)
    conn.commit()
    first = events.publish(conn, ev["id"])
    second = events.publish(conn, ev["id"])
    assert first["published_at"] == second["published_at"]
