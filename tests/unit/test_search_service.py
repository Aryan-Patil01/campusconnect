"""
tests/unit/test_search_service.py
----------------------------------
Unit tests for processcore/search_service.py.

All tests are filesystem-only — no subprocesses, no live IPC, no DB.
ranking_conn=None is passed to handle_search() so results come back with
status="partial"; this lets us test candidate gathering and filtering
independently of the ranking process.

Covered:
  TestLoadSnapshotEmpty    — cold start with no segments
  TestLoadSnapshotSingle   — one real segment, correct latest/stats/terms
  TestLoadSnapshotMultiple — two segments, newest-wins overwrite
  TestPassesFilters        — all four MVP filter combinations
  TestGatherCandidates     — postings collected, newest-wins applied
  TestComputeDf            — df counts across whole collection
  TestHandleSearch         — end-to-end query, empty query, filter pruning
  TestHandleSearchReload   — snapshot swap preserves correctness
"""

import json
import pathlib

import pytest

from docmind.index.segment import SegmentWriter
from processcore.indexer_process import _write_manifest
from processcore.search_service import (
    DocRecord,
    IndexSnapshot,
    load_snapshot,
    handle_search,
    _passes_filters,
    _gather_candidates,
    _compute_df,
)


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------

def _write_segment(seg_path: pathlib.Path, docs: list[dict]) -> None:
    """Write a SegmentWriter segment from a list of add_document kwarg dicts."""
    writer = SegmentWriter(seg_path)
    for d in docs:
        writer.add_document(**d)
    writer.flush()


def _setup_index(tmp_path: pathlib.Path, segments: list[list[dict]]) -> pathlib.Path:
    """
    Create a minimal index directory with the given segments.

    segments: list of doc-lists, one per segment (oldest first).
    Returns index_dir.
    """
    index_dir   = tmp_path / "index"
    segments_dir = index_dir / "segments"
    segments_dir.mkdir(parents=True)

    seg_names = []
    for i, docs in enumerate(segments, start=1):
        name = f"seg_{i:06d}"
        _write_segment(segments_dir / name, docs)
        seg_names.append(f"segments/{name}")

    _write_manifest(index_dir, {
        "version":      len(segments),
        "segments":     seg_names,
        "last_wal_seq": 0,
    })
    return index_dir


# ---------------------------------------------------------------------------
# Sample documents
# ---------------------------------------------------------------------------

_DOCS_SEG1 = [
    {
        "doc_id":       "R-012",
        "title_tokens": ["esp32", "lab", "manual"],
        "tags_tokens":  ["esp32", "iot"],
        "body_tokens":  ["esp32"] * 14,
        "facets":       {"college": "SIT", "sem": 6},
    },
    {
        "doc_id":       "M-007",
        "title_tokens": ["esp32", "devkit"],
        "tags_tokens":  ["esp32", "microcontroller"],
        "body_tokens":  ["esp32", "esp32"],
        "facets":       {"college": "SIT", "price_inr": 450, "state": "active"},
    },
    {
        "doc_id":       "P-014",
        "title_tokens": ["smart", "attendance", "esp32"],
        "tags_tokens":  ["esp32", "opencv"],
        "body_tokens":  ["esp32"] * 4,
        "facets":       {"college": "SIT", "state": "open"},
    },
    {
        "doc_id":       "E-005",
        "title_tokens": ["iot", "workshop"],
        "tags_tokens":  ["esp32", "workshop"],
        "body_tokens":  ["esp32", "workshop"],
        "facets":       {"college": "LCE"},
    },
]

# A second segment that overwrites R-012 and adds a tombstone for M-007
_DOCS_SEG2 = [
    {
        "doc_id":       "R-012",
        "title_tokens": ["esp32", "updated", "guide"],
        "tags_tokens":  ["esp32"],
        "body_tokens":  ["esp32"] * 5,
        "facets":       {"college": "SIT", "sem": 6},
    },
    {
        "doc_id":       "M-007",
        "title_tokens": [],
        "tags_tokens":  [],
        "body_tokens":  [],
        "facets":       {},
        "deleted":      True,   # tombstone
    },
]


