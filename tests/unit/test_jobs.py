"""
tests/unit/test_jobs.py
-----------------------
Unit tests for datavault/repos/jobs.py.
"""

from datavault.repos import jobs


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _seed_listing(conn):
    """Insert a minimal listing so foreign-key constraints on index_jobs pass."""
    cur = conn.execute(
        """
        INSERT INTO listings
            (seller_id, title, category, condition, listing_type,
             price_inr, college_id, contact_method, contact_value)
        VALUES (1, 'ESP32 DevKit', 'microcontroller', 'new', 'sell',
                450, 1, 'email', 'alice@sit.edu')
        """
    )
    conn.commit()
    return cur.lastrowid


# ---------------------------------------------------------------------------
# Tests: enqueue
# ---------------------------------------------------------------------------

def test_enqueue_returns_pending_job(conn):
    listing_id = _seed_listing(conn)
    job = jobs.enqueue(conn, "M", listing_id, "add")
    conn.commit()
    assert job["status"] == "pending"
    assert job["doc_type"] == "M"
    assert job["op"] == "add"
    assert job["attempts"] == 0


def test_enqueue_and_get_round_trip(conn):
    listing_id = _seed_listing(conn)
    job = jobs.enqueue(conn, "M", listing_id, "add")
    conn.commit()
    fetched = jobs.get(conn, job["id"])
    assert fetched["id"] == job["id"]
    assert fetched["source_id"] == listing_id


# ---------------------------------------------------------------------------
# Tests: claim
# ---------------------------------------------------------------------------

def test_claim_moves_job_to_processing(conn):
    listing_id = _seed_listing(conn)
    jobs.enqueue(conn, "M", listing_id, "add")
    conn.commit()
    claimed = jobs.claim(conn, worker_id="w1")
    assert len(claimed) == 1
    assert claimed[0]["status"] == "processing"
    assert claimed[0]["claimed_by"] == "w1"


def test_claim_returns_empty_when_no_pending(conn):
    result = jobs.claim(conn, worker_id="w1")
    assert result == []


def test_claim_does_not_double_claim(conn):
    listing_id = _seed_listing(conn)
    jobs.enqueue(conn, "M", listing_id, "add")
    conn.commit()
    jobs.claim(conn, worker_id="w1")
    # Second claim should find no pending jobs
    second = jobs.claim(conn, worker_id="w2")
    assert second == []


def test_claim_respects_limit(conn):
    conn.execute(
        "INSERT INTO listings (seller_id, title, category, condition, listing_type, "
        "price_inr, college_id, contact_method, contact_value) "
        "VALUES (1, 'Item2', 'sensor', 'used', 'sell', 100, 1, 'email', 'a@b.com')"
    )
    conn.commit()
    listing_id = _seed_listing(conn)
    jobs.enqueue(conn, "M", 1, "add")
    jobs.enqueue(conn, "M", listing_id, "add")
    conn.commit()
    claimed = jobs.claim(conn, worker_id="w1", limit=1)
    assert len(claimed) == 1


# ---------------------------------------------------------------------------
# Tests: mark_extracted / mark_indexed
# ---------------------------------------------------------------------------

def test_mark_extracted(conn):
    listing_id = _seed_listing(conn)
    job = jobs.enqueue(conn, "M", listing_id, "add")
    conn.commit()
    jobs.claim(conn, worker_id="w1")
    jobs.mark_extracted(conn, job["id"], "spool/1.json")
    conn.commit()
    fetched = jobs.get(conn, job["id"])
    assert fetched["status"] == "extracted"
    assert fetched["spool_path"] == "spool/1.json"


def test_mark_indexed(conn):
    listing_id = _seed_listing(conn)
    job = jobs.enqueue(conn, "M", listing_id, "add")
    conn.commit()
    jobs.mark_indexed(conn, [job["id"]])
    conn.commit()
    assert jobs.get(conn, job["id"])["status"] == "indexed"


def test_mark_indexed_empty_list_is_noop(conn):
    jobs.mark_indexed(conn, [])  # must not raise


# ---------------------------------------------------------------------------
# Tests: mark_failed and retry logic
# ---------------------------------------------------------------------------

def test_mark_failed_resets_to_pending_below_max(conn):
    listing_id = _seed_listing(conn)
    job = jobs.enqueue(conn, "M", listing_id, "add")
    conn.commit()
    jobs.mark_failed(conn, job["id"], "extraction error")
    conn.commit()
    fetched = jobs.get(conn, job["id"])
    # attempts=1, below MAX_ATTEMPTS=3 → reset to pending
    assert fetched["status"] == "pending"
    assert fetched["attempts"] == 1


def test_mark_failed_sets_failed_after_max_attempts(conn):
    listing_id = _seed_listing(conn)
    job = jobs.enqueue(conn, "M", listing_id, "add")
    conn.commit()
    for i in range(3):
        jobs.mark_failed(conn, job["id"], f"error {i}")
        conn.commit()
    fetched = jobs.get(conn, job["id"])
    assert fetched["status"] == "failed"
    assert fetched["attempts"] == 3


# ---------------------------------------------------------------------------
# Tests: list_pending
# ---------------------------------------------------------------------------

def test_list_pending_fifo_order(conn):
    listing_id = _seed_listing(conn)
    j1 = jobs.enqueue(conn, "M", listing_id, "add")
    j2 = jobs.enqueue(conn, "M", listing_id, "delete")
    conn.commit()
    pending = jobs.list_pending(conn)
    assert [j["id"] for j in pending] == [j1["id"], j2["id"]]


# ---------------------------------------------------------------------------
# Tests: requeue_lost
# ---------------------------------------------------------------------------

def test_requeue_lost_resets_processing_jobs_for_worker(conn):
    listing_id = _seed_listing(conn)
    jobs.enqueue(conn, "M", listing_id, "add")
    conn.commit()
    jobs.claim(conn, worker_id="w_dead")
    conn.commit()
    count = jobs.requeue_lost(conn, "w_dead")
    conn.commit()
    assert count == 1
    pending = jobs.list_pending(conn)
    assert len(pending) == 1
    assert pending[0]["claimed_by"] is None


def test_requeue_lost_does_not_affect_other_workers(conn):
    listing_id = _seed_listing(conn)
    jobs.enqueue(conn, "M", listing_id, "add")
    conn.commit()
    jobs.claim(conn, worker_id="w_alive")
    conn.commit()
    count = jobs.requeue_lost(conn, "w_dead")
    conn.commit()
    assert count == 0
    # w_alive's job still processing
    assert jobs.list_pending(conn) == []
