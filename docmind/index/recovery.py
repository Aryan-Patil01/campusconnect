"""
docmind/index/recovery.py
-------------------------
Crash-recovery algorithm for the CampusConnect inverted index (§12.7).

This module implements the exact recovery procedure described in the
§12.7 table, as a standalone function that is called by the indexer
process on every startup before it accepts new jobs.

§12.7 Crash-point table
-----------------------

+---+---------------------------------------------+---------------------+---------------------------------+
| # | Crash happens…                              | On disk             | Recovery on restart             |
+===+=============================================+=====================+=================================+
| A | After WAL append, before segment write      | WAL entry, spool    | Replay WAL from spool →         |
|   |                                             | file                | rebuild buffer → flush          |
+---+---------------------------------------------+---------------------+---------------------------------+
| B | Mid segment write                           | seg_N.tmp/          | Delete *.tmp; replay WAL        |
|   |                                             | half-written        |                                 |
+---+---------------------------------------------+---------------------+---------------------------------+
| C | Segment renamed, manifest not yet updated   | Orphan segment dir  | Delete orphan; replay WAL       |
|   |                                             |                     | (rebuilds the same segment)     |
+---+---------------------------------------------+---------------------+---------------------------------+
| D | Manifest updated, WAL/DB not cleaned        | Manifest            | Skip WAL entries ≤              |
|   |                                             | last_wal_seq covers | last_wal_seq; mark jobs indexed |
|   |                                             | entries             |                                 |
+---+---------------------------------------------+---------------------+---------------------------------+
| E | During merge                                | Unreferenced new    | Delete it; old segments are     |
|   |                                             | segment             | still in the manifest           |
+---+---------------------------------------------+---------------------+---------------------------------+
| F | Manifest damaged                            | Unreadable JSON     | Use MANIFEST.prev.json, then    |
|   |                                             |                     | replay WAL                      |
+---+---------------------------------------------+---------------------+---------------------------------+

Recovery algorithm (§12.7, last paragraph):

    1. Read manifest (fallback to prev — covers F).
    2. Delete *.tmp segment directories — covers B.
    3. Delete unreferenced segment directories — covers C and E.
    4. Replay WAL entries after ``last_wal_seq`` (missing spool →
       requeue job in ledger) — covers A and D.
    5. If any documents were buffered during replay, flush once.
    6. Signal READY.

Adding the same document twice is harmless (newest wins), so replay is
**idempotent**.

Public API
----------
RecoveryState
    Lightweight dataclass — the indexer passes one in on every startup.

recover(state: RecoveryState) -> RecoveryResult
    Run the full recovery procedure.
    Returns a ``RecoveryResult`` with counts that the caller can log.

RecoveryResult
    .tmp_dirs_deleted   : int
    .orphan_dirs_deleted: int
    .wal_entries_replayed: int
    .missing_spools     : int  (jobs requeued due to missing spool files)
    .segment_flushed    : bool (True if a recovery flush happened)
"""

from __future__ import annotations

import logging
import os
import pathlib
import shutil
from dataclasses import dataclass, field
from typing import Callable, Optional

from docmind.index.wal import WAL
from docmind.index.manifest import Manifest
from docmind.index.segment import SegmentWriter

log = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Public data structures
# ---------------------------------------------------------------------------

@dataclass
class RecoveryState:
    """
    All inputs the recovery function needs.

    Parameters
    ----------
    index_dir:
        Root of the index tree (contains MANIFEST.json, wal.log,
        and a ``segments/`` sub-directory).
    root_dir:
        Project root — spool paths stored in the WAL are relative to
        this directory.
    requeue_job:
        Callable(job_id) called when a spool file is missing so the job
        is reset to ``pending`` in the ledger and retried by the dispatcher.
        May be a no-op lambda in tests or cold-start scenarios without a DB.
    flush_buffer:
        Callable(buffer: list[dict]) -> None that writes a segment from
        the accumulated spool dicts and commits the manifest atomically.
        Injected so recovery does not need to know the segment-naming
        scheme; the indexer passes its own ``_do_flush`` variant here.
    """
    index_dir   : pathlib.Path
    root_dir    : pathlib.Path
    requeue_job : Callable[[Optional[int]], None]
    flush_buffer: Callable[[list[dict]], None]

    @property
    def segments_dir(self) -> pathlib.Path:
        return self.index_dir / "segments"


@dataclass
class RecoveryResult:
    """Counts returned by :func:`recover` for logging and testing."""
    tmp_dirs_deleted    : int  = 0
    orphan_dirs_deleted : int  = 0
    wal_entries_replayed: int  = 0
    missing_spools      : int  = 0
    segment_flushed     : bool = False


# ---------------------------------------------------------------------------
# Step helpers
# ---------------------------------------------------------------------------

def _delete_tmp_dirs(segments_dir: pathlib.Path) -> int:
    """
    Delete every ``*.tmp`` directory under *segments_dir* (crash case B).

    Returns the count of directories removed.
    """
    if not segments_dir.exists():
        return 0
    removed = 0
    for entry in sorted(segments_dir.iterdir()):
        if entry.is_dir() and entry.name.endswith(".tmp"):
            log.info("Recovery: removing stale tmp dir %s", entry.name)
            shutil.rmtree(str(entry), ignore_errors=True)
            removed += 1
    return removed


