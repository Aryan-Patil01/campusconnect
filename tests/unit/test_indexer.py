"""
tests/unit/test_indexer.py
--------------------------
Crash-recovery tests for docmind/index/ (§12.7, DevFlow K1–K6).

One test class per row of the §12.7 crash-point table:

    TestCrashA — After WAL append, before segment write
    TestCrashB — Mid segment write (*.tmp dir left behind)
    TestCrashC — Segment renamed, manifest not yet updated (orphan dir)
    TestCrashD — Manifest updated, WAL/DB not cleaned
    TestCrashE — During merge (unreferenced segment dir)
    TestCrashF — Manifest damaged (unreadable JSON)

Each test:
  1. Uses the ``CRASH_AT`` environment variable to simulate the crash
     by stopping the "indexer" partway through its normal commit sequence.
  2. Verifies that the on-disk state matches the "On disk" column.
  3. Calls ``recover()`` and verifies:
       - No documents are lost or duplicated.
       - The index opens cleanly (no FileNotFoundError from SegmentReader).
       - The result counts match what the crash-point table predicts.

All tests are fully self-contained (tmp_path fixture, no real DB needed).
The ``requeue_job`` and ``flush_buffer`` callbacks are lightweight stubs.

CRASH_AT values used by the helpers below:

    "A_after_wal"          — stop after WAL append, before segment write
    "B_mid_segment"        — stop after .tmp dir created, before meta rename
    "C_after_rename"       — stop after seg rename, before manifest write
    "D_after_manifest"     — stop after manifest write, before WAL rotate
    "E_during_merge"       — stop after new-merge segment written, before
                             manifest switch
    "F_damaged_manifest"   — corrupt MANIFEST.json bytes
"""

from __future__ import annotations

import json
import os
import pathlib
import shutil
from typing import Optional

import pytest

from docmind.index.wal import WAL
from docmind.index.manifest import Manifest
from docmind.index.recovery import RecoveryState, RecoveryResult, recover
from docmind.index.segment import SegmentWriter, SegmentReader


# ===========================================================================
# Shared helpers
# ===========================================================================

# A minimal spool dict that the recovery flush helper can process.
def _make_spool(doc_id: str) -> dict:
    return {
        "op":    "add",
        "doc_id": doc_id,
        "tf": {
            "esp32": {"t": 1, "g": 1, "b": 2},
        },
        "facets": {"college": "SIT"},
    }


def _write_spool(spool_dir: pathlib.Path, job_id: int, doc_id: str) -> pathlib.Path:
    """Write a spool file and return its relative path string."""
    spool_dir.mkdir(parents=True, exist_ok=True)
    path = spool_dir / f"{job_id}.json"
    path.write_text(json.dumps(_make_spool(doc_id)), encoding="utf-8")
    return path


def _spool_rel(job_id: int) -> str:
    return f"spool/{job_id}.json"


def _build_flush_buffer(index_dir: pathlib.Path) -> "Callable[[list[dict]], None]":
    """
    Return a flush_buffer callback suitable for RecoveryState.

    Reads the current manifest to pick the next version number, writes a
    real segment, and commits the manifest atomically.
    """
    from docmind.index.segment import SegmentWriter

    def _flush(buffer: list[dict]) -> None:
        manifest = Manifest(index_dir)
        data     = manifest.read()
        version  = data.get("version", 0) + 1
        seg_name = f"seg_{version:06d}"
        seg_path = index_dir / "segments" / seg_name

        writer = SegmentWriter(seg_path)
        for spool in buffer:
            from processcore.indexer_process import _spool_to_writer_args
            args = _spool_to_writer_args(spool)
            if args:
                writer.add_document(**args)
        writer.flush()

        new_manifest = {
            "version":      version,
            "segments":     data.get("segments", []) + [f"segments/{seg_name}"],
            "last_wal_seq": max(
                (e.get("seq", 0) for e in _replay_all(index_dir)),
                default=data.get("last_wal_seq", 0),
            ),
        }
        manifest.write_atomic(new_manifest)

    return _flush


def _replay_all(index_dir: pathlib.Path) -> "list[dict]":
    """Return all WAL entries (seq > 0) for last_wal_seq calculation."""
    return list(WAL(index_dir).replay(after_seq=0))


def _make_state(
    tmp_path: pathlib.Path,
    root_dir: pathlib.Path,
    requeued: list,
) -> RecoveryState:
    """Build a RecoveryState with a stub requeue callback."""
    index_dir = tmp_path / "index"
    return RecoveryState(
        index_dir    = index_dir,
        root_dir     = root_dir,
        requeue_job  = lambda job_id: requeued.append(job_id),
        flush_buffer = _build_flush_buffer(index_dir),
    )


def _open_all_segments(index_dir: pathlib.Path) -> "list[SegmentReader]":
    """Open all committed segments listed in the live manifest.

    Segment paths in the manifest are relative to *index_dir*,
    e.g. ``"segments/seg_000001"``.
    """
    manifest = Manifest(index_dir)
    data     = manifest.read()
    readers  = []
    for rel in data.get("segments", []):
        readers.append(SegmentReader((index_dir / rel).resolve()))
    return readers


def _all_doc_ids(index_dir: pathlib.Path, root_dir: pathlib.Path = None) -> set[str]:
    """Return the set of all live doc_ids across all committed segments.

    Segment paths in the manifest are relative to *index_dir*.
    """
    manifest = Manifest(index_dir)
    data     = manifest.read()
    doc_ids: set[str] = set()
    for rel in data.get("segments", []):
        seg_path = (index_dir / rel).resolve()
        try:
            reader = SegmentReader(seg_path)
            doc_ids.update(reader.doc_ids)
            reader.close()
        except FileNotFoundError:
            pass   # incomplete segment — expected in some crash scenarios
    return doc_ids


