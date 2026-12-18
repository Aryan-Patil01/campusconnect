"""
tests/integration/test_search_pipeline.py
-----------------------------------------
End-to-end multi-engine integration tests for CampusConnect.

Unlike tests/unit/ (which isolate single modules with mocks or stubs),
these tests wire real components together across engine boundaries:

  1. TestSearchAndRankingIntegration
     - DocMind (tokenizer + SegmentWriter/Reader) + ProcessCore (search_service
       + real P5 ranking_service over TCP IPC).
     - Verifies grouped 4-category retrieval (R/M/P/E), BM25F field weights,
       closed-post status factor, tokenizer join/alias parity, and pre-filter
       DF invariance.

  2. TestMultiProcessSearchAndReload
     - Spawns real P5 Ranking and P4 Search subprocesses on test ports
       (16110/16111) and exercises live search + hot manifest reload over
       multiprocessing.connection IPC.

  3. TestIngestToSearchPipeline
     - Full 4-engine flow: DataVault (real SQLite DB on disk + repos +
       index_jobs ledger) -> ProcessCore Worker + DocMind extractors
       (.txt, .docx, .pptx) -> ProcessCore Indexer (WAL + segments +
       MANIFEST.json) -> P4 Search + P5 Ranking (real IPC subprocesses) ->
       WebVerse GET /api/search enrichment via FastAPI TestClient.
     - Also verifies update ("newest segment wins") and delete (tombstone
       on mark_sold) propagation end-to-end.
"""

from __future__ import annotations

import json
import multiprocessing
import pathlib
import sqlite3
from unittest.mock import patch

import docx as python_docx
import pytest
from fastapi.testclient import TestClient
from pptx import Presentation

from datavault import db as datavault_db
from datavault.repos import events as events_repo
from datavault.repos import jobs as jobs_repo
from datavault.repos import listings as listings_repo
from datavault.repos import resources as resources_repo
from datavault.repos import teams as teams_repo
from docmind.index.segment import SegmentWriter
from docmind.tokenizer import tokenize
from processcore import ipc
from processcore.indexer_process import (
    IndexerState,
    _write_manifest,
    maybe_flush,
    process_incoming,
)
from processcore.ranking_service import handle_rank
from processcore.search_service import handle_search, load_snapshot
from processcore.supervisor import _build_job_msg
from processcore.worker import process_job
from webverse.app import app

SCHEMA_PATH = pathlib.Path(__file__).resolve().parents[2] / "datavault" / "schema.sql"

_TEST_SECRET = "integration-test-ipc-secret"


# ---------------------------------------------------------------------------
# Subprocess targets (module-level for Windows 'spawn' compatibility)
# ---------------------------------------------------------------------------

def _p5_ranking_server(authkey: bytes, addr_conn) -> None:
    """Minimal real P5 Ranking IPC server for integration tests."""
    listener = ipc.open_listener(("127.0.0.1", 0), authkey)
    addr_conn.send(listener.address)
    addr_conn.close()
    try:
        while True:
            try:
                conn = listener.accept()
            except Exception:
                break
            try:
                while True:
                    try:
                        if not conn.poll(0.5):
                            continue
                        raw = conn.recv_bytes()
                    except EOFError:
                        break
                    msg = json.loads(raw.decode())
                    if msg.get("type") == "stop":
                        ipc.send_message(conn, {"type": "stopped"})
                        return
                    if msg.get("type") == "rank":
                        ipc.send_message(conn, handle_rank(msg))
            finally:
                conn.close()
    finally:
        listener.close()


