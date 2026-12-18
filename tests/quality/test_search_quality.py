"""
tests/quality/test_search_quality.py
------------------------------------
Search quality and ranking tests matching docs/design.md §18.1 (Q1–Q5):

  - Q1: 20 curated queries evaluated against a deterministic labeled campus
        corpus measuring Precision@5, Recall@10, and Mean Reciprocal Rank (MRR).
  - Q2: Tokenization/query parity across case and hyphens ("ESP32", "esp32",
        "esp-32").
  - Q3: Tombstoned sold listings and unpublished events never appear in results.
  - Q4: Closed team posts rank strictly below open team posts (0.5x decay).
  - Q5: Title-field matches outrank body-only matches.
"""

from __future__ import annotations

import pathlib

import pytest

from docmind.index.segment import SegmentWriter
from docmind.tokenizer import tokenize
from processcore.indexer_process import _write_manifest
from processcore.ranking_service import handle_rank
from processcore.search_service import handle_search, load_snapshot


class _InProcessRankConn:
    """Adapter speaking ipc send_bytes/poll/recv_bytes against handle_rank()."""

    def __init__(self) -> None:
        self._last_reply: bytes = b""

    def send_bytes(self, raw: bytes) -> None:
        import json
        msg = json.loads(raw.decode())
        reply = handle_rank(msg)
        self._last_reply = json.dumps(reply).encode()

    def poll(self, timeout: float = 0.0) -> bool:
        return bool(self._last_reply)

    def recv_bytes(self) -> bytes:
        data = self._last_reply
        self._last_reply = b""
        return data

    def close(self) -> None:
        pass


_CORPUS = [
    ("R-001", "ESP32 Getting Started Lab Manual", "esp32, iot, kle", "Wi-Fi GPIO setup on ESP32 DevKit."),
    ("R-002", "FreeRTOS Scheduling Slides", "freertos, rtos, embedded", "Preemptive scheduling, mutexes, semaphores."),
    ("R-003", "LoRaWAN Field Telemetry Notes", "lorawan, sx1278, iot", "Long range LoRaWAN nodes with ESP32."),
    ("R-004", "DBMS ACID & Normalization Guide", "dbms, acid, 3nf, sqlite", "Third normal form, BCNF, SQLite WAL mode."),
    ("R-005", "Operating Systems Process & IPC Manual", "os, ipc, pipes, heartbeat", "Process lifecycle, shared memory, pipes."),
    ("R-006", "Inverted Index & BM25F Notes", "dsa, inverted-index, bm25", "Postings compression, segment merge, BM25F."),
    ("R-007", "Python FastAPI Backend Tutorial", "python, fastapi, rest", "Routing, Jinja2 templates, Starlette sessions."),
    ("R-008", "OpenCV Edge Vision Guide", "opencv, python, vision", "Camera calibration and object detection."),
    ("R-009", "Computer Networks Subnetting Sheet", "cn, tcp, subnetting, cidr", "IPv4 subnetting, CIDR masks, routing tables."),
    ("R-010", "Raspberry Pi Pico MicroPython Notes", "micropython, pico, rp2040", "GPIO PWM and I2C sensors on RP2040."),
    ("R-011", "Arduino Interrupts & Timers Notes", "arduino, timers, isr", "Hardware timer interrupts and debouncing."),
    ("R-012", "Digital Signal Processing FFT Notes", "dsp, fft, filters", "Discrete Fourier transform and FIR filters."),
    ("R-013", "Docker Containers Deployment Primer", "docker, containers, ci", "Dockerfile multi-stage builds and Compose."),
    ("R-014", "Kubernetes Services & Pods Overview", "kubernetes, k8s, orchestration", "Deployments, clusterIP services, readiness probes."),
    ("R-015", "MQTT Broker Architecture Notes", "mqtt, iot, pubsub", "Mosquitto QoS levels and retained topics."),
    ("M-001", "ESP32-WROOM DevKit + Breadboard", "esp32, devkit, kle", "Tested microcontroller with USB cable."),
    ("M-002", "Logic Analyzer 24MHz 8-Channel", "spi, i2c, uart, debug", "USB protocol debugger for PulseView."),
    ("M-003", "SX1278 LoRa 433MHz Transceiver Pair", "lorawan, lora, rf", "Two transceiver modules with antennas."),
    ("M-004", "Raspberry Pi Pico W Starter Kit", "pico, micropython, wifi", "Includes DHT22 sensor and jumper wires."),
    ("M-005", "Arduino Uno R3 Sensor Bundle", "arduino, ultrasonic, dht11", "Breadboard and jumper wires included."),
    ("P-001", "KLE Campus Search Engine Team", "python, fastapi, sqlite, search", "Multi-process search with WAL recovery.", {"state": "open"}),
    ("P-002", "LoRaWAN Flood Alert Mesh Team", "lorawan, esp32, iot", "River-level sensor mesh for Belagavi.", {"state": "open"}),
    ("P-003", "Smart Attendance OpenCV Project", "opencv, python, recognition", "Edge face detection dashboard.", {"state": "open"}),
    ("P-004", "OS IPC Visualizer Hackathon Team", "ipc, pipes, os", "Visualizing worker heartbeats.", {"state": "open"}),
    ("E-001", "SmartCampus IoT Hackathon 2026", "hackathon, esp32, iot", "36-hour connected hardware hackathon."),
    ("E-002", "DBMS & SQLite Internals Seminar", "dbms, sqlite, transactions", "Seminar on WAL and B-trees."),
]