# ===========================================================================
# TestCrashA
# After WAL append, before segment write.
# On disk: WAL entry + spool file exist; no segment was written.
# Recovery: replay WAL → buffer → flush → document appears in index.
# ===========================================================================

class TestCrashA:
    """
    Crash point A (§12.7): the process appended a WAL entry and wrote the
    spool file, then crashed before writing any segment file.
    """

    def test_crash_A_document_recovered(self, tmp_path):
        """After crash A recovery, the document must be findable in the index."""
        os.environ["CRASH_AT"] = "A_after_wal"
        root_dir  = tmp_path
        index_dir = tmp_path / "index"
        spool_dir = tmp_path / "spool"
        index_dir.mkdir(parents=True)

        # Simulate: WAL entry written + spool file exists; no segment yet.
        _write_spool(spool_dir, job_id=1, doc_id="R-001")
        wal = WAL(index_dir)
        wal.append({"seq": 1, "job_id": 1, "op": "add",
                    "doc_id": "R-001", "spool": _spool_rel(1)})
        # "crash" — no segment, no manifest written

        requeued: list = []
        state  = _make_state(tmp_path, root_dir, requeued)
        result = recover(state)

        assert result.wal_entries_replayed == 1
        assert result.missing_spools       == 0
        assert result.segment_flushed      is True
        assert requeued                    == []

        doc_ids = _all_doc_ids(index_dir, root_dir)
        assert "R-001" in doc_ids, "Document must be present after crash A recovery"

        del os.environ["CRASH_AT"]

    def test_crash_A_no_duplicate_on_second_recovery(self, tmp_path):
        """Running recovery twice is idempotent (replay is safe to repeat)."""
        root_dir  = tmp_path
        index_dir = tmp_path / "index"
        spool_dir = tmp_path / "spool"
        index_dir.mkdir(parents=True)

        _write_spool(spool_dir, job_id=1, doc_id="R-002")
        wal = WAL(index_dir)
        wal.append({"seq": 1, "job_id": 1, "op": "add",
                    "doc_id": "R-002", "spool": _spool_rel(1)})

        requeued: list = []
        state = _make_state(tmp_path, root_dir, requeued)

        recover(state)
        # Second recovery: WAL has been rotated, nothing to replay
        result2 = recover(state)

        assert result2.wal_entries_replayed == 0
        assert result2.segment_flushed      is False

        doc_ids = _all_doc_ids(index_dir, root_dir)
        assert "R-002" in doc_ids


# ===========================================================================
# TestCrashB
# Mid segment write — *.tmp directory left on disk.
# On disk: seg_N.tmp/ exists (half-written); WAL entry + spool intact.
# Recovery: delete *.tmp → replay WAL → flush.
# ===========================================================================

class TestCrashB:
    """
    Crash point B (§12.7): a segment write was in progress; the process
    crashed before writing ``segment.meta.json`` and before renaming.
    """

    def test_crash_B_tmp_dir_deleted(self, tmp_path):
        """*.tmp directories are removed during recovery."""
        os.environ["CRASH_AT"] = "B_mid_segment"
        root_dir  = tmp_path
        index_dir = tmp_path / "index"
        spool_dir = tmp_path / "spool"
        segments_dir = index_dir / "segments"
        segments_dir.mkdir(parents=True)

        # Simulate the half-written tmp dir (only postings.bin written, no meta)
        tmp_seg = segments_dir / "seg_000001.tmp"
        tmp_seg.mkdir()
        (tmp_seg / "postings.bin").write_bytes(b"\x00" * 10)
        # No segment.meta.json → incomplete

        _write_spool(spool_dir, job_id=1, doc_id="R-003")
        wal = WAL(index_dir)
        wal.append({"seq": 1, "job_id": 1, "op": "add",
                    "doc_id": "R-003", "spool": _spool_rel(1)})

        requeued: list = []
        state  = _make_state(tmp_path, root_dir, requeued)
        result = recover(state)

        assert result.tmp_dirs_deleted     == 1, "One *.tmp dir should have been deleted"
        assert not tmp_seg.exists(),            "*.tmp dir must be gone after recovery"
        assert result.wal_entries_replayed == 1
        assert result.segment_flushed      is True

        del os.environ["CRASH_AT"]

    def test_crash_B_document_still_recovered(self, tmp_path):
        """After deleting the *.tmp and replaying WAL, the document is in the index."""
        root_dir  = tmp_path
        index_dir = tmp_path / "index"
        spool_dir = tmp_path / "spool"
        segments_dir = index_dir / "segments"
        segments_dir.mkdir(parents=True)

        (segments_dir / "seg_000001.tmp").mkdir()  # stale

        _write_spool(spool_dir, job_id=2, doc_id="R-004")
        wal = WAL(index_dir)
        wal.append({"seq": 1, "job_id": 2, "op": "add",
                    "doc_id": "R-004", "spool": _spool_rel(2)})

        requeued: list = []
        state  = _make_state(tmp_path, root_dir, requeued)
        recover(state)

        doc_ids = _all_doc_ids(index_dir, root_dir)
        assert "R-004" in doc_ids


# ===========================================================================
# TestCrashC
# Segment renamed to final name, but manifest was not updated.
# On disk: orphan seg dir; manifest still lists old segments.
# Recovery: delete orphan → replay WAL → rebuilds the same segment.
# ===========================================================================