def _p4_search_server(
    rank_addr: tuple[str, int],
    authkey: bytes,
    index_dir_str: str,
    addr_conn,
) -> None:
    """Real P4 Search IPC server wired to a real P5 Ranking subprocess."""
    index_dir = pathlib.Path(index_dir_str)
    snapshot = load_snapshot(index_dir)
    ranking_conn = ipc.open_client(rank_addr, authkey, timeout=5.0)
    listener = ipc.open_listener(("127.0.0.1", 0), authkey)
    addr_conn.send(listener.address)
    addr_conn.close()
    try:
        while True:
            try:
                conn = listener.accept()
            except Exception:
                break
            try:
                while True:
                    try:
                        if not conn.poll(0.5):
                            continue
                        raw = conn.recv_bytes()
                    except EOFError:
                        break
                    msg = json.loads(raw.decode())
                    mtype = msg.get("type")
                    if mtype == "stop":
                        ipc.send_message(conn, {"type": "stopped"})
                        return
                    if mtype == "search":
                        ipc.send_message(conn, handle_search(snapshot, msg, ranking_conn))
                    elif mtype == "reload":
                        old = snapshot
                        snapshot = load_snapshot(index_dir)
                        old.close()
                        ipc.send_message(conn, {
                            "type": "reloaded",
                            "manifest_version": snapshot.version,
                            "docs": snapshot.doc_count(),
                        })
            finally:
                conn.close()
    finally:
        snapshot.close()
        ranking_conn.close()
        listener.close()


# ---------------------------------------------------------------------------
# Shared test helpers
# ---------------------------------------------------------------------------

def _start_p5_process() -> tuple[multiprocessing.Process, tuple[str, int], bytes]:
    authkey = ipc.make_authkey(_TEST_SECRET)
    recv_conn, send_conn = multiprocessing.Pipe(duplex=False)
    proc = multiprocessing.Process(
        target=_p5_ranking_server,
        args=(authkey, send_conn),
        daemon=True,
    )
    proc.start()
    send_conn.close()
    assert recv_conn.poll(5.0), "P5 ranking subprocess did not become ready"
    addr = recv_conn.recv()
    recv_conn.close()
    return proc, addr, authkey


def _start_p4_process(
    rank_addr: tuple[str, int],
    authkey: bytes,
    index_dir: pathlib.Path,
) -> tuple[multiprocessing.Process, tuple[str, int]]:
    recv_conn, send_conn = multiprocessing.Pipe(duplex=False)
    proc = multiprocessing.Process(
        target=_p4_search_server,
        args=(rank_addr, authkey, str(index_dir), send_conn),
        daemon=True,
    )
    proc.start()
    send_conn.close()
    assert recv_conn.poll(5.0), "P4 search subprocess did not become ready"
    addr = recv_conn.recv()
    recv_conn.close()
    return proc, addr


def _stop_ipc_server(address: tuple[str, int], authkey: bytes, proc: multiprocessing.Process) -> None:
    try:
        conn = ipc.open_client(address, authkey, timeout=1.0)
        ipc.request(conn, {"type": "stop"}, timeout=2.0)
        conn.close()
    except Exception:
        pass
    proc.join(timeout=3.0)
    if proc.is_alive():
        proc.terminate()
        proc.join(timeout=2.0)


def _write_segment(seg_path: pathlib.Path, docs: list[dict]) -> None:
    writer = SegmentWriter(seg_path)
    for doc in docs:
        writer.add_document(
            doc_id=doc["doc_id"],
            title_tokens=tokenize(doc.get("title", "")),
            tags_tokens=tokenize(doc.get("tags", "")),
            body_tokens=tokenize(doc.get("body", "")),
            facets=doc.get("facets"),
            deleted=doc.get("deleted", False),
        )
    writer.flush()


def _create_index_with_segments(
    index_dir: pathlib.Path,
    segments: list[list[dict]],
) -> None:
    seg_dir = index_dir / "segments"
    seg_dir.mkdir(parents=True, exist_ok=True)
    seg_names = []
    for i, docs in enumerate(segments, start=1):
        name = f"seg_{i:06d}"
        _write_segment(seg_dir / name, docs)
        seg_names.append(f"segments/{name}")
    _write_manifest(index_dir, {
        "version": len(segments),
        "segments": seg_names,
        "last_wal_seq": 0,
    })


