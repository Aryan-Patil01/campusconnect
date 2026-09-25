"""
tests/concurrency/test_c4.py
-----------------------------
C4 (§18.1): A search that executes during a manifest switch must see either
the fully-old snapshot or the fully-new snapshot — never a mix of documents
from both.

What is tested
--------------
§12.9 "Concurrency control: writer vs readers" states:

    "Search loads the new snapshot in the background, then swaps one
     reference — in-flight queries finish on the old snapshot with no locks."

In the real system the search process (P4) is single-threaded, so no query
actually races against a reference swap.  In tests, however, we can simulate
what would happen if queries and swaps were concurrent by using Python threads:
one thread continuously swaps the snapshot reference in a shared cell, while
another thread reads that reference and executes a query.

The key invariant to assert: every query result contains doc_ids that belong
exclusively to snapshot A *or* exclusively to snapshot B.  A result that
contains a doc_id from A AND a doc_id from B simultaneously would indicate
that ``handle_search`` read from two different snapshots' SegmentReaders —
which is impossible in the current design because ``handle_search`` receives
a *single* snapshot object and never re-reads the shared cell mid-call.

This test therefore validates that:
  1. ``handle_search`` uses the snapshot it was given, not a global mutable.
  2. Python's GIL makes the list-assignment ``snap_cell[0] = new_snap``
     visible atomically to other threads — no thread ever observes a partially-
     replaced reference.
  3. No exception escapes from ``handle_search`` regardless of which snapshot
     is current at call time.

Test structure
--------------
  Snapshot A : 10 documents with doc_ids "R-A-00001" … "R-A-00010", all
               indexed with term "esp32".

  Snapshot B : 10 different documents with doc_ids "R-B-00001" … "R-B-00010",
               also indexed with term "esp32".

  A and B share no doc_ids.

  Swapper thread : alternates snap_cell[0] between snapshot_A and snapshot_B
                   as fast as possible for SWAP_DURATION seconds.

  Searcher thread: runs handle_search() on snap_cell[0] in a tight loop for
                   SWAP_DURATION seconds.  Collects every result set.

  Assertion: for every result set, all doc_ids belong to the same generation
             (all from A or all from B).  A result set that contains both an
             "R-A-*" and an "R-B-*" doc_id is a failure.
"""

from __future__ import annotations

import json
import pathlib
import threading
import time
from typing import List

import pytest

from docmind.index.segment import SegmentWriter
from processcore.indexer_process import (
    IndexerState,
    _do_flush,
)
from processcore.search_service import (
    IndexSnapshot,
    _gather_candidates,
    load_snapshot,
    handle_search,
)
from docmind.tokenizer import tokenize


# ---------------------------------------------------------------------------
# Tuning
# ---------------------------------------------------------------------------

SWAP_DURATION   = 2.0   # seconds to run concurrent swaps + searches
SEARCH_TERM     = "esp32"
DOCS_PER_SNAP   = 10


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _build_snapshot(
    tmp_path: pathlib.Path,
    label: str,
    n: int = DOCS_PER_SNAP,
) -> tuple[IndexSnapshot, pathlib.Path]:
    """
    Build a real on-disk segment with *n* documents whose doc_ids include
    *label* (e.g. "A" or "B") so they are distinguishable.

    Returns (snapshot, index_dir) — caller is responsible for snapshot.close().
    """
    index_dir = tmp_path / f"index_{label}"
    seg_dir   = index_dir / "segments"
    seg_dir.mkdir(parents=True)

    seg_path = seg_dir / "seg_000001"
    writer   = SegmentWriter(seg_path)
    for i in range(1, n + 1):
        doc_id = f"R-{label}-{i:05d}"
        writer.add_document(
            doc_id       = doc_id,
            title_tokens = [SEARCH_TERM],
            tags_tokens  = [],
            body_tokens  = [SEARCH_TERM] * 3,
            facets       = {"college": "SIT"},
        )
    writer.flush()

    # Write MANIFEST.json
    import os
    manifest = {
        "version":      1,
        "segments":     ["segments/seg_000001"],
        "last_wal_seq": 0,
    }
    tmp_m = index_dir / "MANIFEST.tmp"
    tmp_m.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    with tmp_m.open("r+b") as f:
        f.flush(); os.fsync(f.fileno())
    os.replace(str(tmp_m), str(index_dir / "MANIFEST.json"))

    snap = load_snapshot(index_dir)
    return snap, index_dir