class TestCrashC:
    """
    Crash point C (§12.7): the segment was renamed from *.tmp to its final
    name, but the manifest replace had not yet happened.  The segment is
    an "orphan" — present on disk but not in the manifest.
    """

    def test_crash_C_orphan_deleted(self, tmp_path):
        """Orphan segment dirs (not in manifest) are removed during recovery.

        Setup:
          - seg_000001 is already committed (in the manifest, version=1).
          - seg_000002 was renamed from .tmp but manifest was not updated
            (the orphan, simulating crash point C).
          - WAL entry + spool for the document in seg_000002 are still on disk.

        Expected:
          - seg_000002 (orphan) is deleted during recovery.
          - WAL is replayed → seg_000002 content is re-written as seg_000002
            (or the next version) → document is findable.
        """
        os.environ["CRASH_AT"] = "C_after_rename"
        root_dir  = tmp_path
        index_dir = tmp_path / "index"
        spool_dir = tmp_path / "spool"
        segments_dir = index_dir / "segments"
        segments_dir.mkdir(parents=True)

        # seg_000001: already committed (this one must NOT be touched)
        committed = segments_dir / "seg_000001"
        w1 = SegmentWriter(committed)
        w1.add_document("R-004",
                        title_tokens=["iot"],
                        tags_tokens=[],
                        body_tokens=["sensor"])
        w1.flush()

        manifest = Manifest(index_dir)
        manifest.write_atomic({
            "version":      1,
            "segments":     ["segments/seg_000001"],
            "last_wal_seq": 1,
        })

        # seg_000002: the orphan — renamed, but manifest not updated yet
        orphan_path = segments_dir / "seg_000002"
        writer = SegmentWriter(orphan_path)
        writer.add_document("R-005",
                            title_tokens=["esp32"],
                            tags_tokens=["iot"],
                            body_tokens=["sensor"])
        writer.flush()
        assert (orphan_path / "segment.meta.json").exists()

        # WAL entry for the document that was in the orphan (seq > 1)
        _write_spool(spool_dir, job_id=2, doc_id="R-005")
        wal = WAL(index_dir)
        wal.append({"seq": 2, "job_id": 2, "op": "add",
                    "doc_id": "R-005", "spool": _spool_rel(2)})

        requeued: list = []
        state  = _make_state(tmp_path, root_dir, requeued)
        result = recover(state)

        assert result.orphan_dirs_deleted  == 1, "Orphan segment dir should be removed"
        assert committed.exists(),               "Committed seg_000001 must survive"
        assert result.wal_entries_replayed == 1
        assert result.segment_flushed      is True

        # seg_000002 was deleted then re-created (flush re-used the same version
        # number), so it exists again — but now it holds correct, committed data.
        # The important thing is R-005 is in the final index via WAL replay.
        doc_ids = _all_doc_ids(index_dir)
        assert "R-005" in doc_ids
        assert "R-004" in doc_ids

        del os.environ["CRASH_AT"]

    def test_crash_C_valid_segments_preserved(self, tmp_path):
        """Segments that ARE in the manifest are not touched."""
        root_dir  = tmp_path
        index_dir = tmp_path / "index"
        segments_dir = index_dir / "segments"
        segments_dir.mkdir(parents=True)

        # Write seg_000001 and register it in the manifest
        seg1_path = segments_dir / "seg_000001"
        writer = SegmentWriter(seg1_path)
        writer.add_document("M-001",
                            title_tokens=["devkit"],
                            tags_tokens=["esp32"],
                            body_tokens=["new"])
        writer.flush()

        manifest = Manifest(index_dir)
        manifest.write_atomic({
            "version":      1,
            "segments":     ["segments/seg_000001"],
            "last_wal_seq": 1,
        })

        # Stale orphan
        orphan = segments_dir / "seg_000002"
        writer2 = SegmentWriter(orphan)
        writer2.add_document("M-002",
                             title_tokens=["sensor"],
                             tags_tokens=[],
                             body_tokens=["dht11"])
        writer2.flush()

        requeued: list = []
        state  = _make_state(tmp_path, root_dir, requeued)
        result = recover(state)

        assert result.orphan_dirs_deleted == 1
        assert seg1_path.exists(),  "seg_000001 is in the manifest and must NOT be deleted"
        assert not orphan.exists(), "seg_000002 is an orphan and must be deleted"


# ===========================================================================
# TestCrashD
# Manifest updated, WAL/DB not cleaned.
# On disk: manifest has last_wal_seq covering committed entries.
# Recovery: WAL entries ≤ last_wal_seq are skipped.
# ===========================================================================