def _init_temp_db(db_path: pathlib.Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(db_path), isolation_level=None, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))

    conn.execute("INSERT INTO colleges (id, name, short_name) VALUES (1, 'KLE Technological University', 'KLE')")
    conn.execute("INSERT INTO colleges (id, name, short_name) VALUES (2, 'Sunrise Institute', 'SIT')")
    conn.execute(
        "INSERT INTO users (id, name, email, password_hash, role, college_id) "
        "VALUES (1, 'Aryan', 'aryan@kle.edu', 'hash', 'student', 1)"
    )
    conn.execute(
        "INSERT INTO users (id, name, email, password_hash, role, college_id) "
        "VALUES (2, 'Vikas', 'vikas@sit.edu', 'hash', 'student', 2)"
    )
    conn.execute(
        "INSERT INTO users (id, name, email, password_hash, role) "
        "VALUES (3, 'Admin', 'admin@kle.edu', 'hash', 'admin')"
    )
    return conn


def _run_worker_and_indexer(
    conn: sqlite3.Connection,
    state: IndexerState,
    root_dir: pathlib.Path,
    spool_dir: pathlib.Path,
) -> list[int]:
    """Claim all pending jobs, run worker.process_job, then flush via IndexerState."""
    jobs = jobs_repo.claim(conn, "worker-0", limit=50)
    assert jobs, "Expected pending index_jobs in SQLite"
    processed_ids: list[int] = []

    for job in jobs:
        msg = _build_job_msg(job, conn)
        ack = process_job(msg, spool_dir, root_dir)
        assert ack["type"] == "done", f"Worker failed job {job['id']}: {ack}"
        jobs_repo.mark_extracted(conn, job["id"], ack["spool"])
        process_incoming(state, {
            "type": "index",
            "job_id": job["id"],
            "spool": ack["spool"],
        })
        processed_ids.append(job["id"])

    flushed = maybe_flush(state, force=True)
    assert flushed is True
    return processed_ids


# ---------------------------------------------------------------------------
# 1. Search + Ranking integration (real segments + real P5 IPC subprocess)
# ---------------------------------------------------------------------------

@pytest.fixture(scope="module")
def p5_server():
    proc, addr, authkey = _start_p5_process()
    yield addr, authkey
    _stop_ipc_server(addr, authkey, proc)