# 20 Q1 labeled queries: (query, set_of_expected_relevant_doc_ids)
_Q1_RELEVANCE_SET: list[tuple[str, set[str]]] = [
    ("esp32", {"R-001", "R-003", "M-001", "P-002", "E-001"}),
    ("freertos", {"R-002"}),
    ("lorawan", {"R-003", "M-003", "P-002"}),
    ("dbms normalization", {"R-004", "E-002"}),
    ("sqlite wal", {"R-004", "P-001", "E-002"}),
    ("ipc pipes", {"R-005", "P-004"}),
    ("inverted index", {"R-006"}),
    ("fastapi python", {"R-007", "P-001"}),
    ("opencv vision", {"R-008", "P-003"}),
    ("subnetting cidr", {"R-009"}),
    ("micropython rp2040", {"R-010", "M-004"}),
    ("arduino timers", {"R-011", "M-005"}),
    ("fft filters", {"R-012"}),
    ("docker containers", {"R-013"}),
    ("kubernetes pods", {"R-014"}),
    ("mqtt broker", {"R-015"}),
    ("logic analyzer", {"M-002"}),
    ("esp32 devkit", {"R-001", "M-001"}),
    ("hackathon iot", {"E-001", "P-002"}),
    ("opencv attendance", {"P-003", "R-008"}),
]


def _build_corpus_snapshot(tmp_path: pathlib.Path, extra_segments: list[list[dict]] | None = None):
    index_dir = tmp_path / "quality_idx"
    seg_dir = index_dir / "segments"
    seg_dir.mkdir(parents=True)

    w1 = SegmentWriter(seg_dir / "seg_000001")
    for item in _CORPUS:
        doc_id, title, tags, body = item[:4]
        facets = item[4] if len(item) > 4 else {"college": "KLE"}
        w1.add_document(
            doc_id=doc_id,
            title_tokens=tokenize(title),
            tags_tokens=tokenize(tags),
            body_tokens=tokenize(body),
            facets=facets,
        )
    w1.flush()
    seg_names = ["segments/seg_000001"]

    for i, docs in enumerate(extra_segments or [], start=2):
        seg_name = f"segments/seg_{i:06d}"
        w = SegmentWriter(index_dir / seg_name)
        for d in docs:
            w.add_document(
                doc_id=d["doc_id"],
                title_tokens=tokenize(d.get("title", "")),
                tags_tokens=tokenize(d.get("tags", "")),
                body_tokens=tokenize(d.get("body", "")),
                facets=d.get("facets", {}),
                deleted=d.get("deleted", False),
            )
        w.flush()
        seg_names.append(seg_name)

    _write_manifest(index_dir, {
        "version": len(seg_names),
        "segments": seg_names,
        "last_wal_seq": 0,
    })
    return load_snapshot(index_dir)


def _ranked_doc_ids(reply: dict) -> list[str]:
    merged: list[tuple[float, str]] = []
    for cat in ("R", "M", "P", "E"):
        for it in reply["groups"][cat]["items"]:
            merged.append((it["score"], it["doc_id"]))
    merged.sort(key=lambda x: (-x[0], x[1]))
    return [doc_id for _, doc_id in merged]