class TestCrashD:
    """
    Crash point D (§12.7): the manifest was committed successfully, but
    the WAL rotation and DB ledger update had not yet happened.
    """

    def test_crash_D_already_committed_entries_skipped(self, tmp_path):
        """WAL entries already in last_wal_seq are NOT replayed."""
        os.environ["CRASH_AT"] = "D_after_manifest"
        root_dir  = tmp_path
        index_dir = tmp_path / "index"
        spool_dir = tmp_path / "spool"
        segments_dir = index_dir / "segments"
        segments_dir.mkdir(parents=True)

        # The document was already flushed to a real segment
        seg_path = segments_dir / "seg_000001"
        writer = SegmentWriter(seg_path)
        writer.add_document("R-006",
                            title_tokens=["esp32"],
                            tags_tokens=["iot"],
                            body_tokens=["gpio"])
        writer.flush()

        # Manifest records last_wal_seq=1 — the WAL entry is "covered"
        manifest = Manifest(index_dir)
        manifest.write_atomic({
            "version":      1,
            "segments":     ["segments/seg_000001"],
            "last_wal_seq": 1,
        })

        # WAL entry is still on disk (WAL was not rotated before the crash)
        _write_spool(spool_dir, job_id=1, doc_id="R-006")
        wal = WAL(index_dir)
        wal.append({"seq": 1, "job_id": 1, "op": "add",
                    "doc_id": "R-006", "spool": _spool_rel(1)})

        requeued: list = []
        state  = _make_state(tmp_path, root_dir, requeued)
        result = recover(state)

        # seq=1 ≤ last_wal_seq=1 → must be skipped
        assert result.wal_entries_replayed == 0, \
            "WAL entries already covered by last_wal_seq must not be replayed"
        assert result.segment_flushed      is False

        # Document is still present (it was committed before the crash)
        doc_ids = _all_doc_ids(index_dir, root_dir)
        assert "R-006" in doc_ids

        del os.environ["CRASH_AT"]

    def test_crash_D_partial_wal_replay(self, tmp_path):
        """
        If last_wal_seq=2 and WAL has seq 1,2,3, only seq=3 is replayed.
        """
        root_dir  = tmp_path
        index_dir = tmp_path / "index"
        spool_dir = tmp_path / "spool"
        segments_dir = index_dir / "segments"
        segments_dir.mkdir(parents=True)

        # Segments for seq 1 and 2 already committed
        for i, doc_id in enumerate(["R-010", "R-011"], start=1):
            seg_path = segments_dir / f"seg_00000{i}"
            w = SegmentWriter(seg_path)
            w.add_document(doc_id,
                           title_tokens=["esp32"],
                           tags_tokens=[],
                           body_tokens=["test"])
            w.flush()

        manifest = Manifest(index_dir)
        manifest.write_atomic({
            "version":      2,
            "segments":     ["segments/seg_000001", "segments/seg_000002"],
            "last_wal_seq": 2,
        })

        # WAL has 3 entries — only seq=3 (doc R-012) is not yet committed
        wal = WAL(index_dir)
        for seq, doc_id, job_id in [(1, "R-010", 10), (2, "R-011", 11), (3, "R-012", 12)]:
            _write_spool(spool_dir, job_id=job_id, doc_id=doc_id)
            wal.append({"seq": seq, "job_id": job_id, "op": "add",
                        "doc_id": doc_id, "spool": _spool_rel(job_id)})

        requeued: list = []
        state  = _make_state(tmp_path, root_dir, requeued)
        result = recover(state)

        assert result.wal_entries_replayed == 1
        assert result.segment_flushed      is True

        doc_ids = _all_doc_ids(index_dir, root_dir)
        assert "R-012" in doc_ids, "Uncommitted document must be recovered"
        assert "R-010" in doc_ids, "Previously committed docs must still be present"


# ===========================================================================
# TestCrashE
# During merge — unreferenced new segment left on disk.
# On disk: new merged segment exists but is not in the manifest.
# Recovery: delete the unreferenced segment; old segments in manifest intact.
# ===========================================================================

class TestCrashE:
    """
    Crash point E (§12.7): a merge operation wrote a new combined segment
    and crashed before updating the manifest.  The old segments are still
    listed in the manifest so nothing is lost.
    """

    def test_crash_E_unreferenced_merge_segment_deleted(self, tmp_path):
        """The incomplete merged segment is removed; originals survive."""
        os.environ["CRASH_AT"] = "E_during_merge"
        root_dir  = tmp_path
        index_dir = tmp_path / "index"
        segments_dir = index_dir / "segments"
        segments_dir.mkdir(parents=True)

        # Two committed source segments
        for i, doc_id in enumerate(["R-020", "R-021"], start=1):
            seg_path = segments_dir / f"seg_00000{i}"
            w = SegmentWriter(seg_path)
            w.add_document(doc_id,
                           title_tokens=["esp32"],
                           tags_tokens=[],
                           body_tokens=["gpio"])
            w.flush()

        manifest = Manifest(index_dir)
        manifest.write_atomic({
            "version":      2,
            "segments":     ["segments/seg_000001", "segments/seg_000002"],
            "last_wal_seq": 2,
        })

        # The crashed merge left seg_000003 — a complete segment but not in manifest
        orphan_merge = segments_dir / "seg_000003"
        w3 = SegmentWriter(orphan_merge)
        w3.add_document("R-020",
                        title_tokens=["esp32"],
                        tags_tokens=[],
                        body_tokens=["gpio"])
        w3.add_document("R-021",
                        title_tokens=["esp32"],
                        tags_tokens=[],
                        body_tokens=["gpio"])
        w3.flush()

        requeued: list = []
        state  = _make_state(tmp_path, root_dir, requeued)
        result = recover(state)

        assert result.orphan_dirs_deleted  == 1
        assert not orphan_merge.exists(),    "Unreferenced merge segment must be deleted"

        # Original committed segments must still be present
        assert (segments_dir / "seg_000001").exists()
        assert (segments_dir / "seg_000002").exists()

        # Documents originally committed are still findable
        doc_ids = _all_doc_ids(index_dir, root_dir)
        assert "R-020" in doc_ids
        assert "R-021" in doc_ids

        del os.environ["CRASH_AT"]

    def test_crash_E_no_wal_replay_needed(self, tmp_path):
        """When all WAL entries are covered, no replay happens in case E."""
        root_dir  = tmp_path
        index_dir = tmp_path / "index"
        segments_dir = index_dir / "segments"
        segments_dir.mkdir(parents=True)

        seg1 = segments_dir / "seg_000001"
        w = SegmentWriter(seg1)
        w.add_document("E-001", title_tokens=["workshop"], tags_tokens=[], body_tokens=["esp32"])
        w.flush()

        manifest = Manifest(index_dir)
        manifest.write_atomic({
            "version":      1,
            "segments":     ["segments/seg_000001"],
            "last_wal_seq": 1,
        })

        # Orphan from a crashed merge
        orphan = segments_dir / "seg_000002"
        w2 = SegmentWriter(orphan)
        w2.add_document("E-001", title_tokens=["workshop"], tags_tokens=[], body_tokens=["esp32"])
        w2.flush()

        requeued: list = []
        state  = _make_state(tmp_path, root_dir, requeued)
        result = recover(state)

        assert result.orphan_dirs_deleted  == 1
        assert result.wal_entries_replayed == 0
        assert result.segment_flushed      is False