class TestSearchAndRankingIntegration:
    def test_unified_search_ranks_all_four_categories(self, tmp_path, p5_server):
        addr, authkey = p5_server
        index_dir = tmp_path / "index"

        docs = [
            # Resources: title hit should outrank body-only hit
            {
                "doc_id": "R-001",
                "title": "ESP32 Lab Manual",
                "tags": "iot, microcontroller",
                "body": "GPIO and Wi-Fi basics for lab.",
                "facets": {"college": "KLE", "sem": 5},
            },
            {
                "doc_id": "R-002",
                "title": "Embedded Systems Notes",
                "tags": "embedded",
                "body": "Covers timers, UART, and one mention of esp32.",
                "facets": {"college": "KLE", "sem": 5},
            },
            # Marketplace
            {
                "doc_id": "M-001",
                "title": "ESP32-WROOM DevKit",
                "tags": "esp32, board",
                "body": "Barely used microcontroller board.",
                "facets": {"college": "KLE", "price_inr": 450, "state": "active"},
            },
            {
                "doc_id": "M-002",
                "title": "Logic Analyzer",
                "tags": "esp32, debug",
                "body": "Great for debugging esp32 SPI and I2C.",
                "facets": {"college": "SIT", "price_inr": 900, "state": "active"},
            },
            # Projects: open post must outrank closed post with identical text
            {
                "doc_id": "P-001",
                "title": "ESP32 Smart Energy Meter",
                "tags": "esp32, mqtt",
                "body": "Need firmware and dashboard teammates.",
                "facets": {"college": "KLE", "state": "open"},
            },
            {
                "doc_id": "P-002",
                "title": "ESP32 Smart Energy Meter",
                "tags": "esp32, mqtt",
                "body": "Need firmware and dashboard teammates.",
                "facets": {"college": "KLE", "state": "closed"},
            },
            # Events
            {
                "doc_id": "E-001",
                "title": "ESP32 IoT Hackathon",
                "tags": "hackathon, esp32",
                "body": "Build connected hardware in 24 hours.",
                "facets": {"type": "hackathon"},
            },
        ]
        _create_index_with_segments(index_dir, [docs])
        snapshot = load_snapshot(index_dir)
        ranking_conn = ipc.open_client(addr, authkey, timeout=3.0)

        try:
            # Query uses hyphenated form "esp-32" to verify shared tokenizer parity
            reply = handle_search(
                snapshot,
                {"type": "search", "request_id": "int-1", "q": "esp-32", "top_k": 5},
                ranking_conn,
            )

            assert reply["status"] == "ok"
            assert reply["terms"] == ["esp32"]

            groups = reply["groups"]
            assert groups["R"]["total"] == 2
            assert groups["M"]["total"] == 2
            assert groups["P"]["total"] == 2
            assert groups["E"]["total"] == 1

            # Title match beats body-only match
            r_ids = [item["doc_id"] for item in groups["R"]["items"]]
            assert r_ids == ["R-001", "R-002"]
            assert groups["R"]["items"][0]["score"] > groups["R"]["items"][1]["score"] > 0

            # Open team post gets 1.0 factor; closed gets 0.5 factor
            p_items = groups["P"]["items"]
            assert [i["doc_id"] for i in p_items] == ["P-001", "P-002"]
            assert pytest.approx(p_items[0]["score"] * 0.5, rel=1e-4) == p_items[1]["score"]

            # Pre-filter DF invariant: filtering by college='KLE' removes M-002
            # but keeps M-001's exact BM25F score unchanged.
            unfiltered_m1_score = next(
                i["score"] for i in groups["M"]["items"] if i["doc_id"] == "M-001"
            )
            filtered = handle_search(
                snapshot,
                {
                    "type": "search",
                    "request_id": "int-2",
                    "q": "esp32",
                    "filters": {"college": "KLE", "price_max": 500},
                    "top_k": 5,
                },
                ranking_conn,
            )
            assert filtered["status"] == "ok"
            assert [i["doc_id"] for i in filtered["groups"]["M"]["items"]] == ["M-001"]
            assert filtered["groups"]["M"]["items"][0]["score"] == unfiltered_m1_score
        finally:
            ranking_conn.close()
            snapshot.close()


# ---------------------------------------------------------------------------
# 2. Multi-process IPC search + hot reload (real P4 + P5 subprocesses)
# ---------------------------------------------------------------------------

class TestMultiProcessSearchAndReload:
    def test_live_p4_p5_search_and_hot_reload(self, tmp_path, p5_server):
        rank_addr, authkey = p5_server
        index_dir = tmp_path / "index"
        _create_index_with_segments(index_dir, [[
            {
                "doc_id": "R-010",
                "title": "Operating Systems Notes",
                "tags": "os, pipes",
                "body": "IPC pipes and process scheduling.",
                "facets": {"college": "KLE", "sem": 4},
            }
        ]])

        p4_proc, search_addr = _start_p4_process(rank_addr, authkey, index_dir)

        try:
            client_conn = ipc.open_client(search_addr, authkey, timeout=5.0)
            try:
                res1 = ipc.request(
                    client_conn,
                    {"type": "search", "request_id": "mp-1", "q": "zephyr", "top_k": 5},
                    timeout=3.0,
                )
                assert res1["status"] == "ok"
                assert res1["groups"]["R"]["total"] == 0

                # Add segment 2 with a new document and trigger reload
                _write_segment(index_dir / "segments" / "seg_000002", [{
                    "doc_id": "R-011",
                    "title": "Zephyr RTOS Lab Guide",
                    "tags": "zephyr, rtos",
                    "body": "Threads and semaphores in Zephyr.",
                    "facets": {"college": "KLE", "sem": 6},
                }])
                _write_manifest(index_dir, {
                    "version": 2,
                    "segments": ["segments/seg_000001", "segments/seg_000002"],
                    "last_wal_seq": 0,
                })

                reload_reply = ipc.request(
                    client_conn,
                    {"type": "reload", "manifest_version": 2},
                    timeout=3.0,
                )
                assert reload_reply["type"] == "reloaded"
                assert reload_reply["manifest_version"] == 2
                assert reload_reply["docs"] == 2

                res2 = ipc.request(
                    client_conn,
                    {"type": "search", "request_id": "mp-2", "q": "zephyr", "top_k": 5},
                    timeout=3.0,
                )
                assert res2["status"] == "ok"
                assert [i["doc_id"] for i in res2["groups"]["R"]["items"]] == ["R-011"]
            finally:
                client_conn.close()
        finally:
            _stop_ipc_server(search_addr, authkey, p4_proc)