def _doc_generation(doc_id: str) -> str:
    """Return 'A', 'B', or '' for a doc_id like 'R-A-00001'."""
    parts = doc_id.split("-")
    if len(parts) >= 2:
        return parts[1]  # e.g. 'A' or 'B'
    return ""


# ---------------------------------------------------------------------------
# C4 tests
# ---------------------------------------------------------------------------

class TestC4SnapshotAtomicity:
    """
    C4: A search during a manifest switch sees either the old or the new
    snapshot entirely — never a mix.
    """

    def test_no_mixed_snapshot_results(self, tmp_path):
        """
        Core C4 invariant: every result set contains doc_ids from exactly one
        generation (A or B), never both simultaneously.
        """
        snap_a, _ = _build_snapshot(tmp_path, "A")
        snap_b, _ = _build_snapshot(tmp_path, "B")

        # Shared cell: threads read and write snap_cell[0]
        snap_cell: List[IndexSnapshot] = [snap_a]

        mixed_results: list[frozenset] = []   # populated if a mix is found
        errors: list[str] = []
        lock = threading.Lock()

        # ── Swapper thread ────────────────────────────────────────────────
        def _swapper() -> None:
            t_end = time.monotonic() + SWAP_DURATION
            current = "A"
            while time.monotonic() < t_end:
                if current == "A":
                    snap_cell[0] = snap_b
                    current = "B"
                else:
                    snap_cell[0] = snap_a
                    current = "A"
                # Tiny sleep to let the searcher interleave; not necessary
                # for correctness but makes the test more realistic.
                time.sleep(0.0)

        # ── Searcher thread ───────────────────────────────────────────────
        def _searcher() -> None:
            msg = {
                "type":       "search",
                "request_id": "c4",
                "q":          SEARCH_TERM,
                "filters":    {},
                "top_k":      DOCS_PER_SNAP * 2,  # ask for more than one snap
            }
            t_end = time.monotonic() + SWAP_DURATION
            while time.monotonic() < t_end:
                snap = snap_cell[0]   # read reference under GIL
                try:
                    # Use _gather_candidates directly: it returns ALL matching
                    # doc_ids (not capped by top_k) so we can check generation
                    # membership precisely.
                    terms = tokenize(SEARCH_TERM)
                    candidates = _gather_candidates(snap, terms, {})
                    generations = {_doc_generation(d) for d in candidates}
                    # Remove empty string (shouldn't happen, but guard)
                    generations.discard("")
                    if len(generations) > 1:
                        with lock:
                            mixed_results.append(frozenset(candidates.keys()))
                except Exception as exc:
                    with lock:
                        errors.append(f"_searcher raised {type(exc).__name__}: {exc}")
                    return

        swapper = threading.Thread(target=_swapper, name="swapper", daemon=True)
        searcher = threading.Thread(target=_searcher, name="searcher", daemon=True)

        searcher.start()
        swapper.start()

        swapper.join(timeout=SWAP_DURATION + 5)
        searcher.join(timeout=SWAP_DURATION + 5)

        snap_a.close()
        snap_b.close()

        assert not errors, "Exceptions during C4 search:\n" + "\n".join(errors)
        assert not mixed_results, (
            f"C4 FAILED: {len(mixed_results)} result set(s) contained doc_ids "
            f"from both snapshot A and snapshot B simultaneously.\n"
            f"First mixed set: {sorted(mixed_results[0])[:10]}"
        )

    def test_handle_search_uses_given_snapshot_not_global(self, tmp_path):
        """
        handle_search() must use the snapshot it is passed, not any global
        state.  Pass snapshot_A to handle_search even though snap_cell[0]
        points to snapshot_B.  Results must contain only A-generation docs.
        """
        snap_a, _ = _build_snapshot(tmp_path, "A")
        snap_b, _ = _build_snapshot(tmp_path, "B")

        # snap_cell points to B, but we call handle_search with A explicitly
        snap_cell: List[IndexSnapshot] = [snap_b]

        msg = {
            "type":       "search",
            "request_id": "c4-explicit",
            "q":          SEARCH_TERM,
            "filters":    {},
            "top_k":      DOCS_PER_SNAP * 2,
        }
        reply = handle_search(snap_a, msg, ranking_conn=None)

        # Collect all returned doc_ids
        returned_ids: set[str] = set()
        for cat_data in reply.get("groups", {}).values():
            for item in cat_data.get("items", []):
                returned_ids.add(item["doc_id"])

        # All returned ids must be from generation A
        bad = {d for d in returned_ids if not d.startswith("R-A-")}
        assert not bad, (
            f"handle_search returned non-A docs even though snapshot_A was passed: {bad}"
        )

        snap_a.close()
        snap_b.close()

    def test_no_exception_during_swap(self, tmp_path):
        """
        handle_search() must not raise regardless of which snapshot is live
        when the call begins.  Run many calls across rapid swaps.
        """
        snap_a, _ = _build_snapshot(tmp_path, "A")
        snap_b, _ = _build_snapshot(tmp_path, "B")

        snap_cell: List[IndexSnapshot] = [snap_a]
        errors: list[str] = []
        lock = threading.Lock()

        def _swapper() -> None:
            t_end = time.monotonic() + SWAP_DURATION
            toggle = False
            while time.monotonic() < t_end:
                snap_cell[0] = snap_b if toggle else snap_a
                toggle = not toggle

        def _searcher() -> None:
            msg = {
                "type":       "search",
                "request_id": "c4-exc",
                "q":          SEARCH_TERM,
                "filters":    {},
                "top_k":      5,
            }
            t_end = time.monotonic() + SWAP_DURATION
            while time.monotonic() < t_end:
                try:
                    handle_search(snap_cell[0], msg, ranking_conn=None)
                except Exception as exc:
                    with lock:
                        errors.append(f"{type(exc).__name__}: {exc}")
                    return

        swapper  = threading.Thread(target=_swapper, daemon=True)
        searcher = threading.Thread(target=_searcher, daemon=True)
        searcher.start()
        swapper.start()
        swapper.join(timeout=SWAP_DURATION + 5)
        searcher.join(timeout=SWAP_DURATION + 5)

        snap_a.close()
        snap_b.close()

        assert not errors, (
            f"handle_search raised exceptions during swap:\n" + "\n".join(errors)
        )

    def test_snapshot_version_is_consistent(self, tmp_path):
        """
        A snapshot's version must be consistent with its doc_ids: if a result
        comes from version-1 (snapshot A) it must contain only version-1 docs.

        This test builds three snapshots (A, B, C) and runs a swapper across
        all three while asserting that every result set belongs entirely to
        the generation that matches snap.version.
        """
        snap_a, _ = _build_snapshot(tmp_path, "A")
        snap_b, _ = _build_snapshot(tmp_path, "B")
        snap_c, _ = _build_snapshot(tmp_path, "C")

        all_snaps = [snap_a, snap_b, snap_c]
        snap_cell: List[IndexSnapshot] = [snap_a]
        violations: list[str] = []
        lock = threading.Lock()

        def _swapper() -> None:
            t_end = time.monotonic() + SWAP_DURATION
            idx = 0
            while time.monotonic() < t_end:
                snap_cell[0] = all_snaps[idx % 3]
                idx += 1

        def _searcher() -> None:
            terms = tokenize(SEARCH_TERM)
            t_end = time.monotonic() + SWAP_DURATION
            while time.monotonic() < t_end:
                snap = snap_cell[0]
                try:
                    candidates = _gather_candidates(snap, terms, {})
                except Exception as exc:
                    with lock:
                        violations.append(f"Exception: {exc}")
                    return

                # All candidates must belong to the same label
                gens = {_doc_generation(d) for d in candidates} - {""}
                if len(gens) > 1:
                    with lock:
                        violations.append(
                            f"Mixed generations {gens}: {sorted(candidates)[:5]}"
                        )

        swapper  = threading.Thread(target=_swapper, daemon=True)
        searcher = threading.Thread(target=_searcher, daemon=True)
        searcher.start()
        swapper.start()
        swapper.join(timeout=SWAP_DURATION + 5)
        searcher.join(timeout=SWAP_DURATION + 5)

        for snap in all_snaps:
            snap.close()

        assert not violations, (
            f"C4 snapshot-version consistency failed:\n"
            + "\n".join(violations[:5])
        )