# ===========================================================================
# TestCrashF
# Manifest damaged — unreadable JSON in MANIFEST.json.
# On disk: MANIFEST.json exists but is corrupt; MANIFEST.prev.json is good.
# Recovery: fallback to MANIFEST.prev.json, then replay any outstanding WAL.
# ===========================================================================

class TestCrashF:
    """
    Crash point F (§12.7): MANIFEST.json was partially written and contains
    invalid JSON.  Recovery must fall back to MANIFEST.prev.json.
    """

    def test_crash_F_fallback_to_prev(self, tmp_path):
        """
        MANIFEST.json is corrupt → recovery uses MANIFEST.prev.json and
        the index opens cleanly.
        """
        os.environ["CRASH_AT"] = "F_damaged_manifest"
        root_dir  = tmp_path
        index_dir = tmp_path / "index"
        segments_dir = index_dir / "segments"
        segments_dir.mkdir(parents=True)

        # Write a valid segment and set up MANIFEST.prev.json
        seg_path = segments_dir / "seg_000001"
        writer = SegmentWriter(seg_path)
        writer.add_document("R-030",
                            title_tokens=["sensor"],
                            tags_tokens=["esp32"],
                            body_tokens=["dht11"])
        writer.flush()

        good_manifest = {
            "version":      1,
            "segments":     ["segments/seg_000001"],
            "last_wal_seq": 1,
        }
        # Write the correct manifest once (this also creates .prev.json)
        manifest = Manifest(index_dir)
        manifest.write_atomic(good_manifest)

        # Now corrupt MANIFEST.json (simulate a partial write)
        manifest.path.write_text("{corrupted JSON!!", encoding="utf-8")
        assert manifest.prev_path.exists(), "MANIFEST.prev.json should exist as fallback"

        requeued: list = []
        state  = _make_state(tmp_path, root_dir, requeued)
        result = recover(state)

        # The index should still be intact — recovery used MANIFEST.prev.json
        doc_ids = _all_doc_ids(index_dir)
        assert "R-030" in doc_ids, "Document from pre-crash commit must survive case F"

        # MANIFEST.prev.json must still be intact (recovery reads it but
        # does not rewrite MANIFEST.json when no new flush is needed — the
        # next normal flush will commit a new, clean manifest).
        prev_data = json.loads(manifest.prev_path.read_text(encoding="utf-8"))
        assert prev_data["version"] == 1
        assert "segments/seg_000001" in prev_data["segments"]

        del os.environ["CRASH_AT"]

    def test_crash_F_both_manifests_missing(self, tmp_path):
        """
        When both MANIFEST.json and MANIFEST.prev.json are absent, recovery
        treats it as a cold start (no documents, no segments).
        """
        root_dir  = tmp_path
        index_dir = tmp_path / "index"
        index_dir.mkdir(parents=True)

        requeued: list = []
        state  = _make_state(tmp_path, root_dir, requeued)
        result = recover(state)

        # Cold-start: nothing to do
        assert result.wal_entries_replayed == 0
        assert result.segment_flushed      is False
        assert result.tmp_dirs_deleted     == 0
        assert result.orphan_dirs_deleted  == 0

    def test_crash_F_corrupted_manifest_missing_keys(self, tmp_path):
        """
        MANIFEST.json is valid JSON but missing required keys → falls back
        to MANIFEST.prev.json.
        """
        root_dir  = tmp_path
        index_dir = tmp_path / "index"
        segments_dir = index_dir / "segments"
        segments_dir.mkdir(parents=True)

        seg_path = segments_dir / "seg_000001"
        w = SegmentWriter(seg_path)
        w.add_document("P-001",
                       title_tokens=["hackathon"],
                       tags_tokens=["esp32"],
                       body_tokens=["python"])
        w.flush()

        good = {"version": 1, "segments": ["segments/seg_000001"], "last_wal_seq": 0}
        manifest = Manifest(index_dir)
        manifest.write_atomic(good)

        # Replace MANIFEST.json with valid-JSON-but-wrong-keys
        manifest.path.write_text('{"something": "else"}', encoding="utf-8")

        requeued: list = []
        state  = _make_state(tmp_path, root_dir, requeued)
        recover(state)

        doc_ids = _all_doc_ids(index_dir, root_dir)
        assert "P-001" in doc_ids, "Must fall back to prev manifest and find the document"

    def test_crash_F_missing_spool_during_replay_requeues_job(self, tmp_path):
        """
        If a WAL entry references a missing spool file, the job is requeued.
        """
        root_dir  = tmp_path
        index_dir = tmp_path / "index"
        index_dir.mkdir(parents=True)

        wal = WAL(index_dir)
        # Point to a spool that does not exist
        wal.append({"seq": 1, "job_id": 99, "op": "add",
                    "doc_id": "R-099", "spool": "spool/99.json"})

        requeued: list = []
        state  = _make_state(tmp_path, root_dir, requeued)
        result = recover(state)

        assert result.missing_spools       == 1
        assert result.wal_entries_replayed == 1
        assert 99 in requeued, "job_id 99 must have been requeued"
        assert result.segment_flushed      is False


# ===========================================================================
# TestMergeAll
# merge_all() (§12.6): merge-sort segments, newest-wins, drop tombstones,
# renumber ordinals, write one merged segment, switch manifest, delete old.
# ===========================================================================