# ---------------------------------------------------------------------------
# TestLoadSnapshotEmpty
# ---------------------------------------------------------------------------

class TestLoadSnapshotEmpty:
    def test_empty_index_returns_empty_snapshot(self, tmp_path):
        index_dir = tmp_path / "index"
        index_dir.mkdir()
        (index_dir / "segments").mkdir()
        snap = load_snapshot(index_dir)
        assert snap.doc_count() == 0
        assert snap.version == 0
        assert snap.stats == {}

    def test_missing_manifest_is_cold_start(self, tmp_path):
        index_dir = tmp_path / "index"
        index_dir.mkdir()
        (index_dir / "segments").mkdir()
        snap = load_snapshot(index_dir)
        assert snap.version == 0


# ---------------------------------------------------------------------------
# TestLoadSnapshotSingle
# ---------------------------------------------------------------------------

class TestLoadSnapshotSingle:
    @pytest.fixture(scope="class")
    def snapshot(self, tmp_path_factory):
        tmp = tmp_path_factory.mktemp("snap1")
        index_dir = _setup_index(tmp, [_DOCS_SEG1])
        return load_snapshot(index_dir)

    def test_doc_count(self, snapshot):
        assert snapshot.doc_count() == 4

    def test_all_doc_ids_present(self, snapshot):
        ids = set(snapshot.latest.keys())
        assert {"R-012", "M-007", "P-014", "E-005"} == ids

    def test_no_tombstones(self, snapshot):
        assert all(not r.deleted for r in snapshot.latest.values())

    def test_stats_resource_category(self, snapshot):
        assert "R" in snapshot.stats
        assert snapshot.stats["R"]["N"] == 1

    def test_stats_marketplace_category(self, snapshot):
        assert snapshot.stats["M"]["N"] == 1

    def test_version_matches_manifest(self, snapshot):
        assert snapshot.version == 1

    def test_term_count_positive(self, snapshot):
        assert snapshot.term_count > 0

    def test_readers_opened(self, snapshot):
        assert len([r for r in snapshot.readers if r is not None]) == 1

    def test_facets_stored(self, snapshot):
        rec = snapshot.latest["R-012"]
        assert rec.facets["college"] == "SIT"
        assert rec.facets["sem"] == 6

    def test_length_stored(self, snapshot):
        rec = snapshot.latest["R-012"]
        # title(3) + tags(2) + body(14) = 19 tokens
        assert rec.length == 3 + 2 + 14


# ---------------------------------------------------------------------------
# TestLoadSnapshotMultiple — newest segment wins
# ---------------------------------------------------------------------------

class TestLoadSnapshotMultiple:
    @pytest.fixture(scope="class")
    def snapshot(self, tmp_path_factory):
        tmp = tmp_path_factory.mktemp("snap2")
        index_dir = _setup_index(tmp, [_DOCS_SEG1, _DOCS_SEG2])
        return load_snapshot(index_dir)

    def test_r012_comes_from_seg2(self, snapshot):
        """R-012 was overwritten in seg2; its seg_idx should be 1 (seg2)."""
        rec = snapshot.latest["R-012"]
        assert rec.seg_idx == 1

    def test_m007_is_tombstoned(self, snapshot):
        """M-007 has a tombstone in seg2; doc_count excludes it."""
        rec = snapshot.latest["M-007"]
        assert rec.deleted is True

    def test_doc_count_excludes_tombstone(self, snapshot):
        # 4 from seg1, R-012 overwritten by seg2, M-007 tombstoned
        # Live: R-012(seg2), P-014(seg1), E-005(seg1) = 3
        assert snapshot.doc_count() == 3

    def test_stats_exclude_tombstone(self, snapshot):
        # M category: M-007 tombstoned → N should be 0 or key absent
        m_stats = snapshot.stats.get("M", {})
        assert m_stats.get("N", 0) == 0

    def test_r012_length_from_newer_segment(self, snapshot):
        rec = snapshot.latest["R-012"]
        # Updated guide: title(3) + tags(1) + body(5) = 9
        assert rec.length == 3 + 1 + 5