# ---------------------------------------------------------------------------
# 3. Full 4-engine ingest-to-search pipeline (DB -> Worker -> Indexer -> Web)
# ---------------------------------------------------------------------------

class TestIngestToSearchPipeline:
    def test_db_extract_index_search_update_and_delete(self, tmp_path, monkeypatch, p5_server):
        root_dir = tmp_path / "app_root"
        storage_dir = root_dir / "data" / "storage"
        spool_dir = root_dir / "data" / "spool"
        index_dir = root_dir / "data" / "index"
        db_path = root_dir / "data" / "campus.db"

        storage_dir.mkdir(parents=True)
        spool_dir.mkdir(parents=True)
        (index_dir / "segments").mkdir(parents=True)

        # Create real DOCX and PPTX files to test real text extraction
        docx_path = storage_dir / "lora_notes.docx"
        doc = python_docx.Document()
        doc.add_paragraph("Long range LoRaWAN telemetry using SX1278 and ESP32.")
        doc.save(str(docx_path))

        pptx_path = storage_dir / "rtos_slides.pptx"
        prs = Presentation()
        slide = prs.slides.add_slide(prs.slide_layouts[1])
        slide.shapes.title.text = "FreeRTOS Scheduling"
        slide.placeholders[1].text = "Preemptive tasks and LoRaWAN sensor queues."
        prs.save(str(pptx_path))

        conn = _init_temp_db(db_path)
        monkeypatch.setattr(datavault_db, "DB_PATH", db_path)

        # Insert one item per category using real DataVault repos (creates index_jobs)
        r_docx = resources_repo.create(
            conn,
            uploader_id=1,
            title="Wireless Sensor Notes",
            description="Lecture notes",
            resource_type="notes",
            course_code="CS502",
            subject="IoT",
            semester=5,
            department="CSE",
            college_id=1,
            tags="wireless, telemetry",
            file_path="data/storage/lora_notes.docx",
            original_name="lora_notes.docx",
            size_bytes=docx_path.stat().st_size,
            sha256="a" * 64,
        )
        r_pptx = resources_repo.create(
            conn,
            uploader_id=1,
            title="RTOS Deck",
            description="Slides",
            resource_type="ppt",
            course_code="CS503",
            subject="RTOS",
            semester=5,
            department="CSE",
            college_id=1,
            tags="rtos",
            file_path="data/storage/rtos_slides.pptx",
            original_name="rtos_slides.pptx",
            size_bytes=pptx_path.stat().st_size,
            sha256="b" * 64,
        )
        listing = listings_repo.create(
            conn,
            seller_id=1,
            title="SX1278 LoRaWAN Module",
            description="433MHz transceiver module",
            category="module",
            condition="like_new",
            listing_type="sell",
            price_inr=650,
            college_id=1,
            tags="lorawan, esp32",
            contact_method="email",
            contact_value="aryan@kle.edu",
        )
        team_post = teams_repo.create_post(
            conn,
            owner_id=1,
            title="LoRaWAN Campus Weather Mesh",
            description="Building low-power nodes",
            post_type="project",
            college_id=1,
            team_size=3,
            tags="lorawan, embedded",
            roles=[{"role_name": "Firmware Dev", "skills": "C, ESP32", "slots": 2}],
        )
        draft_ev = events_repo.create(
            conn,
            admin_id=3,
            post_type="workshop",
            title="LoRaWAN Field Workshop",
            body="Hands-on antenna and gateway lab",
            event_date="2026-12-01",
            link="https://kle.edu/events/lorawan",
            tags="lorawan, workshop",
        )
        event = events_repo.publish(conn, draft_ev["id"])

        # Run worker + indexer to produce WAL, segment 1, MANIFEST.json, and DB status
        state = IndexerState(
            index_dir=index_dir,
            spool_dir=spool_dir,
            root_dir=root_dir,
            db_path=db_path,
        )
        job_ids_1 = _run_worker_and_indexer(conn, state, root_dir, spool_dir)
        assert len(job_ids_1) == 5

        for jid in job_ids_1:
            assert jobs_repo.get(conn, jid)["status"] == "indexed"

        # Start real P4 subprocess against index_dir (connected to P5) and query via WebVerse API
        rank_addr, authkey = p5_server
        p4_proc, search_addr = _start_p4_process(rank_addr, authkey, index_dir)
        p4_client = ipc.open_client(search_addr, authkey, timeout=5.0)
        client = TestClient(app, raise_server_exceptions=True)

        try:
            with patch("webverse.routers.search._get_search_conn", return_value=p4_client), \
                 patch("webverse.routers.search._invalidate_search_conn"):

                # Note: "lorawan" ONLY appears inside the extracted DOCX/PPTX bodies
                # for R-001 and R-002 (not in their titles/tags), proving text extraction!
                resp = client.get("/api/search?q=lorawan")
                assert resp.status_code == 200
                body = resp.json()
                assert body["normalized_terms"] == ["lorawan"]

                r_ids = {i["doc_id"] for i in body["groups"]["resources"]["items"]}
                assert r_ids == {f"R-{r_docx['id']:03d}", f"R-{r_pptx['id']:03d}"}
                assert body["groups"]["marketplace"]["items"][0]["doc_id"] == f"M-{listing['id']:03d}"
                assert body["groups"]["marketplace"]["items"][0]["price_inr"] == 650
                assert body["groups"]["projects"]["items"][0]["doc_id"] == f"P-{team_post['id']:03d}"
                assert body["groups"]["events"]["items"][0]["doc_id"] == f"E-{event['id']:03d}"

                # Update listing price and mark event unpublished -> verify segment 2 shadows/tombstones
                listings_repo.update(conn, listing["id"], price_inr=500)
                events_repo.unpublish(conn, event["id"])

                job_ids_2 = _run_worker_and_indexer(conn, state, root_dir, spool_dir)
                assert len(job_ids_2) == 2

                reload_reply = ipc.request(
                    p4_client,
                    {"type": "reload", "manifest_version": state.manifest["version"]},
                    timeout=3.0,
                )
                assert reload_reply["type"] == "reloaded"

                resp_after_update = client.get("/api/search?q=lorawan")
                assert resp_after_update.status_code == 200
                updated_body = resp_after_update.json()

                # Listing still present with updated DB price; unpublished event gone
                assert updated_body["groups"]["marketplace"]["total"] == 1
                assert updated_body["groups"]["marketplace"]["items"][0]["price_inr"] == 500
                assert updated_body["groups"]["events"]["total"] == 0

                # Mark listing sold -> tombstone removes it completely from search
                listings_repo.mark_sold(conn, listing["id"])
                _run_worker_and_indexer(conn, state, root_dir, spool_dir)
                ipc.request(
                    p4_client,
                    {"type": "reload", "manifest_version": state.manifest["version"]},
                    timeout=3.0,
                )

                resp_after_sold = client.get("/api/search?q=lorawan")
                assert resp_after_sold.status_code == 200
                assert resp_after_sold.json()["groups"]["marketplace"]["total"] == 0
        finally:
            p4_client.close()
            conn.close()
            _stop_ipc_server(search_addr, authkey, p4_proc)


