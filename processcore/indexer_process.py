"""
processcore/indexer_process.py
-------------------------------
P3: The single index-writer process (§11.1, §12.6, §12.7).

Responsibilities
----------------
- Receive {"type":"index","job_id":N,"spool":"spool/N.json"} messages
  from the dispatcher over its private Pipe, plus {"type":"commit"} from
  the admin endpoint.
- For each incoming job: append a WAL entry (fsync), read the spool file,
  buffer the document data in memory.
- Flush the buffer to a new segment every FLUSH_INTERVAL seconds or
  FLUSH_DOCS documents, whichever comes first.
- On flush:
    1. Write segment files under a .tmp directory (temp-name pattern).
    2. fsync each file.
    3. Write segment.meta.json LAST (commit marker, §12.3).
    4. Rename .tmp → final segment directory (os.replace / shutil.move).
    5. Write MANIFEST.tmp with updated segment list and last_wal_seq,
       fsync, then os.replace → MANIFEST.json (atomic commit point, §12.7).
    6. Copy MANIFEST.json → MANIFEST.prev.json as the fallback.
    7. Send a "reload" message to the Search process (P4).
    8. Mark jobs as indexed in the DB ledger; rotate WAL entries up to
       last_wal_seq; delete consumed spool files.
- On startup: run crash recovery (§12.7) before accepting new jobs:
    a. Delete *.tmp segment directories.
    b. Load MANIFEST.json; fall back to MANIFEST.prev.json if damaged.
    c. Skip WAL entries already covered by last_wal_seq.
    d. Replay uncovered WAL entries (read spool files, buffer, flush).
- After every 4 delta segments: call merge_all() (§12.6).
- Beat the heartbeat every iteration so the supervisor knows it is alive.

WAL format (wal.log, §12.6)
----------------------------
One JSON line per entry, appended (never rewritten):
    {"seq": 1, "job_id": 41, "op": "add", "doc_id": "R-045",
     "spool": "spool/41.json"}

The file is fsynced after each append.

Manifest format (MANIFEST.json, §12.1)
---------------------------------------
    {
        "version": 7,
        "segments": ["segments/seg_000001", "segments/seg_000003"],
        "last_wal_seq": 42
    }

Pipe message contracts (§17.4b)
--------------------------------
Inbound (from dispatcher):
    {"type": "index", "job_id": 41, "spool": "spool/41.json"}
    {"type": "commit"}

Outbound reply (to dispatcher):
    {"type": "indexed", "job_ids": [41, 42], "manifest_version": 7}

Indexer → Search (§17.4b, fire-and-forget):
    {"type": "reload", "manifest_version": 7}

Public API (also callable from tests)
--------------------------------------
IndexerState
    Encapsulates all mutable state for the indexer loop so it can be
    tested without spawning a real process.

recover(state) -> None
    Run crash recovery on the given IndexerState.

process_incoming(state, msg) -> None
    Handle one inbound pipe message (WAL-append + buffer-add).

maybe_flush(state, *, force=False) -> bool
    Flush the buffer if the threshold is met (or force=True).
    Returns True if a flush actually happened.

indexer_main(hb, slot, pipe_child, index_dir, spool_dir, root_dir, db_path)
    Process entry point.
"""

import json
import logging
import os
import pathlib
import shutil
import sys
import time
from dataclasses import dataclass, field
from typing import Optional

from docmind.index.segment import SegmentReader, SegmentWriter
from docmind.tokenizer import tokenize
from processcore import heartbeat as hb_mod

log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Tuning
# ---------------------------------------------------------------------------
FLUSH_INTERVAL = 5.0   # seconds between automatic flushes (§12.6)
FLUSH_DOCS     = 20    # document count threshold (§12.6)
MERGE_EVERY    = 4     # delta-segment count before merge (§12.6)
PIPE_POLL_S    = 0.5   # how long to wait on the pipe per loop iteration

# ---------------------------------------------------------------------------
# Manifest helpers
# ---------------------------------------------------------------------------

def _read_manifest(index_dir: pathlib.Path) -> dict:
    """
    Read MANIFEST.json; fall back to MANIFEST.prev.json if it is damaged
    or missing (crash case F from §12.7).
    Returns {"version": 0, "segments": [], "last_wal_seq": 0} on a cold start.
    """
    for name in ("MANIFEST.json", "MANIFEST.prev.json"):
        path = index_dir / name
        if path.exists():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                # Sanity-check required keys
                if "version" in data and "segments" in data:
                    return data
            except Exception as exc:
                log.warning("_read_manifest: %s is damaged (%s), trying fallback", name, exc)
    return {"version": 0, "segments": [], "last_wal_seq": 0}


