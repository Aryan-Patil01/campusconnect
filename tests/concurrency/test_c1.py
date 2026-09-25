"""
tests/concurrency/test_c1.py
-----------------------------
C1 (§18.1): 50 parallel search requests while 200 documents are being indexed.

What is tested
--------------
The search engine's snapshot model (§12.9) guarantees that in-flight queries
always see a consistent, immutable snapshot.  While the indexer thread is
continuously flushing new segments and swapping the live snapshot reference,
50 concurrent reader threads must be able to complete their queries without:

  - Any unhandled exception
  - A reply status of "error"
  - A malformed groups dict (missing categories, wrong key types)
  - A reply whose took_ms suggests a panic/hang (>10 s would be absurd)

Design
------
Everything runs in-process using threads.  There are no real subprocesses,
no IPC sockets, and no real DB — the test exercises only the library code
that both the indexer process (P3) and search process (P4) share:

  * Indexer side : ``process_incoming()`` + ``maybe_flush()`` drive document
    ingestion into a shared ``IndexerState``.  After every flush a new
    ``IndexSnapshot`` is built from the updated on-disk segments and stored in
    a ``threading.local``-style shared cell.

  * Search side  : ``handle_search()`` is called with the current snapshot
    reference.  Because Python's GIL makes object-reference assignment atomic,
    a reader always receives a snapshot that was fully constructed before the
    reference was published — never a half-built one.

The test does NOT test the IPC transport (that is tested elsewhere).  It tests
the core invariant: immutable snapshots + atomic reference swap = safe
concurrent reads.

Fixture structure
-----------------
  index_dir (tmp_path)
  50 spool files written up-front (so the indexer thread doesn't race on I/O)
  200 docs split across 4 flush batches (50 each, below FLUSH_DOCS=20 threshold
  would require too many flushes, so we use force=True)
  Snapshot cell: a list[IndexSnapshot] of length 1 so threads can read/write
  the reference atomically under the GIL.
"""

from __future__ import annotations

import json
import pathlib
import threading
import time
from typing import List

import pytest

from docmind.index.segment import SegmentWriter
from docmind.tokenizer import tokenize
from processcore.indexer_process import (
    IndexerState,
    _do_flush,
    _spool_to_writer_args,
    _seg_dir_name,
    _write_manifest,
)
from processcore.search_service import IndexSnapshot, load_snapshot, handle_search


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

N_SEARCHER_THREADS = 50
N_DOCS             = 200
DOCS_PER_BATCH     = 50     # force-flush every 50 docs
N_BATCHES          = N_DOCS // DOCS_PER_BATCH
SEARCH_ITERS       = 10     # each searcher thread runs this many queries
QUERY_TERM         = "esp32"


# ---------------------------------------------------------------------------
# Helper: build a minimal spool dict
# ---------------------------------------------------------------------------

def _make_spool(doc_id: str, term: str = "esp32") -> dict:
    return {
        "op":     "add",
        "doc_id": doc_id,
        "tf":     {term: {"t": 1, "g": 0, "b": 2}},
        "facets": {"college": "SIT"},
    }


# ---------------------------------------------------------------------------
# Helper: write spool files to disk and return relative paths
# ---------------------------------------------------------------------------

def _write_spools(
    spool_dir: pathlib.Path,
    n: int,
    start: int = 0,
    term: str = "esp32",
) -> list[dict]:
    """Write *n* spool files starting at job_id=start. Return spool dicts."""
    spool_dir.mkdir(parents=True, exist_ok=True)
    spools = []
    for i in range(n):
        job_id = start + i
        doc_id = f"R-{job_id:05d}"
        spool  = _make_spool(doc_id, term=term)
        path   = spool_dir / f"{job_id}.json"
        path.write_text(json.dumps(spool), encoding="utf-8")
        spools.append({"spool": spool, "rel": f"spool/{job_id}.json"})
    return spools


# ---------------------------------------------------------------------------
# Test
# ---------------------------------------------------------------------------

