"""
tests/recovery/test_crash_recovery.py
-------------------------------------
Crash-recovery integration tests for the CampusConnect inverted index
(§12.7, FR-06, KPI #4).

Unlike unit tests that stub out flushing and DB callbacks, these tests
exercise the real `processcore.indexer_process` recovery pipeline against
real on-disk WAL files, segments, manifests, SQLite `index_jobs` rows,
`search_service.load_snapshot`, and a real `indexer_main` subprocess
killed mid-flight.

Covered scenarios:
  1. test_wal_replay_after_unflushed_crash
  2. test_manifest_fallback_to_prev
  3. test_tmp_dir_cleanup_and_wal_recovery
  4. test_missing_spool_requeues_job_in_sqlite
  5. test_real_subprocess_kill_and_restart_recovery
"""

from __future__ import annotations

import json
import multiprocessing
import pathlib
import sqlite3
import time

import pytest

from docmind.index.manifest import Manifest
from docmind.index.segment import SegmentReader
from docmind.tokenizer import tokenize
from processcore import heartbeat
from processcore.indexer_process import (
    IndexerState,
    indexer_main,
    maybe_flush,
    process_incoming,
    recover,
)
from processcore.search_service import handle_search, load_snapshot

SCHEMA_PATH = pathlib.Path(__file__).resolve().parents[2] / "datavault" / "schema.sql"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_env(tmp_path: pathlib.Path) -> tuple[pathlib.Path, pathlib.Path, pathlib.Path, pathlib.Path, sqlite3.Connection]:
    """Create root, spool, index dirs and an initialized SQLite DB."""
    root_dir = tmp_path / "app"
    spool_dir = root_dir / "data" / "spool"
    index_dir = root_dir / "data" / "index"
    db_path = root_dir / "data" / "campus.db"

    spool_dir.mkdir(parents=True)
    (index_dir / "segments").mkdir(parents=True)

    conn = sqlite3.connect(str(db_path), isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))

    return root_dir, spool_dir, index_dir, db_path, conn


def _insert_job(conn: sqlite3.Connection, doc_type: str, source_id: int, spool_rel: str, status: str = "extracted") -> int:
    cur = conn.execute(
        "INSERT INTO index_jobs (doc_type, source_id, op, status, spool_path) "
        "VALUES (?, ?, 'add', ?, ?)",
        (doc_type, source_id, status, spool_rel),
    )
    return cur.lastrowid


def _write_spool(
    root_dir: pathlib.Path,
    spool_dir: pathlib.Path,
    job_id: int,
    doc_id: str,
    term: str,
) -> str:
    spool_path = spool_dir / f"{job_id}.json"
    tokens = tokenize(term)
    tf = {tok: {"t": 1, "g": 1, "b": 2} for tok in tokens}
    payload = {
        "doc_id": doc_id,
        "op": "add",
        "len": 4 * len(tokens),
        "tf": tf,
        "facets": {"college": "KLE"},
    }
    spool_path.write_text(json.dumps(payload), encoding="utf-8")
    return str(spool_path.relative_to(root_dir))


def _create_state(root_dir: pathlib.Path, spool_dir: pathlib.Path, index_dir: pathlib.Path, db_path: pathlib.Path) -> IndexerState:
    return IndexerState(
        index_dir=index_dir,
        spool_dir=spool_dir,
        root_dir=root_dir,
        db_path=db_path,
    )


def _search_doc_ids(index_dir: pathlib.Path, query: str) -> list[str]:
    snap = load_snapshot(index_dir)
    try:
        res = handle_search(snap, {"type": "search", "request_id": "rec", "q": query, "top_k": 20}, None)
        found: list[str] = []
        for cat in ("R", "M", "P", "E"):
            for item in res["groups"][cat]["items"]:
                found.append(item["doc_id"])
        return sorted(found)
    finally:
        snap.close()


def _wait_until(predicate, timeout: float = 10.0, interval: float = 0.05) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(interval)
    return False


# ---------------------------------------------------------------------------
# Recovery test cases
# ---------------------------------------------------------------------------