def _delete_orphan_dirs(segments_dir: pathlib.Path, known_segments: list[str]) -> int:
    """
    Delete segment directories that are not referenced in the manifest
    (crash cases C and E).

    *known_segments* is the ``manifest["segments"]`` list, which contains
    relative paths like ``"segments/seg_000001"``.  We compare only the
    final directory name (the ``seg_*`` part).

    Returns the count of directories removed.
    """
    if not segments_dir.exists():
        return 0

    # Build a set of the bare directory names that are referenced
    known_names: set[str] = set()
    for rel in known_segments:
        # rel is e.g. "segments/seg_000001" — take the last component
        known_names.add(pathlib.Path(rel).name)

    removed = 0
    for entry in sorted(segments_dir.iterdir()):
        # Only consider directories that look like completed segments
        # (they have a segment.meta.json; tmp dirs are already gone by now)
        if not entry.is_dir():
            continue
        if entry.name.endswith(".tmp"):
            continue   # should already be gone but be safe
        if entry.name not in known_names:
            log.info("Recovery: removing orphan segment dir %s", entry.name)
            shutil.rmtree(str(entry), ignore_errors=True)
            removed += 1
    return removed


def _read_spool(spool_path: pathlib.Path) -> Optional[dict]:
    """
    Parse a spool JSON file.  Returns ``None`` on any error.
    """
    if not spool_path.exists():
        return None
    try:
        import json
        return json.loads(spool_path.read_text(encoding="utf-8"))
    except Exception as exc:
        log.warning("Recovery: cannot read spool %s: %s", spool_path, exc)
        return None


# ---------------------------------------------------------------------------
# Main recovery function
# ---------------------------------------------------------------------------

def recover(state: RecoveryState) -> RecoveryResult:
    """
    Run the complete §12.7 crash-recovery algorithm.

    This function is **idempotent**: running it twice on the same
    directory produces the same end-state (adding a document twice is
    harmless — newest wins).

    Parameters
    ----------
    state:
        A :class:`RecoveryState` populated by the indexer process.

    Returns
    -------
    RecoveryResult
        Counts of operations performed, useful for logging and testing.
    """
    result = RecoveryResult()

    # Ensure the directory tree exists
    state.index_dir.mkdir(parents=True, exist_ok=True)
    state.segments_dir.mkdir(parents=True, exist_ok=True)

    wal      = WAL(state.index_dir)
    manifest = Manifest(state.index_dir)

    # ------------------------------------------------------------------
    # Step 1 (covers F): read manifest with automatic prev fallback
    # ------------------------------------------------------------------
    data = manifest.read()
    last_wal_seq    = data.get("last_wal_seq", 0)
    known_segments  = data.get("segments", [])

    log.info(
        "Recovery: manifest version=%d  segments=%d  last_wal_seq=%d",
        data.get("version", 0),
        len(known_segments),
        last_wal_seq,
    )

    # ------------------------------------------------------------------
    # Step 2 (covers B): delete *.tmp segment directories
    # ------------------------------------------------------------------
    result.tmp_dirs_deleted = _delete_tmp_dirs(state.segments_dir)

    # ------------------------------------------------------------------
    # Step 3 (covers C, E): delete unreferenced segment directories
    # ------------------------------------------------------------------
    result.orphan_dirs_deleted = _delete_orphan_dirs(state.segments_dir, known_segments)

    # ------------------------------------------------------------------
    # Step 4 (covers A, D): replay WAL entries after last_wal_seq
    # ------------------------------------------------------------------
    buffer: list[dict] = []

    for entry in wal.replay(after_seq=last_wal_seq):
        result.wal_entries_replayed += 1
        seq       = entry.get("seq", 0)
        job_id    = entry.get("job_id")
        spool_rel = entry.get("spool", "")

        if not spool_rel:
            log.warning("Recovery: WAL seq=%d has no spool path, skipping", seq)
            continue

        spool_abs = state.root_dir / spool_rel
        spool     = _read_spool(spool_abs)

        if spool is None:
            # Spool file is gone — reset the job so the dispatcher retries it
            log.warning(
                "Recovery: spool missing for seq=%d job_id=%s — requeueing",
                seq, job_id,
            )
            state.requeue_job(job_id)
            result.missing_spools += 1
            continue

        buffer.append(spool)

    # ------------------------------------------------------------------
    # Step 5: flush buffered replayed documents into a new segment
    # ------------------------------------------------------------------
    if buffer:
        log.info("Recovery: flushing %d replayed document(s)", len(buffer))
        state.flush_buffer(buffer)
        result.segment_flushed = True
    else:
        log.info("Recovery: no documents to replay")

    log.info(
        "Recovery complete: tmp_deleted=%d  orphans_deleted=%d  "
        "wal_replayed=%d  missing_spools=%d  flushed=%s",
        result.tmp_dirs_deleted,
        result.orphan_dirs_deleted,
        result.wal_entries_replayed,
        result.missing_spools,
        result.segment_flushed,
    )
    return result