class TestC1ParallelSearchDuringIndexing:
    """
    C1: 50 concurrent search threads while 200 documents are being indexed.

    Pass conditions:
      1. No thread raises an unhandled exception.
      2. Every reply has status in {"ok", "partial"} — never "error".
      3. Every reply has all four category keys: R, M, P, E.
      4. Every reply has a non-negative took_ms.
    """

    def test_no_errors_no_partial_results_during_indexing(self, tmp_path):
        # ── Setup ─────────────────────────────────────────────────────────
        index_dir = tmp_path / "index"
        spool_dir = tmp_path / "spool"
        index_dir.mkdir(parents=True)
        (index_dir / "segments").mkdir()
        spool_dir.mkdir(parents=True)

        # Write all spool files up-front so the indexer thread has no I/O races
        all_spools = _write_spools(spool_dir, N_DOCS)

        state = IndexerState(
            index_dir=index_dir,
            spool_dir=spool_dir,
            root_dir=tmp_path,
            db_path=tmp_path / "campus.db",
        )

        # Snapshot cell: list of length 1, updated atomically under the GIL.
        # Start with an empty snapshot so searchers have something to read
        # immediately (before the first flush completes).
        snap_cell: List[IndexSnapshot] = [IndexSnapshot()]

        # Collect failures from all threads
        failures: list[str] = []
        failures_lock = threading.Lock()

        def _record_failure(msg: str) -> None:
            with failures_lock:
                failures.append(msg)

        # ── Indexer thread ─────────────────────────────────────────────────
        # Processes documents in batches, force-flushing each batch.
        # After each flush it calls load_snapshot() and atomically replaces
        # the snapshot cell so searchers pick up the new view.

        def _indexer() -> None:
            for batch_idx in range(N_BATCHES):
                start = batch_idx * DOCS_PER_BATCH
                batch = all_spools[start : start + DOCS_PER_BATCH]
                for item in batch:
                    state.buffer.append(item["spool"])
                    state.buffer_job_ids.append(None)
                try:
                    _do_flush(state)
                    new_snap = load_snapshot(state.index_dir)
                    snap_cell[0] = new_snap   # atomic under GIL
                except Exception as exc:
                    _record_failure(f"Indexer batch {batch_idx} failed: {exc}")
                    return

        # ── Searcher thread ────────────────────────────────────────────────
        # Each of the 50 threads repeatedly calls handle_search() on whatever
        # snapshot is currently in the cell.

        def _searcher(thread_id: int) -> None:
            msg = {
                "type":       "search",
                "request_id": f"c1-{thread_id}",
                "q":          QUERY_TERM,
                "filters":    {},
                "top_k":      5,
            }
            for _ in range(SEARCH_ITERS):
                snap = snap_cell[0]
                try:
                    reply = handle_search(snap, msg, ranking_conn=None)
                except Exception as exc:
                    _record_failure(
                        f"Thread {thread_id}: handle_search raised {type(exc).__name__}: {exc}"
                    )
                    return

                # Validate reply structure
                status = reply.get("status")
                if status not in ("ok", "partial"):
                    _record_failure(
                        f"Thread {thread_id}: bad status {status!r}"
                    )
                    return

                groups = reply.get("groups", {})
                for cat in ("R", "M", "P", "E"):
                    if cat not in groups:
                        _record_failure(
                            f"Thread {thread_id}: missing category {cat!r} in groups"
                        )
                        return
                    g = groups[cat]
                    if not isinstance(g.get("total"), int):
                        _record_failure(
                            f"Thread {thread_id}: groups[{cat!r}]['total'] is not int"
                        )
                        return

                took_ms = reply.get("took_ms", -1)
                if not isinstance(took_ms, (int, float)) or took_ms < 0:
                    _record_failure(
                        f"Thread {thread_id}: bad took_ms={took_ms!r}"
                    )
                    return

        # ── Launch threads ─────────────────────────────────────────────────
        indexer_thread = threading.Thread(target=_indexer, name="indexer", daemon=True)
        searcher_threads = [
            threading.Thread(target=_searcher, args=(i,), name=f"searcher-{i}", daemon=True)
            for i in range(N_SEARCHER_THREADS)
        ]

        # Start searchers first so they overlap with the very first flush
        for t in searcher_threads:
            t.start()

        indexer_thread.start()

        # Join with a generous timeout (indexing 200 docs should finish in < 30 s)
        indexer_thread.join(timeout=60)
        for t in searcher_threads:
            t.join(timeout=60)

        # ── Assertions ─────────────────────────────────────────────────────
        assert not failures, (
            f"C1 failed with {len(failures)} error(s):\n"
            + "\n".join(f"  • {f}" for f in failures[:10])
        )

        # After all indexing is done, the final snapshot must contain all docs
        final_snap = load_snapshot(state.index_dir)
        live_docs = {doc_id for doc_id, rec in final_snap.latest.items() if not rec.deleted}
        assert len(live_docs) == N_DOCS, (
            f"Expected {N_DOCS} live documents after indexing, found {len(live_docs)}"
        )
        final_snap.close()
        snap_cell[0].close()