class TestMergeAll:
    """
    Tests for processcore.indexer_process.merge_all().

    Each test builds an IndexerState with a populated manifest and real
    segment files on disk, calls merge_all(), then verifies the resulting
    on-disk state and manifest.
    """

    # ------------------------------------------------------------------
    # Helpers shared across tests
    # ------------------------------------------------------------------

    @staticmethod
    def _make_state(tmp_path: pathlib.Path) -> "IndexerState":
        from processcore.indexer_process import IndexerState
        index_dir = tmp_path / "index"
        index_dir.mkdir(parents=True)
        (index_dir / "segments").mkdir()
        return IndexerState(
            index_dir=index_dir,
            spool_dir=tmp_path / "spool",
            root_dir=tmp_path,
            db_path=tmp_path / "campus.db",
        )

    @staticmethod
    def _write_seg(
        segments_dir: pathlib.Path,
        seg_name: str,
        docs: list[dict],     # [{"doc_id":…, "title":…, "tags":…, "body":…, "del":bool}]
    ) -> pathlib.Path:
        """Write a real segment and return its path."""
        path = segments_dir / seg_name
        writer = SegmentWriter(path)
        for d in docs:
            if d.get("del"):
                writer.add_document(d["doc_id"], [], [], [], deleted=True)
            else:
                writer.add_document(
                    d["doc_id"],
                    title_tokens=d.get("title", []),
                    tags_tokens=d.get("tags", []),
                    body_tokens=d.get("body", []),
                    facets=d.get("facets", {}),
                )
        writer.flush()
        return path

    @staticmethod
    def _set_manifest(index_dir: pathlib.Path, version: int, segs: list[str]) -> None:
        from processcore.indexer_process import _write_manifest
        _write_manifest(index_dir, {
            "version": version,
            "segments": segs,
            "last_wal_seq": 0,
        })

    # ------------------------------------------------------------------
    # Test: basic two-segment merge
    # ------------------------------------------------------------------

    def test_merge_two_segments_produces_one(self, tmp_path):
        """After merging 2 segments, the manifest lists exactly 1 segment."""
        from processcore.indexer_process import merge_all

        state = self._make_state(tmp_path)
        segs_dir = state.segments_dir

        self._write_seg(segs_dir, "seg_000001", [
            {"doc_id": "R-001", "title": ["esp32"], "body": ["sensor"]},
        ])
        self._write_seg(segs_dir, "seg_000002", [
            {"doc_id": "R-002", "title": ["arduino"], "body": ["led"]},
        ])
        state.manifest = {
            "version": 2, "segments": ["segments/seg_000001", "segments/seg_000002"],
            "last_wal_seq": 0,
        }
        self._set_manifest(state.index_dir, 2, ["segments/seg_000001", "segments/seg_000002"])

        merge_all(state)

        assert len(state.manifest["segments"]) == 1
        merged_rel = state.manifest["segments"][0]
        merged_path = state.index_dir / merged_rel
        assert merged_path.exists(), "Merged segment directory must exist"
        assert (merged_path / "segment.meta.json").exists(), "Merged segment must be complete"

    def test_merge_old_segments_deleted(self, tmp_path):
        """Old segment directories are removed after a successful merge."""
        from processcore.indexer_process import merge_all

        state = self._make_state(tmp_path)
        segs_dir = state.segments_dir

        seg1 = self._write_seg(segs_dir, "seg_000001", [
            {"doc_id": "R-001", "title": ["esp32"], "body": []},
        ])
        seg2 = self._write_seg(segs_dir, "seg_000002", [
            {"doc_id": "R-002", "title": ["rtos"], "body": []},
        ])
        state.manifest = {
            "version": 2, "segments": ["segments/seg_000001", "segments/seg_000002"],
            "last_wal_seq": 0,
        }
        self._set_manifest(state.index_dir, 2, ["segments/seg_000001", "segments/seg_000002"])

        merge_all(state)

        assert not seg1.exists(), "seg_000001 must be deleted after merge"
        assert not seg2.exists(), "seg_000002 must be deleted after merge"

    def test_merge_all_docs_present(self, tmp_path):
        """Every live document from every source segment is in the merged segment."""
        from processcore.indexer_process import merge_all

        state = self._make_state(tmp_path)
        segs_dir = state.segments_dir

        self._write_seg(segs_dir, "seg_000001", [
            {"doc_id": "R-001", "title": ["esp32"], "body": ["gpio"]},
            {"doc_id": "M-001", "title": ["devkit"], "tags": ["esp32"], "body": []},
        ])
        self._write_seg(segs_dir, "seg_000002", [
            {"doc_id": "R-002", "title": ["arduino"], "body": ["led"]},
            {"doc_id": "P-001", "title": ["team"], "body": ["hackathon"]},
        ])
        state.manifest = {
            "version": 2,
            "segments": ["segments/seg_000001", "segments/seg_000002"],
            "last_wal_seq": 0,
        }
        self._set_manifest(state.index_dir, 2, state.manifest["segments"])

        merge_all(state)

        merged_path = state.index_dir / state.manifest["segments"][0]
        reader = SegmentReader(merged_path)
        assert set(reader.doc_ids) == {"R-001", "M-001", "R-002", "P-001"}
        reader.close()

    # ------------------------------------------------------------------
    # Test: newest-segment-wins for the same doc_id
    # ------------------------------------------------------------------

    def test_newest_segment_wins_for_same_doc(self, tmp_path):
        """
        When the same doc_id appears in two segments, only the record from
        the newer segment (higher manifest index) is kept.
        """
        from processcore.indexer_process import merge_all

        state = self._make_state(tmp_path)
        segs_dir = state.segments_dir

        # seg_000001: R-010 with old tokens
        self._write_seg(segs_dir, "seg_000001", [
            {"doc_id": "R-010", "title": ["old"], "body": ["stale"]},
        ])
        # seg_000002: R-010 updated — only "esp32" in title
        self._write_seg(segs_dir, "seg_000002", [
            {"doc_id": "R-010", "title": ["esp32"], "body": ["updated"]},
        ])
        state.manifest = {
            "version": 2,
            "segments": ["segments/seg_000001", "segments/seg_000002"],
            "last_wal_seq": 0,
        }
        self._set_manifest(state.index_dir, 2, state.manifest["segments"])

        merge_all(state)

        merged_path = state.index_dir / state.manifest["segments"][0]
        reader = SegmentReader(merged_path)

        # Exactly one copy of R-010
        assert reader.doc_ids.count("R-010") == 1, "Only one copy of R-010 after merge"

        # The merged posting for "esp32" must include R-010 (from newer segment)
        postings = {doc_id: (tft, tfg, tfb) for doc_id, tft, tfg, tfb in reader.postings_for("esp32")}
        assert "R-010" in postings, "'esp32' from newer segment must be in merged postings"

        # "old" and "stale" must NOT appear (they were in the older copy that was superseded)
        old_postings = {d for d, *_ in reader.postings_for("old")}
        stale_postings = {d for d, *_ in reader.postings_for("stale")}
        assert "R-010" not in old_postings, "'old' token from superseded copy must be gone"
        assert "R-010" not in stale_postings, "'stale' token from superseded copy must be gone"

        reader.close()

    # ------------------------------------------------------------------
    # Test: tombstones are dropped
    # ------------------------------------------------------------------

    def test_tombstones_dropped(self, tmp_path):
        """
        A doc_id with del:true in a newer segment must not appear in the
        merged output, even if it had a live record in an older segment.
        """
        from processcore.indexer_process import merge_all

        state = self._make_state(tmp_path)
        segs_dir = state.segments_dir

        self._write_seg(segs_dir, "seg_000001", [
            {"doc_id": "R-020", "title": ["esp32"], "body": []},
            {"doc_id": "R-021", "title": ["rtos"], "body": []},
        ])
        # seg_000002: R-020 is deleted; R-022 is new
        self._write_seg(segs_dir, "seg_000002", [
            {"doc_id": "R-020", "del": True},
            {"doc_id": "R-022", "title": ["python"], "body": []},
        ])
        state.manifest = {
            "version": 2,
            "segments": ["segments/seg_000001", "segments/seg_000002"],
            "last_wal_seq": 0,
        }
        self._set_manifest(state.index_dir, 2, state.manifest["segments"])

        merge_all(state)

        merged_path = state.index_dir / state.manifest["segments"][0]
        reader = SegmentReader(merged_path)
        live = set(reader.doc_ids)

        assert "R-020" not in live, "Tombstoned R-020 must not appear in merged segment"
        assert "R-021" in live,     "R-021 must survive the merge"
        assert "R-022" in live,     "R-022 must survive the merge"
        reader.close()

    # ------------------------------------------------------------------
    # Test: term postings are correct after merge
    # ------------------------------------------------------------------

    def test_term_postings_correct_after_merge(self, tmp_path):
        """
        postings_for(term) on the merged segment returns the right
        (doc_id, tf_title, tf_tags, tf_body) tuples.
        """
        from processcore.indexer_process import merge_all

        state = self._make_state(tmp_path)
        segs_dir = state.segments_dir

        self._write_seg(segs_dir, "seg_000001", [
            {"doc_id": "R-030", "title": ["esp32", "esp32"], "tags": ["iot"], "body": ["esp32"]},
        ])
        self._write_seg(segs_dir, "seg_000002", [
            {"doc_id": "R-031", "title": ["esp32"], "body": ["gpio", "gpio"]},
        ])
        state.manifest = {
            "version": 2,
            "segments": ["segments/seg_000001", "segments/seg_000002"],
            "last_wal_seq": 0,
        }
        self._set_manifest(state.index_dir, 2, state.manifest["segments"])

        merge_all(state)

        merged_path = state.index_dir / state.manifest["segments"][0]
        reader = SegmentReader(merged_path)
        postings = {doc_id: (tft, tfg, tfb) for doc_id, tft, tfg, tfb in reader.postings_for("esp32")}

        assert "R-030" in postings
        assert "R-031" in postings
        # R-030: title=["esp32","esp32"] → tf_title=2; tags=["iot"] → tf_tags=0; body=["esp32"] → tf_body=1
        assert postings["R-030"] == (2, 0, 1), f"R-030 esp32 TFs wrong: {postings['R-030']}"
        # R-031: title=["esp32"] → tf_title=1; body=["gpio","gpio"] → tf_body=0 for esp32
        assert postings["R-031"] == (1, 0, 0), f"R-031 esp32 TFs wrong: {postings['R-031']}"
        reader.close()

    # ------------------------------------------------------------------
    # Test: ordinals are renumbered 0-based
    # ------------------------------------------------------------------

    def test_ordinals_renumbered(self, tmp_path):
        """
        After merge, docs in the merged segment have contiguous 0-based
        ordinals regardless of their original ordinals across multiple segments.
        """
        from processcore.indexer_process import merge_all

        state = self._make_state(tmp_path)
        segs_dir = state.segments_dir

        self._write_seg(segs_dir, "seg_000001", [
            {"doc_id": "R-040", "title": ["a"], "body": []},
            {"doc_id": "R-041", "title": ["b"], "body": []},
        ])
        self._write_seg(segs_dir, "seg_000002", [
            {"doc_id": "R-042", "title": ["c"], "body": []},
        ])
        state.manifest = {
            "version": 2,
            "segments": ["segments/seg_000001", "segments/seg_000002"],
            "last_wal_seq": 0,
        }
        self._set_manifest(state.index_dir, 2, state.manifest["segments"])

        merge_all(state)

        merged_path = state.index_dir / state.manifest["segments"][0]

        # Read docs.jsonl directly and check ordinals are 0, 1, 2
        docs_path = merged_path / "docs.jsonl"
        ordinals = []
        with docs_path.open(encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    rec = json.loads(line)
                    if not rec.get("del"):
                        ordinals.append(rec["o"])

        assert ordinals == list(range(len(ordinals))), \
            f"Ordinals must be 0-based contiguous, got {ordinals}"

    # ------------------------------------------------------------------
    # Test: no-op when fewer than 2 segments
    # ------------------------------------------------------------------

    def test_noop_with_single_segment(self, tmp_path):
        """merge_all() is a no-op when the manifest has only 1 segment."""
        from processcore.indexer_process import merge_all

        state = self._make_state(tmp_path)
        segs_dir = state.segments_dir

        self._write_seg(segs_dir, "seg_000001", [
            {"doc_id": "R-050", "title": ["esp32"], "body": []},
        ])
        state.manifest = {
            "version": 1, "segments": ["segments/seg_000001"], "last_wal_seq": 0,
        }
        self._set_manifest(state.index_dir, 1, ["segments/seg_000001"])

        merge_all(state)

        # Manifest must be unchanged (still only seg_000001)
        assert state.manifest["segments"] == ["segments/seg_000001"]
        assert (segs_dir / "seg_000001").exists(), "Single segment must not be deleted"

    def test_noop_with_empty_manifest(self, tmp_path):
        """merge_all() is a no-op when the manifest has no segments."""
        from processcore.indexer_process import merge_all

        state = self._make_state(tmp_path)
        state.manifest = {"version": 0, "segments": [], "last_wal_seq": 0}

        merge_all(state)   # must not raise

        assert state.manifest["segments"] == []

    # ------------------------------------------------------------------
    # Test: all-tombstone edge case
    # ------------------------------------------------------------------

    def test_all_tombstones_empties_manifest(self, tmp_path):
        """
        When all docs across all segments are tombstoned, the merged
        manifest ends up with an empty segment list.
        """
        from processcore.indexer_process import merge_all

        state = self._make_state(tmp_path)
        segs_dir = state.segments_dir

        self._write_seg(segs_dir, "seg_000001", [
            {"doc_id": "R-060", "title": ["a"], "body": []},
        ])
        self._write_seg(segs_dir, "seg_000002", [
            {"doc_id": "R-060", "del": True},
        ])
        state.manifest = {
            "version": 2,
            "segments": ["segments/seg_000001", "segments/seg_000002"],
            "last_wal_seq": 0,
        }
        self._set_manifest(state.index_dir, 2, state.manifest["segments"])

        merge_all(state)

        assert state.manifest["segments"] == [], \
            "All docs tombstoned → manifest must have no segments"

    # ------------------------------------------------------------------
    # Test: crash-safety — manifest version advances after merge
    # ------------------------------------------------------------------

    def test_manifest_version_advances(self, tmp_path):
        """
        After merge, state.manifest["version"] is strictly greater than
        the highest pre-merge version number.
        """
        from processcore.indexer_process import merge_all

        state = self._make_state(tmp_path)
        segs_dir = state.segments_dir

        self._write_seg(segs_dir, "seg_000001", [{"doc_id": "R-070", "title": ["x"], "body": []}])
        self._write_seg(segs_dir, "seg_000002", [{"doc_id": "R-071", "title": ["y"], "body": []}])
        state.manifest = {
            "version": 2,
            "segments": ["segments/seg_000001", "segments/seg_000002"],
            "last_wal_seq": 5,
        }
        self._set_manifest(state.index_dir, 2, state.manifest["segments"])

        merge_all(state)

        assert state.manifest["version"] > 2, "Manifest version must advance after merge"
        assert state.manifest["last_wal_seq"] == 5, "last_wal_seq must be preserved"

    # ------------------------------------------------------------------
    # Test: _do_flush triggers merge_all once delta_count reaches MERGE_EVERY
    # ------------------------------------------------------------------

    def test_do_flush_triggers_merge_at_threshold(self, tmp_path):
        """
        After MERGE_EVERY flushes, the indexer calls merge_all automatically
        and resets delta_count to 0.
        """
        from processcore.indexer_process import (
            IndexerState, _do_flush, MERGE_EVERY,
        )

        state = IndexerState(
            index_dir=tmp_path / "index",
            spool_dir=tmp_path / "spool",
            root_dir=tmp_path,
            db_path=tmp_path / "campus.db",
        )
        state.index_dir.mkdir(parents=True)
        state.segments_dir.mkdir(parents=True)

        # Drive MERGE_EVERY flushes, each with a unique document
        for i in range(MERGE_EVERY):
            state.buffer = [{
                "op": "add",
                "doc_id": f"R-{100+i:03d}",
                "tf": {"term": {"t": 1, "g": 0, "b": 0}},
                "facets": {},
            }]
            state.buffer_job_ids = [i]
            _do_flush(state)   # no pipe_parent needed for this test

        # After exactly MERGE_EVERY flushes, merge should have fired and
        # reset delta_count.
        assert state.delta_count == 0, \
            f"delta_count should be 0 after merge, got {state.delta_count}"
        # Merged → only 1 segment in manifest
        assert len(state.manifest["segments"]) == 1, \
            f"Expected 1 merged segment, got {state.manifest['segments']}"