# ---------------------------------------------------------------------------
# TestPassesFilters
# ---------------------------------------------------------------------------

class TestPassesFilters:
    def _rec(self, doc_id="R-001", facets=None):
        return DocRecord(
            doc_id=doc_id, seg_idx=0, ordinal=0,
            length=10, facets=facets or {}, deleted=False,
        )

    def test_no_filters_passes_all(self):
        assert _passes_filters(self._rec(), {}) is True

    def test_category_filter_match(self):
        assert _passes_filters(self._rec("R-001"), {"category": "R"}) is True

    def test_category_filter_human_name(self):
        assert _passes_filters(self._rec("R-001"), {"category": "resources"}) is True

    def test_category_filter_no_match(self):
        assert _passes_filters(self._rec("R-001"), {"category": "M"}) is False

    def test_category_filter_none_passes(self):
        assert _passes_filters(self._rec("R-001"), {"category": None}) is True

    def test_college_filter_match(self):
        rec = self._rec(facets={"college": "SIT"})
        assert _passes_filters(rec, {"college": "SIT"}) is True

    def test_college_filter_case_insensitive(self):
        rec = self._rec(facets={"college": "SIT"})
        assert _passes_filters(rec, {"college": "sit"}) is True

    def test_college_filter_no_match(self):
        rec = self._rec(facets={"college": "LCE"})
        assert _passes_filters(rec, {"college": "SIT"}) is False

    def test_semester_filter_match(self):
        rec = self._rec(facets={"sem": 6})
        assert _passes_filters(rec, {"semester": 6}) is True

    def test_semester_filter_no_match(self):
        rec = self._rec(facets={"sem": 5})
        assert _passes_filters(rec, {"semester": 6}) is False

    def test_semester_filter_missing_facet_fails(self):
        rec = self._rec(facets={})
        assert _passes_filters(rec, {"semester": 6}) is False

    def test_price_max_filter_pass(self):
        rec = self._rec("M-001", facets={"price_inr": 400})
        assert _passes_filters(rec, {"price_max": 500}) is True

    def test_price_max_filter_exact(self):
        rec = self._rec("M-001", facets={"price_inr": 500})
        assert _passes_filters(rec, {"price_max": 500}) is True

    def test_price_max_filter_exceed(self):
        rec = self._rec("M-001", facets={"price_inr": 600})
        assert _passes_filters(rec, {"price_max": 500}) is False

    def test_price_max_none_passes(self):
        rec = self._rec("M-001", facets={"price_inr": 9999})
        assert _passes_filters(rec, {"price_max": None}) is True

    def test_combined_filters(self):
        rec = self._rec("R-001", facets={"college": "SIT", "sem": 6})
        assert _passes_filters(rec, {"category": "R", "college": "SIT",
                                     "semester": 6}) is True

    def test_combined_one_fails(self):
        rec = self._rec("R-001", facets={"college": "SIT", "sem": 5})
        assert _passes_filters(rec, {"category": "R", "college": "SIT",
                                     "semester": 6}) is False


# ---------------------------------------------------------------------------
# TestGatherCandidates
# ---------------------------------------------------------------------------