class TestCrashRecovery:
    def test_wal_replay_after_unflushed_crash(self, tmp_path):
        root_dir, spool_dir, index_dir, db_path, conn = _make_env(tmp_path)
        try:
            # 1. Commit doc 1 cleanly into segment 1
            j1 = _insert_job(conn, "R", 1, "data/spool/1.json")
            s1 = _write_spool(root_dir, spool_dir, j1, "R-001", "esp32")

            state = _create_state(root_dir, spool_dir, index_dir, db_path)
            recover(state)
            process_incoming(state, {"type": "index", "job_id": j1, "spool": s1})
            assert maybe_flush(state, force=True) is True

            # 2. Buffer docs 2 and 3 (appended + fsynced to wal.log) WITHOUT flushing
            j2 = _insert_job(conn, "M", 2, "data/spool/2.json")
            s2 = _write_spool(root_dir, spool_dir, j2, "M-002", "esp32")
            j3 = _insert_job(conn, "P", 3, "data/spool/3.json")
            s3 = _write_spool(root_dir, spool_dir, j3, "P-003", "esp32")

            process_incoming(state, {"type": "index", "job_id": j2, "spool": s2})
            process_incoming(state, {"type": "index", "job_id": j3, "spool": s3})

            # Simulate abrupt process death before flush: drop old state, start fresh
            del state
            assert _search_doc_ids(index_dir, "esp32") == ["R-001"]

            # 3. Restart indexer and run recovery
            restarted = _create_state(root_dir, spool_dir, index_dir, db_path)
            recover(restarted)

            assert _search_doc_ids(index_dir, "esp32") == ["M-002", "P-003", "R-001"]
            for jid in (j1, j2, j3):
                row = conn.execute("SELECT status FROM index_jobs WHERE id = ?", (jid,)).fetchone()
                assert row["status"] == "indexed"
        finally:
            conn.close()

    def test_manifest_fallback_to_prev(self, tmp_path):
        root_dir, spool_dir, index_dir, db_path, conn = _make_env(tmp_path)
        try:
            state = _create_state(root_dir, spool_dir, index_dir, db_path)
            recover(state)

            # Commit two segments so MANIFEST.json and MANIFEST.prev.json are populated
            j1 = _insert_job(conn, "R", 10, "data/spool/1.json")
            s1 = _write_spool(root_dir, spool_dir, j1, "R-010", "rtos")
            process_incoming(state, {"type": "index", "job_id": j1, "spool": s1})
            maybe_flush(state, force=True)

            j2 = _insert_job(conn, "E", 11, "data/spool/2.json")
            s2 = _write_spool(root_dir, spool_dir, j2, "E-011", "rtos")
            process_incoming(state, {"type": "index", "job_id": j2, "spool": s2})
            maybe_flush(state, force=True)

            # Corrupt MANIFEST.json (crash case F)
            manifest_helper = Manifest(index_dir)
            assert manifest_helper.prev_path.exists()
            manifest_helper.path.write_text("{corrupt truncated json", encoding="utf-8")

            restarted = _create_state(root_dir, spool_dir, index_dir, db_path)
            recover(restarted)

            assert restarted.manifest["version"] == 2
            assert _search_doc_ids(index_dir, "rtos") == ["E-011", "R-010"]
        finally:
            conn.close()

    def test_tmp_dir_cleanup_and_wal_recovery(self, tmp_path):
        root_dir, spool_dir, index_dir, db_path, conn = _make_env(tmp_path)
        try:
            state = _create_state(root_dir, spool_dir, index_dir, db_path)
            recover(state)

            j1 = _insert_job(conn, "R", 21, "data/spool/1.json")
            s1 = _write_spool(root_dir, spool_dir, j1, "R-021", "mqtt")
            process_incoming(state, {"type": "index", "job_id": j1, "spool": s1})
            maybe_flush(state, force=True)

            # Buffer j2 in WAL, AND leave a half-written .tmp segment dir (crash case B)
            j2 = _insert_job(conn, "M", 22, "data/spool/2.json")
            s2 = _write_spool(root_dir, spool_dir, j2, "M-022", "mqtt")
            process_incoming(state, {"type": "index", "job_id": j2, "spool": s2})

            stale_tmp = index_dir / "segments" / "seg_000002.tmp"
            stale_tmp.mkdir(parents=True)
            (stale_tmp / "postings.bin").write_bytes(b"\x00\x01\x02partial")

            restarted = _create_state(root_dir, spool_dir, index_dir, db_path)
            recover(restarted)

            assert not stale_tmp.exists()
            assert _search_doc_ids(index_dir, "mqtt") == ["M-022", "R-021"]

            # Verify segment 2 is valid and readable directly
            seg2 = SegmentReader(index_dir / "segments" / "seg_000002")
            try:
                assert seg2.doc_ids == ["M-022"]
            finally:
                seg2.close()
        finally:
            conn.close()

    def test_missing_spool_requeues_job_in_sqlite(self, tmp_path):
        root_dir, spool_dir, index_dir, db_path, conn = _make_env(tmp_path)
        try:
            state = _create_state(root_dir, spool_dir, index_dir, db_path)
            recover(state)

            # Create job whose spool file exists when WAL entry is logged, then disappears
            j1 = _insert_job(conn, "R", 31, "data/spool/1.json", status="extracted")
            s1 = _write_spool(root_dir, spool_dir, j1, "R-031", "lora")
            process_incoming(state, {"type": "index", "job_id": j1, "spool": s1})

            # Remove the spool file before flush/recovery
            (root_dir / s1).unlink()

            restarted = _create_state(root_dir, spool_dir, index_dir, db_path)
            recover(restarted)

            row = conn.execute(
                "SELECT status, claimed_by FROM index_jobs WHERE id = ?", (j1,)
            ).fetchone()
            assert row["status"] == "pending"
            assert row["claimed_by"] is None
        finally:
            conn.close()

    def test_real_subprocess_kill_and_restart_recovery(self, tmp_path):
        root_dir, spool_dir, index_dir, db_path, conn = _make_env(tmp_path)
        hb = heartbeat.Heartbeats()
        p1_parent, p1_child = multiprocessing.Pipe(duplex=True)
        proc1 = multiprocessing.Process(
            target=indexer_main,
            args=(hb, heartbeat.SLOT_INDEXER, p1_child, index_dir, spool_dir, root_dir, db_path),
            daemon=True,
        )
        proc2 = None
        p2_parent = None

        try:
            # Prepare 4 jobs across categories with unique query term "zephyr"
            jobs = []
            for idx, (dtype, sid, doc_id) in enumerate([
                ("R", 101, "R-101"),
                ("M", 102, "M-102"),
                ("P", 103, "P-103"),
                ("E", 104, "E-104"),
            ], start=1):
                jid = _insert_job(conn, dtype, sid, f"data/spool/{idx}.json")
                spool_rel = _write_spool(root_dir, spool_dir, jid, doc_id, "zephyr")
                jobs.append((jid, doc_id, spool_rel))

            proc1.start()
            p1_child.close()

            # Send first 2 jobs and force commit -> wait for "indexed" ACK over Pipe
            for jid, _, spool_rel in jobs[:2]:
                p1_parent.send_bytes(json.dumps({
                    "type": "index", "job_id": jid, "spool": spool_rel,
                }).encode())
            p1_parent.send_bytes(json.dumps({"type": "commit"}).encode())

            assert p1_parent.poll(10.0), "Indexer did not acknowledge first commit"
            ack = json.loads(p1_parent.recv_bytes().decode())
            assert ack["type"] == "indexed"
            assert set(ack["job_ids"]) == {jobs[0][0], jobs[1][0]}

            # Send remaining 2 jobs WITHOUT commit, wait until WAL contains both, then KILL
            for jid, _, spool_rel in jobs[2:]:
                p1_parent.send_bytes(json.dumps({
                    "type": "index", "job_id": jid, "spool": spool_rel,
                }).encode())

            wal_path = index_dir / "wal.log"
            assert _wait_until(
                lambda: wal_path.exists()
                and "P-103" in wal_path.read_text(encoding="utf-8")
                and "E-104" in wal_path.read_text(encoding="utf-8"),
                timeout=5.0,
            ), "Uncommitted WAL entries did not reach disk before kill"

            # Hard-kill subprocess (SIGKILL / TerminateProcess) before flush
            proc1.kill()
            proc1.join(timeout=5.0)
            p1_parent.close()

            # Before restart, only the first 2 committed docs are searchable
            assert _search_doc_ids(index_dir, "zephyr") == ["M-102", "R-101"]

            # Restart a brand-new indexer_main subprocess -> runs recover() on startup
            p2_parent, p2_child = multiprocessing.Pipe(duplex=True)
            proc2 = multiprocessing.Process(
                target=indexer_main,
                args=(hb, heartbeat.SLOT_INDEXER, p2_child, index_dir, spool_dir, root_dir, db_path),
                daemon=True,
            )
            proc2.start()
            p2_child.close()

            # Wait until recovery marks all 4 jobs as indexed in SQLite
            assert _wait_until(
                lambda: conn.execute(
                    "SELECT COUNT(*) FROM index_jobs WHERE status = 'indexed'"
                ).fetchone()[0] == 4,
                timeout=10.0,
            ), "Restarted indexer did not recover and mark all 4 jobs indexed"

            # Verify full postings parity across all 4 documents
            assert _search_doc_ids(index_dir, "zephyr") == ["E-104", "M-102", "P-103", "R-101"]
        finally:
            if proc1.is_alive():
                proc1.kill()
                proc1.join(timeout=2.0)
            if p2_parent is not None:
                try:
                    p2_parent.close()
                except Exception:
                    pass
            if proc2 is not None:
                proc2.join(timeout=5.0)
                if proc2.is_alive():
                    proc2.kill()
                    proc2.join(timeout=2.0)
            conn.close()