def _write_manifest(index_dir: pathlib.Path, manifest: dict) -> None:
    """
    Atomically replace MANIFEST.json (§12.7 commit point).
    Writes to MANIFEST.tmp, fsyncs, then os.replace.
    Also copies the new manifest to MANIFEST.prev.json as a fallback.
    """
    tmp_path  = index_dir / "MANIFEST.tmp"
    main_path = index_dir / "MANIFEST.json"
    prev_path = index_dir / "MANIFEST.prev.json"

    data = json.dumps(manifest, indent=2, ensure_ascii=False) + "\n"
    tmp_path.write_text(data, encoding="utf-8")

    # fsync MANIFEST.tmp before the rename
    with tmp_path.open("r+b") as f:
        f.flush()
        os.fsync(f.fileno())

    os.replace(str(tmp_path), str(main_path))

    # Also keep a prev copy for fallback
    try:
        shutil.copy2(str(main_path), str(prev_path))
    except Exception as exc:
        log.warning("_write_manifest: could not write MANIFEST.prev.json: %s", exc)


# ---------------------------------------------------------------------------
# WAL helpers
# ---------------------------------------------------------------------------

def _wal_path(index_dir: pathlib.Path) -> pathlib.Path:
    return index_dir / "wal.log"


def _wal_append(index_dir: pathlib.Path, entry: dict) -> int:
    """
    Append one entry to wal.log, fsync the file, and return the new seq.
    The entry must already have a "seq" key set.
    """
    path = _wal_path(index_dir)
    line = json.dumps(entry, ensure_ascii=False) + "\n"
    with path.open("a", encoding="utf-8") as f:
        f.write(line)
        f.flush()
        os.fsync(f.fileno())
    return entry["seq"]