class TestGatherCandidates:
    @pytest.fixture(scope="class")
    def snapshot(self, tmp_path_factory):
        tmp = tmp_path_factory.mktemp("gather")
        index_dir = _setup_index(tmp, [_DOCS_SEG1])
        return load_snapshot(index_dir)

    def test_esp32_finds_all_four_docs(self, snapshot):
        cands = _gather_candidates(snapshot, ["esp32"], {})
        assert set(cands.keys()) == {"R-012", "M-007", "P-014", "E-005"}

    def test_tf_structure(self, snapshot):
        cands = _gather_candidates(snapshot, ["esp32"], {})
        assert "esp32" in cands["R-012"]["tf"]
        tf = cands["R-012"]["tf"]["esp32"]
        assert len(tf) == 3          # [tf_title, tf_tags, tf_body]
        assert tf[0] >= 1            # at least one title hit

    def test_category_filter_limits_results(self, snapshot):
        cands = _gather_candidates(snapshot, ["esp32"], {"category": "R"})
        assert set(cands.keys()) == {"R-012"}

    def test_college_filter(self, snapshot):
        cands = _gather_candidates(snapshot, ["esp32"], {"college": "LCE"})
        assert set(cands.keys()) == {"E-005"}

    def test_unknown_term_returns_empty(self, snapshot):
        cands = _gather_candidates(snapshot, ["xyzzy_absent_term"], {})
        assert cands == {}

    def test_tombstone_excluded(self, tmp_path_factory):
        """M-007 tombstoned in seg2 must not appear in candidates."""
        tmp = tmp_path_factory.mktemp("tomb")
        index_dir = _setup_index(tmp, [_DOCS_SEG1, _DOCS_SEG2])
        snap = load_snapshot(index_dir)
        cands = _gather_candidates(snap, ["esp32"], {})
        assert "M-007" not in cands
        snap.close()

    def test_newest_wins_segment_skipped(self, tmp_path_factory):
        """R-012 from seg1 must be skipped; only seg2's copy should appear."""
        tmp = tmp_path_factory.mktemp("nwin")
        index_dir = _setup_index(tmp, [_DOCS_SEG1, _DOCS_SEG2])
        snap = load_snapshot(index_dir)
        cands = _gather_candidates(snap, ["esp32"], {})
        assert "R-012" in cands
        rec = snap.latest["R-012"]
        assert rec.seg_idx == 1   # seg2 owns it
        snap.close()


# ---------------------------------------------------------------------------
# TestComputeDf
# ---------------------------------------------------------------------------

class TestComputeDf:
    @pytest.fixture(scope="class")
    def snapshot(self, tmp_path_factory):
        tmp = tmp_path_factory.mktemp("df")
        index_dir = _setup_index(tmp, [_DOCS_SEG1])
        return load_snapshot(index_dir)

    def test_esp32_df_resource(self, snapshot):
        cands = _gather_candidates(snapshot, ["esp32"], {})
        df = _compute_df(snapshot, ["esp32"], cands)
        # esp32 appears in R-012 (R), M-007 (M), P-014 (P), E-005 (E)
        assert df.get("R", {}).get("esp32", 0) == 1
        assert df.get("M", {}).get("esp32", 0) == 1

    def test_df_ignores_filters(self, snapshot):
        """df is computed before filters — so college filter doesn't reduce df."""
        # Filter to only LCE (E-005), but df for "esp32" in R should still be 1
        cands_filtered = _gather_candidates(snapshot, ["esp32"], {"college": "LCE"})
        df = _compute_df(snapshot, ["esp32"], cands_filtered)
        # Even though only E-005 is in candidates, df should still cover all categories
        assert df.get("R", {}).get("esp32", 0) == 1

    def test_missing_term_gives_zero(self, snapshot):
        df = _compute_df(snapshot, ["xyzzy_absent"], {})
        assert df == {}


# ---------------------------------------------------------------------------
# TestHandleSearch
# ---------------------------------------------------------------------------

