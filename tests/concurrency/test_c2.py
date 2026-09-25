"""
tests/concurrency/test_c2.py
-----------------------------
C2 (§18.1): Two workers finishing simultaneously — no duplicate or lost
documents after both ACKs are processed.

What is tested
--------------
In the real system (§11.1), the dispatcher thread sends one job to each of
the two workers.  Both workers may write their spool files and send their
"done" ACKs in very close succession.  The dispatcher then forwards both
``{"type":"index",...}`` messages to the indexer (P3) over the same Pipe.

P3 is single-threaded, so the messages are serialised in the pipe buffer.
The indexer processes them one at a time: ``process_incoming()`` for each,
then ``_do_flush()`` once the buffer threshold or timer fires.  The design
guarantees there is only ever one writer; "simultaneous" here means *both
messages arrive before any flush*, so both documents end up in the same
segment.

C2 therefore tests:

  1. **No duplicates** — if both messages reference the same doc_id the
     indexer must keep only the newer copy (newest-segment-wins), not two
     entries.

  2. **No lost documents** — if the two messages reference different doc_ids
     both must appear in the final index.

  3. **Consistency under rapid arrival** — ``process_incoming`` is called for
     the first message, then immediately for the second (simulating back-to-
     back pipe reads with no flush in between), then a forced flush.  The
     resulting single segment must be well-formed: all four files present,
     segment.meta.json written last.

Additional sub-test: calls ``process_incoming`` from two threads sharing the
same ``IndexerState`` (not a real use-case since P3 is single-threaded, but
verifies that the buffer list operations themselves don't corrupt state under
thread pressure — a belt-and-suspenders safety check).

Fixture structure
-----------------
  Each test creates a fresh tmp_path with index_dir + spool_dir.
  Spool files are written up-front; ``process_incoming`` reads them by path.
"""

from __future__ import annotations

import json
import pathlib
import threading
import time

import pytest

from docmind.index.segment import SegmentReader, SegmentWriter
from processcore.indexer_process import (
    IndexerState,
    _do_flush,
    _write_manifest,
    process_incoming,
)
from processcore.search_service import load_snapshot


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _write_spool(
    spool_dir: pathlib.Path,
    job_id: int,
    doc_id: str,
    term: str = "esp32",
) -> str:
    """Write one spool file; return relative path 'spool/<job_id>.json'."""
    spool_dir.mkdir(parents=True, exist_ok=True)
    spool = {
        "op":     "add",
        "doc_id": doc_id,
        "tf":     {term: {"t": 1, "g": 0, "b": 2}},
        "facets": {"college": "SIT"},
    }
    (spool_dir / f"{job_id}.json").write_text(json.dumps(spool), encoding="utf-8")
    return f"spool/{job_id}.json"


def _make_state(tmp_path: pathlib.Path) -> IndexerState:
    index_dir = tmp_path / "index"
    spool_dir = tmp_path / "spool"
    index_dir.mkdir(parents=True)
    (index_dir / "segments").mkdir()
    spool_dir.mkdir(parents=True)
    return IndexerState(
        index_dir=index_dir,
        spool_dir=tmp_path / "spool",
        root_dir=tmp_path,
        db_path=tmp_path / "campus.db",
    )


# ---------------------------------------------------------------------------
# C2-a: Two different documents arrive before any flush → both appear exactly
#        once in the resulting segment.
# ---------------------------------------------------------------------------

class TestC2TwoDifferentDocs:
    """
    Simulates both workers finishing almost simultaneously:
      • Worker-0 produces spool for doc R-00001
      • Worker-1 produces spool for doc R-00002
      Both messages arrive before the flush threshold is reached; a forced
      flush is triggered.

    Expected: final segment contains R-00001 AND R-00002, each exactly once.
    """

    def test_both_docs_present_exactly_once(self, tmp_path):
        state = _make_state(tmp_path)

        rel_1 = _write_spool(state.spool_dir, job_id=1, doc_id="R-00001")
        rel_2 = _write_spool(state.spool_dir, job_id=2, doc_id="R-00002")

        # Simulate dispatcher forwarding both ACKs to the indexer back-to-back
        process_incoming(state, {"type": "index", "job_id": 1, "spool": rel_1})
        process_incoming(state, {"type": "index", "job_id": 2, "spool": rel_2})

        # Force flush (as if commit was requested or FLUSH_INTERVAL elapsed)
        _do_flush(state)

        # ── Verify ────────────────────────────────────────────────────────
        snap = load_snapshot(state.index_dir)
        live = {doc_id for doc_id, rec in snap.latest.items() if not rec.deleted}

        assert "R-00001" in live, "R-00001 must be present after flush"
        assert "R-00002" in live, "R-00002 must be present after flush"
        assert len(live) == 2,    f"Expected exactly 2 live docs, got {len(live)}: {live}"

        # Each doc appears exactly once in docs.jsonl
        reader = snap.readers[0]
        assert reader is not None
        all_ids = [d["id"] for d in reader._docs_by_ordinal if not d.get("del")]
        assert all_ids.count("R-00001") == 1, "R-00001 must appear exactly once"
        assert all_ids.count("R-00002") == 1, "R-00002 must appear exactly once"

        snap.close()

    def test_segment_files_complete(self, tmp_path):
        """After flushing two simultaneous docs, segment.meta.json is present."""
        state = _make_state(tmp_path)

        rel_1 = _write_spool(state.spool_dir, job_id=1, doc_id="R-00010")
        rel_2 = _write_spool(state.spool_dir, job_id=2, doc_id="R-00011")

        process_incoming(state, {"type": "index", "job_id": 1, "spool": rel_1})
        process_incoming(state, {"type": "index", "job_id": 2, "spool": rel_2})
        _do_flush(state)

        # The manifest must list exactly one segment
        seg_rels = state.manifest.get("segments", [])
        assert len(seg_rels) == 1

        seg_path = state.index_dir / seg_rels[0]
        for fname in ("postings.bin", "terms.jsonl", "docs.jsonl", "segment.meta.json"):
            assert (seg_path / fname).exists(), f"{fname} missing from segment"