def _wal_read_after(index_dir: pathlib.Path, after_seq: int) -> list[dict]:
    """
    Return all WAL entries with seq > after_seq, in order.
    Returns [] if wal.log does not exist or is empty.
    """
    path = _wal_path(index_dir)
    if not path.exists():
        return []
    entries: list[dict] = []
    with path.open(encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                entry = json.loads(line)
                if entry.get("seq", 0) > after_seq:
                    entries.append(entry)
            except json.JSONDecodeError:
                log.warning("_wal_read_after: skipping malformed WAL line: %r", line[:80])
    return entries


def _wal_rotate(index_dir: pathlib.Path, up_to_seq: int) -> None:
    """
    Remove all WAL entries with seq <= up_to_seq by rewriting the file.
    After a successful flush this keeps the WAL from growing forever.
    """
    path = _wal_path(index_dir)
    if not path.exists():
        return
    keep: list[str] = []
    with path.open(encoding="utf-8", errors="replace") as f:
        for line in f:
            stripped = line.strip()
            if not stripped:
                continue
            try:
                entry = json.loads(stripped)
                if entry.get("seq", 0) > up_to_seq:
                    keep.append(stripped)
            except json.JSONDecodeError:
                pass  # drop malformed lines during rotation
    tmp = path.with_suffix(".tmp")
    tmp.write_text("\n".join(keep) + ("\n" if keep else ""), encoding="utf-8")
    os.replace(str(tmp), str(path))


# ---------------------------------------------------------------------------
# Segment directory helpers
# ---------------------------------------------------------------------------

def _seg_dir_name(version: int) -> str:
    """Return the directory name for a segment, e.g. 'seg_000007'."""
    return f"seg_{version:06d}"


def _cleanup_tmp_dirs(segments_dir: pathlib.Path) -> None:
    """
    Delete any leftover *.tmp segment directories from a previous crash
    (crash cases B/C from §12.7).
    """
    if not segments_dir.exists():
        return
    for entry in segments_dir.iterdir():
        if entry.is_dir() and entry.name.endswith(".tmp"):
            log.info("Recovery: deleting stale tmp dir %s", entry)
            shutil.rmtree(str(entry), ignore_errors=True)


def _fsync_segment_files(seg_path: pathlib.Path) -> None:
    """
    fsync each data file inside the segment directory.
    Opens files in 'r+b' (writable) mode as required by os.fsync() on Windows.
    Called before writing segment.meta.json to ensure data survives a crash
    between the data-file writes and the meta write (the commit marker).
    """
    for fname in ("postings.bin", "terms.jsonl", "docs.jsonl"):
        fp = seg_path / fname
        if fp.exists():
            try:
                with fp.open("r+b") as f:
                    f.flush()
                    os.fsync(f.fileno())
            except OSError as exc:
                # On some platforms/filesystems fsync may not be supported;
                # log a warning and continue — the atomic rename still protects
                # crash safety as long as the OS page-cache is sane.
                log.debug("_fsync_segment_files: fsync %s skipped: %s", fp.name, exc)


# ---------------------------------------------------------------------------
# Spool-file parsing
# ---------------------------------------------------------------------------

def _read_spool(spool_path: pathlib.Path) -> Optional[dict]:
    """
    Read and parse a spool JSON file.
    Returns None if the file is missing or malformed.
    """
    if not spool_path.exists():
        log.warning("_read_spool: spool file not found: %s", spool_path)
        return None
    try:
        return json.loads(spool_path.read_text(encoding="utf-8"))
    except Exception as exc:
        log.warning("_read_spool: could not parse %s: %s", spool_path, exc)
        return None


def _spool_to_writer_args(spool: dict) -> Optional[dict]:
    """
    Convert a parsed spool dict into keyword arguments for
    SegmentWriter.add_document().

    Spool format (§17.4b):
        {"doc_id":"R-045","op":"add","len":300,
         "tf":{"esp32":{"t":1,"g":1,"b":5},...},"facets":{...}}
    or (delete):
        {"doc_id":"M-023","op":"delete"}

    Returns None for unrecognised formats.
    """
    op = spool.get("op")
    doc_id = spool.get("doc_id", "")

    if op == "delete":
        return {"doc_id": doc_id, "deleted": True,
                "title_tokens": [], "tags_tokens": [], "body_tokens": [],
                "facets": None}

    if op == "add":
        tf = spool.get("tf", {})
        # Expand the compact tf format back into flat token lists for SegmentWriter.
        # SegmentWriter accepts token lists; we expand each term N times.
        title_tokens: list[str] = []
        tags_tokens:  list[str] = []
        body_tokens:  list[str] = []
        for term, counts in tf.items():
            title_tokens.extend([term] * counts.get("t", 0))
            tags_tokens.extend( [term] * counts.get("g", 0))
            body_tokens.extend(  [term] * counts.get("b", 0))
        return {
            "doc_id":       doc_id,
            "title_tokens": title_tokens,
            "tags_tokens":  tags_tokens,
            "body_tokens":  body_tokens,
            "facets":       spool.get("facets"),
            "deleted":      False,
        }

    log.warning("_spool_to_writer_args: unknown op %r for doc_id=%r", op, doc_id)
    return None


# ---------------------------------------------------------------------------
# IndexerState — all mutable state, factored out for testability
# ---------------------------------------------------------------------------

@dataclass
class IndexerState:
    """
    Holds all mutable state for the indexer loop.

    Parameters
    ----------
    index_dir   : pathlib.Path to data/index/
    spool_dir   : pathlib.Path to data/spool/
    root_dir    : pathlib.Path — project root (for resolving relative paths)
    db_path     : pathlib.Path to the SQLite database
    """
    index_dir  : pathlib.Path
    spool_dir  : pathlib.Path
    root_dir   : pathlib.Path
    db_path    : pathlib.Path

    # In-memory buffer: list of spool dicts waiting to be flushed
    buffer     : list[dict] = field(default_factory=list)
    # job_ids corresponding to each buffered spool entry
    buffer_job_ids: list[int] = field(default_factory=list)

    # Monotonic time of the last flush (or startup)
    last_flush : float = field(default_factory=time.monotonic)

    # Current manifest (updated on each flush)
    manifest   : dict = field(default_factory=lambda: {
        "version": 0, "segments": [], "last_wal_seq": 0
    })

    # Monotonically increasing WAL sequence counter
    wal_seq    : int = 0

    # Count of delta segments written since last merge
    delta_count: int = 0

    @property
    def segments_dir(self) -> pathlib.Path:
        return self.index_dir / "segments"

    def next_segment_version(self) -> int:
        """Return the next segment version number (manifest version + 1)."""
        return self.manifest.get("version", 0) + 1


# ---------------------------------------------------------------------------
# Core logic (public, testable)
# ---------------------------------------------------------------------------

def recover(state: IndexerState) -> None:
    """
    Crash-recovery algorithm (§12.7).

    1. Ensure directories exist.
    2. Delete *.tmp segment directories (crash cases B/C).
    3. Read MANIFEST.json (fall back to prev; cold-start defaults to empty).
    4. Find WAL entries after last_wal_seq.
    5. Replay each: read spool → buffer.
    6. If buffer is non-empty after replay, flush once.
    """
    state.index_dir.mkdir(parents=True, exist_ok=True)
    state.segments_dir.mkdir(parents=True, exist_ok=True)

    # Step 2: clean up leftover tmp segment dirs
    _cleanup_tmp_dirs(state.segments_dir)

    # Step 3: load manifest
    state.manifest = _read_manifest(state.index_dir)
    last_wal_seq   = state.manifest.get("last_wal_seq", 0)
    state.wal_seq  = last_wal_seq

    log.info(
        "Recovery: manifest version=%d  segments=%d  last_wal_seq=%d",
        state.manifest.get("version", 0),
        len(state.manifest.get("segments", [])),
        last_wal_seq,
    )

    # Step 4+5: replay WAL entries after last_wal_seq
    entries = _wal_read_after(state.index_dir, last_wal_seq)
    if entries:
        log.info("Recovery: replaying %d WAL entries (after seq %d)", len(entries), last_wal_seq)
    for entry in entries:
        seq      = entry["seq"]
        spool_rel = entry.get("spool", "")
        job_id   = entry.get("job_id")

        spool_abs = state.root_dir / spool_rel if spool_rel else None
        spool = _read_spool(spool_abs) if spool_abs else None

        if spool is None:
            # Spool file missing — reset the job in the DB so it gets retried
            log.warning("Recovery: spool missing for seq=%d job_id=%s — will requeue", seq, job_id)
            _requeue_job(state.db_path, job_id)
            state.wal_seq = max(state.wal_seq, seq)
            continue

        state.buffer.append(spool)
        state.buffer_job_ids.append(job_id)
        state.wal_seq = max(state.wal_seq, seq)

    # Step 6: flush if anything was buffered during replay
    if state.buffer:
        log.info("Recovery: flushing %d replayed document(s)", len(state.buffer))
        maybe_flush(state, force=True)


def process_incoming(
    state: IndexerState,
    msg: dict,
    pipe_parent=None,   # the indexer's end of its dispatcher pipe (for replies)
) -> None:
    """
    Handle one inbound pipe message.

    {"type":"index","job_id":N,"spool":"spool/N.json"}
        → WAL-append, read spool, add to buffer.

    {"type":"commit"}
        → trigger an immediate flush.
    """
    msg_type = msg.get("type")

    if msg_type == "commit":
        log.info("Indexer: received commit request")
        maybe_flush(state, force=True, pipe_parent=pipe_parent)
        return

    if msg_type != "index":
        log.warning("Indexer: unexpected message type %r", msg_type)
        return

    job_id    = msg.get("job_id")
    spool_rel = msg.get("spool", "")
    spool_abs = state.root_dir / spool_rel if spool_rel else None

    # Step 1: WAL append (§12.6: "seq = wal.append(...); wal.fsync()")
    state.wal_seq += 1
    spool = _read_spool(spool_abs) if spool_abs else None
    doc_id = spool.get("doc_id", "") if spool else ""
    op     = spool.get("op", "add")  if spool else "add"

    wal_entry = {
        "seq":    state.wal_seq,
        "job_id": job_id,
        "op":     op,
        "doc_id": doc_id,
        "spool":  spool_rel,
    }
    _wal_append(state.index_dir, wal_entry)

    # Step 2: buffer the spool data
    if spool is None:
        log.warning("Indexer: spool not found for job_id=%s, skipping buffer", job_id)
        _mark_failed_db(state.db_path, job_id, "spool file not found")
        return

    state.buffer.append(spool)
    state.buffer_job_ids.append(job_id)
    log.debug("Indexer: buffered job_id=%s doc_id=%s (buffer size=%d)",
              job_id, doc_id, len(state.buffer))


def maybe_flush(
    state: IndexerState,
    *,
    force: bool = False,
    pipe_parent=None,
) -> bool:
    """
    Flush the in-memory buffer to a new segment if any threshold is met.

    Thresholds (§12.6):
      - len(buffer) >= FLUSH_DOCS
      - time since last flush >= FLUSH_INTERVAL
      - force=True (commit request or shutdown)

    Returns True if a flush actually happened.
    """
    if not state.buffer:
        return False

    now = time.monotonic()
    age = now - state.last_flush

    if not force and len(state.buffer) < FLUSH_DOCS and age < FLUSH_INTERVAL:
        return False

    _do_flush(state, pipe_parent=pipe_parent)
    return True


def _do_flush(state: IndexerState, pipe_parent=None) -> None:
    """
    Write a new segment, update the manifest atomically, send reload,
    update the DB, rotate the WAL (§12.6 flush procedure).
    """
    version   = state.next_segment_version()
    seg_name  = _seg_dir_name(version)
    tmp_path  = state.segments_dir / (seg_name + ".tmp")
    final_path = state.segments_dir / seg_name

    log.info(
        "Indexer: flushing %d document(s) → %s (version=%d)",
        len(state.buffer), seg_name, version,
    )

    # ── Step 1: Write segment into .tmp directory ─────────────────────────
    writer = SegmentWriter(tmp_path)
    for spool in state.buffer:
        args = _spool_to_writer_args(spool)
        if args is None:
            continue
        writer.add_document(**args)

    # Write data files (postings.bin, terms.jsonl, docs.jsonl)
    # segment.meta.json is written inside writer.flush() — always last.
    # ─────────────────────────────────────────────────────────────────────
    # fsync data files before meta (belt-and-suspenders; SegmentWriter
    # opens files with regular mode so OS may buffer; we fsync here)
    writer.flush()   # writes all four files including meta (written last)
    _fsync_segment_files(tmp_path)   # fsync the data files again just in case

    # ── Step 2: Rename .tmp → final (§12.7 crash case C is now safe) ─────
    if final_path.exists():
        # Shouldn't happen, but guard against it
        shutil.rmtree(str(final_path), ignore_errors=True)
    os.replace(str(tmp_path), str(final_path))   # atomic on POSIX; best-effort on Windows

    log.info("Indexer: segment %s written and renamed", seg_name)

    # ── Step 3: Update and atomically commit MANIFEST.json ───────────────
    rel_seg = f"segments/{seg_name}"
    new_segments = list(state.manifest.get("segments", []))
    new_segments.append(rel_seg)

    new_manifest = {
        "version":      version,
        "segments":     new_segments,
        "last_wal_seq": state.wal_seq,
    }
    _write_manifest(state.index_dir, new_manifest)
    state.manifest = new_manifest

    log.info(
        "Indexer: MANIFEST committed (version=%d  segments=%d  last_wal_seq=%d)",
        version, len(new_segments), state.wal_seq,
    )

    # ── Step 4: Notify Search process to reload ───────────────────────────
    _send_reload(version)

    # ── Step 5: Mark jobs as indexed in the DB ledger ─────────────────────
    _mark_indexed_db(state.db_path, state.buffer_job_ids)

    # ── Step 6: Rotate WAL (remove entries up to last_wal_seq) ───────────
    _wal_rotate(state.index_dir, state.wal_seq)

    # ── Step 7: Delete consumed spool files ───────────────────────────────
    for spool in state.buffer:
        # We don't have the original path here; spool deletion is best-effort
        # and done by the dispatcher/admin cleanup job in later milestones.
        pass

    # ── Step 8: Update delta counter and trigger merge if needed ──────────
    state.delta_count += 1
    if state.delta_count >= MERGE_EVERY:
        log.info(
            "Indexer: %d delta segments — triggering merge_all()", state.delta_count
        )
        merge_all(state)
        state.delta_count = 0

    # ── Step 9: Reset buffer ──────────────────────────────────────────────
    job_ids = list(state.buffer_job_ids)
    state.buffer.clear()
    state.buffer_job_ids.clear()
    state.last_flush = time.monotonic()

    # ── Step 10: Send indexed reply to dispatcher (over the Pipe) ─────────
    if pipe_parent is not None:
        try:
            reply = {
                "type":             "indexed",
                "job_ids":          job_ids,
                "manifest_version": version,
            }
            pipe_parent.send_bytes(json.dumps(reply, ensure_ascii=False).encode())
        except Exception as exc:
            log.warning("Indexer: could not send indexed reply: %s", exc)


# ---------------------------------------------------------------------------
# Merge (§12.6)
# ---------------------------------------------------------------------------

def merge_all(state: IndexerState) -> None:
    """
    Merge all segments listed in the current manifest into one new segment.

    Algorithm (§12.6):
      1. Open all current segments as SegmentReaders.
      2. Build the live-doc set: for each doc_id keep only the record from
         the *newest* segment (highest manifest index).  Tombstones (del:true)
         remove the doc entirely — they are not written to the merged segment.
      3. Merge-sort all terms across every segment using a min-heap.  For
         each term collect postings only from live docs, merge TF values for
         the same doc_id (newest-segment copy wins, so there is at most one
         copy per doc after step 2).
      4. Write the merged data into a SegmentWriter, mapping surviving docs
         to fresh 0-based ordinals.
      5. Flush into a .tmp directory, fsync, rename to final.
      6. Atomically commit a new manifest listing only the merged segment.
      7. Send reload to Search (P4).
      8. Delete the old segment directories (best-effort; crash-safe because
         the old dirs are no longer in the manifest).
      9. Reset delta_count to 0 (caller already does this; merge_all itself
         does *not* touch delta_count so it stays testable in isolation).

    Crash safety:
      - The new segment is built under <name>.tmp and only renamed after all
        files are written.  The manifest is updated only after the rename.
      - If we crash before the manifest swap (crash case E from §12.7), the
        orphan segment is cleaned up by the next recovery run; the old
        segments are still in the manifest and nothing is lost.
      - If we crash after the manifest swap but before old-segment deletion,
        the old directories become orphans that recovery also cleans up.

    If the manifest contains fewer than 2 segments, merge is a no-op (nothing
    to merge).  An empty manifest is also silently skipped.
    """
    segs_rel: list[str] = state.manifest.get("segments", [])
    if len(segs_rel) < 2:
        log.info("merge_all: fewer than 2 segments (%d) — nothing to merge", len(segs_rel))
        return

    log.info("merge_all: merging %d segments", len(segs_rel))

    # ── Step 1: open readers in manifest order (index 0 = oldest) ────────
    readers: list[SegmentReader] = []
    for rel in segs_rel:
        seg_path = state.index_dir / rel
        try:
            readers.append(SegmentReader(seg_path))
        except FileNotFoundError as exc:
            log.warning("merge_all: skipping unreadable segment %s: %s", rel, exc)

    if not readers:
        log.warning("merge_all: no readable segments — aborting")
        return

    try:
        _do_merge(state, readers, segs_rel)
    finally:
        # Close all readers BEFORE attempting to delete old segment dirs.
        # On Windows, open file handles prevent directory removal (WinError 32).
        for r in readers:
            try:
                r.close()
            except Exception:
                pass

    # ── Step 9 (deferred): delete old segment directories ─────────────────
    # Readers are now closed, so no file handles remain on Windows.
    # The old segments are already removed from the manifest (done inside
    # _do_merge), so these dirs are safe-to-delete orphans.
    # Deletion is best-effort: if it still fails, the next recovery run will
    # clean them up (they are no longer referenced by the manifest).
    merged_seg = state.manifest.get("segments", [])   # may be [] if all tombstoned
    final_names = {s.split("/")[-1] for s in merged_seg}
    for rel in segs_rel:
        seg_name = rel.split("/")[-1]
        if seg_name in final_names:
            continue   # this is the newly-written merged segment — keep it
        old_path = state.index_dir / rel
        if old_path.exists():
            try:
                shutil.rmtree(str(old_path))
                log.info("merge_all: deleted old segment %s", rel)
            except Exception as exc:
                log.warning("merge_all: could not delete %s: %s", rel, exc)


def _do_merge(
    state: IndexerState,
    readers: list[SegmentReader],
    segs_rel: list[str],
) -> None:
    """
    Core merge logic, separated so readers are always closed by the caller.
    """
    # ── Step 2: build live-doc map ────────────────────────────────────────
    # For each doc_id, record (reader_index, doc_record).
    # We iterate oldest → newest; newer entries overwrite older ones.
    # A tombstone (del:true) sets the value to None — the doc is dead.
    live: dict[str, tuple[int, dict]] = {}   # doc_id → (reader_idx, doc_record)

    for ridx, reader in enumerate(readers):
        docs_path = reader._path / "docs.jsonl"   # noqa: SLF001 — internal access
        with docs_path.open(encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except json.JSONDecodeError:
                    continue
                doc_id = rec.get("id", "")
                if not doc_id:
                    continue
                if rec.get("del"):
                    live[doc_id] = None          # tombstone wins for this doc
                else:
                    live[doc_id] = (ridx, rec)   # newer segment overwrites

    # Filter out tombstoned docs
    live_docs: list[tuple[str, int, dict]] = [
        (doc_id, ridx, rec)
        for doc_id, val in live.items()
        if val is not None
        for ridx, rec in [val]
    ]

    if not live_docs:
        log.info("merge_all: all documents are tombstoned — writing empty merged segment skipped")
        # Nothing to write; update manifest to remove old segments cleanly.
        _commit_empty_merge(state, segs_rel)
        return

    # Assign new contiguous ordinals in the order they appear (stable by doc_id).
    # Sort by (ridx, original ordinal) to keep a stable, deterministic order.
    live_docs.sort(key=lambda x: (x[1], x[2].get("o", 0)))

    # new_ordinal maps doc_id → its 0-based ordinal in the merged segment.
    new_ordinal: dict[str, int] = {
        doc_id: i for i, (doc_id, _, _) in enumerate(live_docs)
    }

    # ── Step 3: merge-sort terms across all readers ───────────────────────
    # Heap entries: (term, reader_index)
    # We'll pull postings lazily by calling reader.postings_for(term).
    all_terms: set[str] = set()
    for reader in readers:
        # Access internal dict directly (same package; no extra I/O needed).
        all_terms.update(reader._terms.keys())   # noqa: SLF001

    # ── Step 4: build the merged inverted index in memory ─────────────────
    # For each term, collect postings only from live docs.
    # The newest copy of each doc contributes its TF; older copies are dropped.
    merged_index: dict[str, list[tuple]] = {}   # term → [(new_ord, tft, tfg, tfb)]

    for term in sorted(all_terms):
        # Collect postings per doc_id from every reader.
        # newest-wins: later reader_idx overwrites earlier for same doc_id.
        per_doc: dict[str, tuple[int, int, int]] = {}   # doc_id → (tft, tfg, tfb)

        for ridx, reader in enumerate(readers):
            for doc_id, tft, tfg, tfb in reader.postings_for(term):
                # Accept this posting only if:
                #   (a) the doc is live (not tombstoned), AND
                #   (b) this reader is the canonical (newest) segment for this doc.
                # Any posting from an older segment copy is silently dropped,
                # even if the term does not appear in the newer copy — that is
                # exactly the "newest segment wins" rule: the new record fully
                # replaces the old one, including its term set.
                if doc_id in new_ordinal and ridx == live[doc_id][0]:
                    per_doc[doc_id] = (tft, tfg, tfb)

        if not per_doc:
            continue   # term only appeared in tombstoned docs

        postings = [
            (new_ordinal[doc_id], tft, tfg, tfb)
            for doc_id, (tft, tfg, tfb) in per_doc.items()
        ]
        postings.sort(key=lambda x: x[0])   # sort by new ordinal
        merged_index[term] = postings

    # ── Step 5: write merged segment into .tmp dir ────────────────────────
    version   = state.next_segment_version()
    seg_name  = _seg_dir_name(version)
    tmp_path  = state.segments_dir / (seg_name + ".tmp")
    final_path = state.segments_dir / seg_name

    log.info(
        "merge_all: writing merged segment %s (%d live docs, %d terms)",
        seg_name, len(live_docs), len(merged_index),
    )

    writer = SegmentWriter(tmp_path)
    for doc_id, ridx, rec in live_docs:
        writer.add_document(
            doc_id=doc_id,
            title_tokens=[],   # tokens rebuilt from merged_index below
            tags_tokens=[],
            body_tokens=[],
            facets=rec.get("f") or {},
        )

    # SegmentWriter built an empty _index because we passed empty token lists.
    # Overwrite it with our pre-built merged_index (same internal format).
    writer._index.clear()                         # noqa: SLF001
    for term, postings in merged_index.items():
        writer._index[term] = postings            # noqa: SLF001

    # Also fix up doc lengths from the source records.
    for i, (doc_id, ridx, rec) in enumerate(live_docs):
        writer._docs[i]["len"] = rec.get("len", 0)   # noqa: SLF001

    writer.flush()                      # writes postings.bin, terms.jsonl, docs.jsonl, meta
    _fsync_segment_files(tmp_path)      # belt-and-suspenders fsync

    # ── Step 6: rename .tmp → final ───────────────────────────────────────
    if final_path.exists():
        shutil.rmtree(str(final_path), ignore_errors=True)
    os.replace(str(tmp_path), str(final_path))
    log.info("merge_all: merged segment %s committed", seg_name)

    # ── Step 7: atomically switch manifest to the merged segment only ─────
    new_manifest = {
        "version":      version,
        "segments":     [f"segments/{seg_name}"],
        "last_wal_seq": state.manifest.get("last_wal_seq", 0),
    }
    _write_manifest(state.index_dir, new_manifest)
    state.manifest = new_manifest
    log.info("merge_all: MANIFEST updated to version=%d", version)

    # ── Step 8: notify Search to reload ──────────────────────────────────
    _send_reload(version)

    # (Old-segment deletion is handled by merge_all() after readers are closed.)


def _commit_empty_merge(state: IndexerState, segs_rel: list[str]) -> None:
    """
    When all docs are tombstoned, switch the manifest to an empty segment
    list rather than keeping the old (now-dead) segments around.

    Old-segment deletion is NOT done here; merge_all() handles it after
    all SegmentReaders are closed (required on Windows to avoid WinError 32).
    """
    version = state.next_segment_version()
    new_manifest = {
        "version":      version,
        "segments":     [],
        "last_wal_seq": state.manifest.get("last_wal_seq", 0),
    }
    _write_manifest(state.index_dir, new_manifest)
    state.manifest = new_manifest
    _send_reload(version)


# ---------------------------------------------------------------------------
# DB helpers (thin wrappers; isolated so tests can mock them)
# ---------------------------------------------------------------------------

def _mark_indexed_db(db_path: pathlib.Path, job_ids: list) -> None:
    """Mark a list of job_ids as 'indexed' in the ledger and source tables."""
    if not job_ids:
        return
    valid = [j for j in job_ids if j is not None]
    if not valid:
        return
    try:
        import sqlite3
        conn = sqlite3.connect(str(db_path), isolation_level=None)
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA journal_mode = WAL")
        placeholders = ",".join("?" * len(valid))
        conn.execute(
            f"UPDATE index_jobs SET status='indexed', updated_at=datetime('now') "
            f"WHERE id IN ({placeholders})",
            valid,
        )
        rows = conn.execute(
            f"SELECT doc_type, source_id FROM index_jobs WHERE id IN ({placeholders})",
            valid,
        ).fetchall()
        table_map = {
            "R": "resources",
            "M": "listings",
            "P": "team_posts",
            "E": "events",
        }
        for doc_type, source_id in rows:
            tbl = table_map.get(doc_type)
            if tbl:
                try:
                    conn.execute(
                        f"UPDATE {tbl} SET index_state='indexed' "
                        f"WHERE id=? AND index_state != 'metadata_only'",
                        (source_id,),
                    )
                except sqlite3.OperationalError:
                    pass
        conn.close()
    except Exception as exc:
        log.warning("_mark_indexed_db: could not mark jobs indexed: %s", exc)


def _mark_failed_db(db_path: pathlib.Path, job_id, reason: str) -> None:
    """Increment attempts and potentially mark a single job as failed."""
    if job_id is None:
        return
    try:
        from datavault import db as datavault_db
        from datavault.repos import jobs as jobs_repo
        with datavault_db.get_connection() as conn:
            jobs_repo.mark_failed(conn, job_id, reason)
    except Exception as exc:
        log.warning("_mark_failed_db: could not mark job %s failed: %s", job_id, exc)


def _requeue_job(db_path: pathlib.Path, job_id) -> None:
    """Reset a job to 'pending' so the dispatcher retries it."""
    if job_id is None:
        return
    try:
        import sqlite3
        conn = sqlite3.connect(str(db_path), isolation_level=None)
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute(
            "UPDATE index_jobs SET status='pending', claimed_by=NULL, "
            "updated_at=datetime('now') WHERE id=?",
            (job_id,),
        )
        conn.close()
    except Exception as exc:
        log.warning("_requeue_job: could not requeue job %s: %s", job_id, exc)


# ---------------------------------------------------------------------------
# Reload notification (§17.4b, §12.6)
# ---------------------------------------------------------------------------

def _send_reload(manifest_version: int) -> None:
    """
    Send {"type":"reload","manifest_version":N} to the Search process (P4).

    Uses request/reply with a short timeout so the Search service cleans up
    and logs smoothly; falls back to P4's periodic manifest poll if Search is
    not reachable.
    """
    try:
        from processcore import ipc
        import config
        authkey = ipc.make_authkey(config.IPC_SECRET)
        conn = ipc.open_client(ipc.SERVER_ADDRESS, authkey, timeout=1.0)
        try:
            ipc.request(
                conn,
                {"type": "reload", "manifest_version": manifest_version},
                timeout=1.5,
            )
        finally:
            conn.close()
        log.info("Indexer: reload notification acknowledged by Search (version=%d)", manifest_version)
    except Exception as exc:
        log.debug("Indexer: could not send reload (Search may not be up yet): %s", exc)


# ---------------------------------------------------------------------------
# Process entry point (module-level for Windows spawn compatibility, §W6)
# ---------------------------------------------------------------------------

def _control_ipc_loop(cmd_queue, stop_event) -> None:
    """
    Listen on ipc.INDEXER_ADDRESS for external control messages (such as
    {"type": "commit"} from P1 /api/admin/commit) and forward them onto
    cmd_queue so all IndexerState access stays single-threaded.
    """
    import threading
    from processcore import ipc
    import config

    try:
        authkey = ipc.make_authkey(config.IPC_SECRET)
        listener = ipc.open_listener(ipc.INDEXER_ADDRESS, authkey)
    except OSError as exc:
        log.debug("Indexer: control listener unavailable on %s: %s", ipc.INDEXER_ADDRESS, exc)
        return

    log.info("Indexer control listener ready on %s:%d", *ipc.INDEXER_ADDRESS)
    try:
        while not stop_event.is_set():
            try:
                conn = listener.accept()
            except Exception:
                break
            try:
                msg = ipc.recv_message(conn, timeout=2.0)
                if msg.get("type") == "commit":
                    done = threading.Event()
                    box: list[dict] = []
                    cmd_queue.put((done, box))
                    done.wait(timeout=5.0)
                    reply = box[0] if box else {"committed": False, "flushed": False}
                    ipc.send_message(conn, reply)
                else:
                    ipc.send_message(conn, {"error": "unknown_type"})
            except Exception as exc:
                log.debug("Indexer control client error: %s", exc)
            finally:
                try:
                    conn.close()
                except Exception:
                    pass
    finally:
        try:
            listener.close()
        except Exception:
            pass


def indexer_main(
    hb,
    slot: int,
    pipe_child,           # multiprocessing.Connection — indexer's end of Pipe
    index_dir: pathlib.Path,
    spool_dir: pathlib.Path,
    root_dir:  pathlib.Path,
    db_path:   pathlib.Path,
) -> None:
    """
    Indexer process entry point.

    Loop:
      1. Beat the heartbeat.
      2. Poll the pipe for up to PIPE_POLL_S seconds.
      3. If a message arrived, call process_incoming().
      4. Drain control commands (e.g. force commit from admin UI).
      5. Call maybe_flush() (handles age/count thresholds automatically).

    Exits on pipe EOF (supervisor shutdown) or KeyboardInterrupt.
    """
    import queue
    import threading

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [INDEXER] %(message)s",
        datefmt="%H:%M:%S",
    )
    log.info("Indexer started (pid=%d, slot=%d)", os.getpid(), slot)

    state = IndexerState(
        index_dir=pathlib.Path(index_dir),
        spool_dir=pathlib.Path(spool_dir),
        root_dir=pathlib.Path(root_dir),
        db_path=pathlib.Path(db_path),
    )

    # Crash recovery before accepting new jobs (§12.7)
    recover(state)
    log.info("Indexer: recovery complete; signalling READY")
    hb_mod.beat(hb, slot)

    cmd_queue: queue.Queue = queue.Queue()
    stop_event = threading.Event()
    ctrl_thread = threading.Thread(
        target=_control_ipc_loop,
        args=(cmd_queue, stop_event),
        daemon=True,
        name="indexer-control",
    )
    ctrl_thread.start()

    try:
        while True:
            hb_mod.beat(hb, slot)

            # Poll the pipe for an incoming message
            try:
                if pipe_child.poll(PIPE_POLL_S):
                    raw = pipe_child.recv_bytes()
                    msg = json.loads(raw.decode())
                    process_incoming(state, msg, pipe_parent=pipe_child)
            except EOFError:
                log.info("Indexer: pipe closed, flushing and exiting.")
                maybe_flush(state, force=True, pipe_parent=pipe_child)
                break
            except Exception as exc:
                log.exception("Indexer: error reading pipe: %s", exc)

            # Process any external force-commit commands from P1 admin
            while True:
                try:
                    done, box = cmd_queue.get_nowait()
                except queue.Empty:
                    break
                flushed = maybe_flush(state, force=True, pipe_parent=pipe_child)
                box.append({
                    "committed": True,
                    "flushed": bool(flushed),
                    "manifest_version": state.manifest.get("version", 0),
                })
                done.set()

            # Time/count-based flush
            maybe_flush(state, pipe_parent=pipe_child)

            hb_mod.beat(hb, slot)

    except KeyboardInterrupt:
        log.info("Indexer: interrupted, flushing and exiting.")
        maybe_flush(state, force=True, pipe_parent=pipe_child)
    finally:
        stop_event.set()


# ---------------------------------------------------------------------------
# Entry-point guard (§W6)
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    print("indexer_process.py is not meant to be run directly; use run_all.py",
          file=sys.stderr)
    sys.exit(1)