# ---------------------------------------------------------------------------
# 4. Concurrent persistent client + non-blocking P3 reload & idle poll
# ---------------------------------------------------------------------------

def _real_p4_process(
    rank_addr: tuple[str, int],
    index_dir_str: str,
    addr_conn,
) -> None:
    """Spawn production search_service.search_main with isolated addresses."""
    from processcore import heartbeat as hb_mod
    from processcore.search_service import search_main

    hb = hb_mod.Heartbeats()
    search_main(
        hb,
        hb_mod.SLOT_SEARCH,
        pathlib.Path(index_dir_str),
        listen_address=("127.0.0.1", 0),
        rank_address=rank_addr,
        addr_conn=addr_conn,
    )


class TestProductionSearchServiceReloadConcurrency:
    def test_reload_succeeds_while_p1_holds_persistent_connection(self, tmp_path):
        """
        Regression test: while P1 holds a persistent IPC connection open to
        production search_service.search_main, a second client sending 'reload'
        must not block.
        """
        import config

        index_dir = tmp_path / "live_reload_idx"
        _create_index_with_segments(index_dir, [[{
            "doc_id": "R-001",
            "title": "Operating Systems Notes",
            "tags": "os",
            "body": "Initial doc.",
            "facets": {"college": "KLE"},
        }]])

        cfg_authkey = ipc.make_authkey(config.IPC_SECRET)
        r_recv, r_send = multiprocessing.Pipe(duplex=False)
        p5_proc = multiprocessing.Process(
            target=_p5_ranking_server,
            args=(cfg_authkey, r_send),
            daemon=True,
        )
        p5_proc.start()
        r_send.close()
        assert r_recv.poll(5.0)
        cfg_rank_addr = r_recv.recv()
        r_recv.close()

        s_recv, s_send = multiprocessing.Pipe(duplex=False)
        p4_proc = multiprocessing.Process(
            target=_real_p4_process,
            args=(cfg_rank_addr, str(index_dir), s_send),
            daemon=True,
        )
        p4_proc.start()
        s_send.close()
        assert s_recv.poll(5.0), "Production search_main did not become ready"
        search_addr = s_recv.recv()
        s_recv.close()

        persistent_p1 = ipc.open_client(search_addr, cfg_authkey, timeout=5.0)
        try:
            r1 = ipc.request(
                persistent_p1,
                {"type": "search", "request_id": "c-1", "q": "zephyr", "top_k": 5},
                timeout=3.0,
            )
            assert r1["groups"]["R"]["total"] == 0

            # Write seg 2 and reload from a SECOND connection while persistent_p1 stays open
            _write_segment(index_dir / "segments" / "seg_000002", [{
                "doc_id": "R-002",
                "title": "Zephyr RTOS Lab",
                "tags": "zephyr",
                "body": "Real time kernel.",
                "facets": {"college": "KLE"},
            }])
            _write_manifest(index_dir, {
                "version": 2,
                "segments": ["segments/seg_000001", "segments/seg_000002"],
                "last_wal_seq": 0,
            })

            reload_conn = ipc.open_client(search_addr, cfg_authkey, timeout=2.0)
            try:
                rel = ipc.request(reload_conn, {"type": "reload", "manifest_version": 2}, timeout=2.0)
                assert rel["type"] == "reloaded"
                assert rel["manifest_version"] == 2
                assert rel["docs"] == 2
            finally:
                reload_conn.close()

            r2 = ipc.request(
                persistent_p1,
                {"type": "search", "request_id": "c-2", "q": "zephyr", "top_k": 5},
                timeout=3.0,
            )
            assert [i["doc_id"] for i in r2["groups"]["R"]["items"]] == ["R-002"]
        finally:
            persistent_p1.close()
            _stop_ipc_server(search_addr, cfg_authkey, p4_proc)
            _stop_ipc_server(cfg_rank_addr, cfg_authkey, p5_proc)