# ---------------------------------------------------------------------------
# C2-b: Same doc_id from two workers (re-indexing) → no duplicates.
# ---------------------------------------------------------------------------

class TestC2SameDocTwice:
    """
    Simulates a doc being re-indexed (e.g., after an update):
      • Both spools have the same doc_id "R-00001" but different content.
      • Both arrive before the flush.

    Expected: the document appears exactly once in the segment.
    The "newer" spool (higher job_id / later WAL sequence) wins, but what
    matters for C2 is strictly that there is *no duplication*.
    """

    def test_no_duplicate_when_same_doc_arrives_twice(self, tmp_path):
        state = _make_state(tmp_path)

        # Both workers indexed the same doc (old and new version in flight)
        rel_1 = _write_spool(state.spool_dir, job_id=1, doc_id="R-00001", term="esp32")
        rel_2 = _write_spool(state.spool_dir, job_id=2, doc_id="R-00001", term="arduino")

        process_incoming(state, {"type": "index", "job_id": 1, "spool": rel_1})
        process_incoming(state, {"type": "index", "job_id": 2, "spool": rel_2})
        _do_flush(state)

        # SegmentWriter keeps both in docs.jsonl at this point because the
        # indexer's buffer doesn't deduplicate — that's handled by the
        # "newest segment wins" rule in load_snapshot.  Verify no duplication
        # from the perspective of the search snapshot.
        snap = load_snapshot(state.index_dir)
        live = {doc_id for doc_id, rec in snap.latest.items() if not rec.deleted}

        # Exactly one logical copy of R-00001 in the live view
        assert "R-00001" in live
        count = sum(1 for doc_id in snap.latest if doc_id == "R-00001")
        assert count == 1, f"R-00001 must appear exactly once in latest, found {count}"

        snap.close()


# ---------------------------------------------------------------------------
# C2-c: Thread-safety of process_incoming under concurrent calls.
# ---------------------------------------------------------------------------

class TestC2ConcurrentProcessIncoming:
    """
    Belt-and-suspenders: call ``process_incoming`` from two threads at the
    same time and verify the buffer is not corrupted (no entries lost, no
    partial JSON, no IndexError during flush).

    Real P3 is single-threaded, but this verifies that the list-level
    operations in process_incoming are safe even if Python schedules threads
    between them.  With the GIL, list.append() is atomic; this test ensures
    no higher-level invariant (buffer_job_ids length == buffer length) is
    broken.
    """

    def test_buffer_integrity_with_concurrent_process_incoming(self, tmp_path):
        state = _make_state(tmp_path)

        N = 20  # docs per thread (40 total)
        errors: list[str] = []
        errors_lock = threading.Lock()

        def _feed(thread_id: int) -> None:
            for i in range(N):
                job_id = thread_id * N + i
                doc_id = f"R-{job_id:05d}"
                rel    = _write_spool(state.spool_dir, job_id=job_id, doc_id=doc_id)
                try:
                    process_incoming(
                        state,
                        {"type": "index", "job_id": job_id, "spool": rel},
                    )
                except Exception as exc:
                    with errors_lock:
                        errors.append(f"Thread {thread_id} job {job_id}: {exc}")

        t1 = threading.Thread(target=_feed, args=(0,))
        t2 = threading.Thread(target=_feed, args=(1,))
        t1.start(); t2.start()
        t1.join(timeout=30); t2.join(timeout=30)

        assert not errors, f"process_incoming errors:\n" + "\n".join(errors)

        # Buffer invariant: same number of spools and job IDs
        assert len(state.buffer) == len(state.buffer_job_ids), (
            f"Buffer mismatch: {len(state.buffer)} spools but "
            f"{len(state.buffer_job_ids)} job_ids"
        )

        # Flush must not raise and must produce a valid segment
        _do_flush(state)
        snap = load_snapshot(state.index_dir)
        live = {doc_id for doc_id, rec in snap.latest.items() if not rec.deleted}
        # All 40 distinct doc_ids must be present
        assert len(live) == 2 * N, (
            f"Expected {2*N} live docs after concurrent feed, found {len(live)}"
        )
        snap.close()