class TestSearchQualityQ1ToQ5:
    def test_q1_20_query_precision_recall_and_mrr(self, tmp_path):
        snap = _build_corpus_snapshot(tmp_path)
        rank_conn = _InProcessRankConn()
        p5_scores: list[float] = []
        r10_scores: list[float] = []
        mrr_scores: list[float] = []

        try:
            for query, relevant in _Q1_RELEVANCE_SET:
                reply = handle_search(
                    snap,
                    {"type": "search", "request_id": "q1", "q": query, "top_k": 10},
                    rank_conn,
                )
                assert reply["status"] == "ok"
                ranked = _ranked_doc_ids(reply)

                top5 = ranked[:5]
                top10 = ranked[:10]
                hits_5 = sum(1 for d in top5 if d in relevant)
                hits_10 = sum(1 for d in top10 if d in relevant)

                # Precision@min(5, |returned|) rewards queries with 1-2 total hits honestly
                denom_p = min(5, max(len(top5), 1))
                p5_scores.append(hits_5 / denom_p if hits_5 else 0.0)
                r10_scores.append(hits_10 / len(relevant))

                rr = 0.0
                for idx, d in enumerate(ranked, start=1):
                    if d in relevant:
                        rr = 1.0 / idx
                        break
                mrr_scores.append(rr)
        finally:
            snap.close()

        mean_p5 = sum(p5_scores) / len(p5_scores)
        mean_r10 = sum(r10_scores) / len(r10_scores)
        mean_mrr = sum(mrr_scores) / len(mrr_scores)

        assert mean_p5 >= 0.80, f"Mean Precision@5 too low: {mean_p5:.3f}"
        assert mean_r10 >= 0.90, f"Mean Recall@10 too low: {mean_r10:.3f}"
        assert mean_mrr >= 0.85, f"MRR too low: {mean_mrr:.3f}"

    def test_q2_normalization_parity(self, tmp_path):
        snap = _build_corpus_snapshot(tmp_path)
        rank_conn = _InProcessRankConn()
        try:
            variants = ["ESP32", "esp32", "esp-32"]
            results = []
            for q in variants:
                rep = handle_search(
                    snap,
                    {"type": "search", "request_id": "q2", "q": q, "top_k": 10},
                    rank_conn,
                )
                results.append(rep["groups"])
            assert results[0] == results[1] == results[2]
        finally:
            snap.close()

    def test_q3_sold_listing_and_unpublished_event_excluded(self, tmp_path):
        tombstones = [[
            {"doc_id": "M-001", "deleted": True},
            {"doc_id": "E-001", "deleted": True},
        ]]
        snap = _build_corpus_snapshot(tmp_path, extra_segments=tombstones)
        rank_conn = _InProcessRankConn()
        try:
            rep = handle_search(
                snap,
                {"type": "search", "request_id": "q3", "q": "esp32", "top_k": 10},
                rank_conn,
            )
            m_ids = {i["doc_id"] for i in rep["groups"]["M"]["items"]}
            e_ids = {i["doc_id"] for i in rep["groups"]["E"]["items"]}
            assert "M-001" not in m_ids
            assert "E-001" not in e_ids
        finally:
            snap.close()

    def test_q4_closed_team_ranks_below_open_team(self, tmp_path):
        index_dir = tmp_path / "q4"
        seg_dir = index_dir / "segments"
        seg_dir.mkdir(parents=True)
        w = SegmentWriter(seg_dir / "seg_000001")
        w.add_document("P-010", ["esp32", "mesh"], ["iot"], ["sensor", "network"], {"state": "open"})
        w.add_document("P-011", ["esp32", "mesh"], ["iot"], ["sensor", "network"], {"state": "closed"})
        w.flush()
        _write_manifest(index_dir, {"version": 1, "segments": ["segments/seg_000001"], "last_wal_seq": 0})
        snap = load_snapshot(index_dir)
        rank_conn = _InProcessRankConn()
        try:
            rep = handle_search(
                snap,
                {"type": "search", "request_id": "q4", "q": "esp32", "top_k": 5},
                rank_conn,
            )
            items = rep["groups"]["P"]["items"]
            assert [i["doc_id"] for i in items] == ["P-010", "P-011"]
            assert pytest.approx(items[0]["score"] * 0.5, rel=1e-4) == items[1]["score"]
        finally:
            snap.close()

    def test_q5_title_match_outranks_body_only_match(self, tmp_path):
        index_dir = tmp_path / "q5"
        seg_dir = index_dir / "segments"
        seg_dir.mkdir(parents=True)
        w = SegmentWriter(seg_dir / "seg_000001")
        w.add_document("R-020", ["alpha", "notes"], [], ["generic", "content"], {})
        w.add_document("R-021", ["generic", "notes"], [], ["alpha", "content"], {})
        w.flush()
        _write_manifest(index_dir, {"version": 1, "segments": ["segments/seg_000001"], "last_wal_seq": 0})
        snap = load_snapshot(index_dir)
        rank_conn = _InProcessRankConn()
        try:
            rep = handle_search(
                snap,
                {"type": "search", "request_id": "q5", "q": "alpha", "top_k": 5},
                rank_conn,
            )
            items = rep["groups"]["R"]["items"]
            assert [i["doc_id"] for i in items] == ["R-020", "R-021"]
            assert items[0]["score"] > items[1]["score"]
        finally:
            snap.close()