class TestHandleSearch:
    @pytest.fixture(scope="class")
    def snapshot(self, tmp_path_factory):
        tmp = tmp_path_factory.mktemp("hs")
        index_dir = _setup_index(tmp, [_DOCS_SEG1])
        return load_snapshot(index_dir)

    def test_reply_shape(self, snapshot):
        reply = handle_search(snapshot,
                              {"type": "search", "request_id": "t1",
                               "q": "esp32", "filters": {}, "top_k": 5},
                              None)
        assert "request_id" in reply
        assert "status"     in reply
        assert "terms"      in reply
        assert "took_ms"    in reply
        assert "groups"     in reply

    def test_terms_normalised(self, snapshot):
        reply = handle_search(snapshot,
                              {"type": "search", "request_id": "t2",
                               "q": "ESP32", "filters": {}, "top_k": 5},
                              None)
        assert reply["terms"] == ["esp32"]

    def test_all_four_groups_present(self, snapshot):
        reply = handle_search(snapshot,
                              {"type": "search", "request_id": "t3",
                               "q": "esp32", "filters": {}, "top_k": 5},
                              None)
        for cat in ("R", "M", "P", "E"):
            assert cat in reply["groups"]

    def test_results_found_for_esp32(self, snapshot):
        reply = handle_search(snapshot,
                              {"type": "search", "request_id": "t4",
                               "q": "esp32", "filters": {}, "top_k": 5},
                              None)
        # At least the R group should have a result
        assert reply["groups"]["R"]["total"] >= 1

    def test_empty_query_returns_ok_with_zeros(self, snapshot):
        reply = handle_search(snapshot,
                              {"type": "search", "request_id": "t5",
                               "q": "", "filters": {}, "top_k": 5},
                              None)
        assert reply["status"] == "ok"
        assert reply["terms"] == []
        for cat in ("R", "M", "P", "E"):
            assert reply["groups"][cat]["total"] == 0

    def test_unknown_term_returns_zero_results(self, snapshot):
        reply = handle_search(snapshot,
                              {"type": "search", "request_id": "t6",
                               "q": "xyzzy_absent_term", "filters": {}, "top_k": 5},
                              None)
        for cat in ("R", "M", "P", "E"):
            assert reply["groups"][cat]["total"] == 0

    def test_category_filter(self, snapshot):
        reply = handle_search(snapshot,
                              {"type": "search", "request_id": "t7",
                               "q": "esp32",
                               "filters": {"category": "R"}, "top_k": 5},
                              None)
        assert reply["groups"]["R"]["total"] >= 1
        assert reply["groups"]["M"]["total"] == 0
        assert reply["groups"]["P"]["total"] == 0
        assert reply["groups"]["E"]["total"] == 0

    def test_college_filter(self, snapshot):
        reply = handle_search(snapshot,
                              {"type": "search", "request_id": "t8",
                               "q": "esp32",
                               "filters": {"college": "LCE"}, "top_k": 5},
                              None)
        # Only E-005 is from LCE
        assert reply["groups"]["E"]["total"] == 1
        assert reply["groups"]["R"]["total"] == 0

    def test_no_ranking_conn_gives_partial_status(self, snapshot):
        reply = handle_search(snapshot,
                              {"type": "search", "request_id": "t9",
                               "q": "esp32", "filters": {}, "top_k": 5},
                              None)
        assert reply["status"] == "partial"

    def test_request_id_echoed(self, snapshot):
        reply = handle_search(snapshot,
                              {"type": "search", "request_id": "myid-42",
                               "q": "esp32", "filters": {}, "top_k": 5},
                              None)
        assert reply["request_id"] == "myid-42"

    def test_took_ms_is_non_negative(self, snapshot):
        reply = handle_search(snapshot,
                              {"type": "search", "request_id": "t10",
                               "q": "esp32", "filters": {}, "top_k": 5},
                              None)
        assert reply["took_ms"] >= 0

    def test_hyphenated_query_normalised(self, snapshot):
        """ESP-32 should normalise to esp32 and find the same results."""
        r1 = handle_search(snapshot,
                           {"type": "search", "request_id": "tn1",
                            "q": "esp32", "filters": {}, "top_k": 5},
                           None)
        r2 = handle_search(snapshot,
                           {"type": "search", "request_id": "tn2",
                            "q": "ESP-32", "filters": {}, "top_k": 5},
                           None)
        assert r1["terms"] == r2["terms"]
        assert r1["groups"]["R"]["total"] == r2["groups"]["R"]["total"]
