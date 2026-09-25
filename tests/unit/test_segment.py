"""
tests/unit/test_segment.py
--------------------------
Unit tests for docmind/index/segment.py (§12.3 U3).

Test plan
---------
TestRoundTrip        — Write 5 documents, read back, verify postings exactly
                       match.  Covers the core round-trip requirement.
TestFileFormat       — Assert the physical files exist, terms.jsonl is sorted,
                       postings.bin is a multiple of 10 bytes per record,
                       segment.meta.json is present and last-written.
TestPostingRecords   — Verify the exact struct encoding (<IHHH) can be
                       unpacked and matches SegmentReader results.
TestMetaStats        — Per-category N and total_len are computed correctly.
TestTombstone        — A deleted document does not appear in postings_for().
TestEdgeCases        — Unknown term, empty field lists, TF cap at 65535.
"""

import json
import pathlib
import struct
import tempfile

import pytest

from docmind.index.segment import SegmentWriter, SegmentReader, _POSTING_FMT, _POSTING_SIZE

# ---------------------------------------------------------------------------
# Shared fixture: write a 5-document segment and return its path
# ---------------------------------------------------------------------------

# Five fake documents:
#   R-012  — has "esp32" in title (1), tags (1), body (14); unique term "lab"
#   R-019  — has "esp32" in title (1), body (6);  unique term "tutorial"
#   M-007  — has "esp32" in title (1), tags (1), body (2)
#   P-014  — has "esp32" in title (1), tags (1), body (4); unique "opencv"
#   E-005  — no "esp32"; unique "workshop"
#
# "esp32" appears in 4 of the 5 docs, which covers the "repeated across 3+"
# requirement and gives us interesting cross-doc comparisons.

_DOCS = [
    {
        "doc_id":       "R-012",
        "title_tokens": ["esp32", "lab", "manual"],
        "tags_tokens":  ["esp32", "iot", "lab"],
        "body_tokens":  ["esp32"] * 14 + ["manual", "gpio"],
        "facets":       {"college": "SIT", "sem": 6},
    },
    {
        "doc_id":       "R-019",
        "title_tokens": ["esp32", "wifi", "sensor", "node", "tutorial"],
        "tags_tokens":  ["wifi", "sensor"],
        "body_tokens":  ["esp32"] * 6 + ["sensor", "node"],
        "facets":       {"college": "SIT", "sem": 6},
    },
    {
        "doc_id":       "M-007",
        "title_tokens": ["esp32", "devkit"],
        "tags_tokens":  ["esp32", "microcontroller"],
        "body_tokens":  ["esp32", "esp32", "new", "board"],
        "facets":       {"college": "SIT", "price": 450},
    },
    {
        "doc_id":       "P-014",
        "title_tokens": ["smart", "attendance", "esp32", "face", "recognition"],
        "tags_tokens":  ["esp32", "opencv", "python"],
        "body_tokens":  ["esp32"] * 4 + ["opencv", "face"],
        "facets":       {"college": "SIT", "state": "open"},
    },
    {
        "doc_id":       "E-005",
        "title_tokens": ["iot", "esp32", "workshop"],
        "tags_tokens":  ["esp32", "iot", "workshop"],
        "body_tokens":  ["workshop", "esp32", "esp32", "iot"],
        "facets":       {"date": "2026-10-10"},
    },
]

# Expected postings for "esp32" (ordinal, tf_title, tf_tags, tf_body)
# Sorted by ordinal:
_ESP32_EXPECTED = [
    ("R-012",  1, 1, 14),  # ordinal 0
    ("R-019",  1, 0,  6),  # ordinal 1
    ("M-007",  1, 1,  2),  # ordinal 2
    ("P-014",  1, 1,  4),  # ordinal 3
    ("E-005",  1, 1,  2),  # ordinal 4
]


@pytest.fixture(scope="module")
def seg_dir(tmp_path_factory):
    """Write the 5-document segment once for the whole module."""
    base = tmp_path_factory.mktemp("segment")
    seg_path = base / "seg_000001"
    writer = SegmentWriter(seg_path)
    for doc in _DOCS:
        writer.add_document(**doc)
    writer.flush()
    return seg_path


@pytest.fixture(scope="module")
def reader(seg_dir):
    """Open a SegmentReader for the written segment."""
    r = SegmentReader(seg_dir)
    yield r
    r.close()


# ===========================================================================
# TestRoundTrip — core requirement
# ===========================================================================

class TestRoundTrip:
    def test_esp32_postings_count(self, reader):
        """esp32 appears in all 5 docs → 5 posting records."""
        posts = reader.postings_for("esp32")
        assert len(posts) == 5

    def test_esp32_postings_exact(self, reader):
        """Every (doc_id, tf_title, tf_tags, tf_body) matches the spec exactly."""
        posts = reader.postings_for("esp32")
        assert posts == _ESP32_EXPECTED

    def test_lab_in_two_docs(self, reader):
        # "lab" appears in R-012 title (1), tags (1) and nowhere else.
        posts = reader.postings_for("lab")
        assert len(posts) == 1
        doc_id, tf_t, tf_g, tf_b = posts[0]
        assert doc_id == "R-012"
        assert tf_t == 1
        assert tf_g == 1
        assert tf_b == 0

    def test_workshop_only_in_event(self, reader):
        posts = reader.postings_for("workshop")
        assert len(posts) == 1
        doc_id, tf_t, tf_g, tf_b = posts[0]
        assert doc_id == "E-005"
        assert tf_t == 1
        assert tf_g == 1
        assert tf_b == 1

    def test_opencv_in_project(self, reader):
        posts = reader.postings_for("opencv")
        assert len(posts) == 1
        doc_id, tf_t, tf_g, tf_b = posts[0]
        assert doc_id == "P-014"
        assert tf_t == 0
        assert tf_g == 1
        assert tf_b == 1

    def test_unknown_term_empty_list(self, reader):
        assert reader.postings_for("xyzzy_absent") == []

    def test_doc_ids_in_order(self, reader):
        assert reader.doc_ids == ["R-012", "R-019", "M-007", "P-014", "E-005"]

    def test_get_doc_returns_record(self, reader):
        doc = reader.get_doc("R-012")
        assert doc is not None
        assert doc["id"] == "R-012"
        assert doc["len"] == 3 + 3 + 16    # title(3) + tags(3) + body(16)
        assert doc["f"]["college"] == "SIT"
        assert doc["f"]["sem"] == 6

    def test_get_doc_missing_returns_none(self, reader):
        assert reader.get_doc("Z-999") is None

    def test_postings_sorted_by_ordinal(self, reader):
        """Postings must be returned in ascending ordinal (doc insertion) order."""
        posts = reader.postings_for("esp32")
        ordinals = [reader.get_doc(doc_id)["o"] for doc_id, *_ in posts]
        assert ordinals == sorted(ordinals)


# ===========================================================================
# TestFileFormat — physical file checks
# ===========================================================================

class TestFileFormat:
    def test_all_four_files_exist(self, seg_dir):
        for fname in ("postings.bin", "terms.jsonl", "docs.jsonl",
                      "segment.meta.json"):
            assert (seg_dir / fname).exists(), f"{fname} missing"

    def test_postings_bin_size_is_multiple_of_10(self, seg_dir):
        size = (seg_dir / "postings.bin").stat().st_size
        assert size % _POSTING_SIZE == 0

    def test_terms_jsonl_is_sorted(self, seg_dir):
        terms = []
        with (seg_dir / "terms.jsonl").open(encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    terms.append(json.loads(line)["t"])
        assert terms == sorted(terms), "terms.jsonl is not lexicographically sorted"

    def test_terms_jsonl_offsets_non_overlapping(self, seg_dir):
        """Offsets must be non-decreasing and consistent with record counts."""
        entries = []
        with (seg_dir / "terms.jsonl").open(encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    entries.append(json.loads(line))
        for i in range(len(entries) - 1):
            expected_next = entries[i]["off"] + entries[i]["n"] * _POSTING_SIZE
            assert entries[i + 1]["off"] == expected_next, (
                f"Gap or overlap between term '{entries[i]['t']}' and "
                f"'{entries[i+1]['t']}'"
            )

    def test_docs_jsonl_ordinals_sequential(self, seg_dir):
        with (seg_dir / "docs.jsonl").open(encoding="utf-8") as f:
            for expected_o, line in enumerate(f):
                line = line.strip()
                if not line:
                    continue
                doc = json.loads(line)
                assert doc["o"] == expected_o

    def test_meta_file_present_and_valid_json(self, seg_dir):
        meta = json.loads((seg_dir / "segment.meta.json").read_text())
        assert "doc_count" in meta
        assert "stats" in meta
        assert "sizes" in meta
        assert "checksums" in meta

    def test_meta_doc_count_matches(self, seg_dir):
        meta = json.loads((seg_dir / "segment.meta.json").read_text())
        assert meta["doc_count"] == 5

    def test_meta_file_sizes_correct(self, seg_dir):
        meta = json.loads((seg_dir / "segment.meta.json").read_text())
        for fname in ("terms.jsonl", "postings.bin", "docs.jsonl"):
            actual_size = (seg_dir / fname).stat().st_size
            assert meta["sizes"][fname] == actual_size


# ===========================================================================
# TestPostingRecords — struct encoding at the byte level
# ===========================================================================

class TestPostingRecords:
    def test_struct_format_is_10_bytes(self):
        assert _POSTING_SIZE == 10

    def test_raw_bytes_unpack_match_reader(self, seg_dir, reader):
        """
        Read the byte range for 'esp32' directly from postings.bin using
        the offset from terms.jsonl, unpack manually, and compare to
        SegmentReader.postings_for().
        """
        # Find the term entry for "esp32"
        term_entry = None
        with (seg_dir / "terms.jsonl").open(encoding="utf-8") as f:
            for line in f:
                entry = json.loads(line.strip())
                if entry["t"] == "esp32":
                    term_entry = entry
                    break
        assert term_entry is not None

        # Read raw bytes
        with (seg_dir / "postings.bin").open("rb") as pf:
            pf.seek(term_entry["off"])
            raw = pf.read(term_entry["n"] * _POSTING_SIZE)

        # Unpack manually
        manual = []
        for i in range(term_entry["n"]):
            chunk = raw[i * _POSTING_SIZE:(i + 1) * _POSTING_SIZE]
            ordinal, tf_t, tf_g, tf_b = _POSTING_FMT.unpack(chunk)
            manual.append((ordinal, tf_t, tf_g, tf_b))

        # Compare to reader output (substituting ordinals for doc_ids)
        reader_posts = reader.postings_for("esp32")
        for idx, (doc_id, tf_t, tf_g, tf_b) in enumerate(reader_posts):
            m_ord, m_t, m_g, m_b = manual[idx]
            assert reader.get_doc(doc_id)["o"] == m_ord
            assert tf_t == m_t
            assert tf_g == m_g
            assert tf_b == m_b

    def test_postings_are_little_endian(self, seg_dir):
        """
        Pack a known value in little-endian and verify it reads correctly.
        Ordinal 0, tf_title=3, tf_tags=2, tf_body=14.
        """
        # R-012 is ordinal 0; esp32 tf_title=1, tf_tags=1, tf_body=14
        with (seg_dir / "terms.jsonl").open(encoding="utf-8") as f:
            for line in f:
                entry = json.loads(line.strip())
                if entry["t"] == "esp32":
                    offset = entry["off"]
                    break

        with (seg_dir / "postings.bin").open("rb") as pf:
            pf.seek(offset)
            raw = pf.read(_POSTING_SIZE)

        # Should be little-endian: 00 00 00 00  01 00  01 00  0e 00
        ordinal, tf_t, tf_g, tf_b = struct.unpack("<IHHH", raw)
        assert ordinal == 0      # R-012 was inserted first
        assert tf_t    == 1
        assert tf_g    == 1
        assert tf_b    == 14


# ===========================================================================
# TestMetaStats — per-category statistics
# ===========================================================================

class TestMetaStats:
    def test_category_counts(self, reader):
        stats = reader.stats["stats"]
        # 2 resources, 1 marketplace, 1 project, 1 event
        assert stats["R"]["n"] == 2
        assert stats["M"]["n"] == 1
        assert stats["P"]["n"] == 1
        assert stats["E"]["n"] == 1

    def test_category_total_len(self, reader):
        stats = reader.stats["stats"]
        # R-012: 3+3+16=22 tokens; R-019: 5+2+8=15 tokens → total 37
        assert stats["R"]["total_len"] == 22 + 15

    def test_checksums_are_hex_strings(self, reader):
        for fname, chk in reader.stats["checksums"].items():
            assert isinstance(chk, str)
            assert len(chk) == 64   # SHA-256 hex is 64 chars


# ===========================================================================
# TestTombstone — deleted documents
# ===========================================================================

class TestTombstone:
    def test_tombstone_not_in_postings(self, tmp_path):
        """A document added with deleted=True must not appear in postings."""
        writer = SegmentWriter(tmp_path / "seg_tomb")
        writer.add_document("R-001", ["esp32"], ["iot"], ["sensor"])
        writer.add_document("M-023", [], [], [], deleted=True)   # tombstone
        writer.flush()

        reader = SegmentReader(tmp_path / "seg_tomb")
        try:
            # M-023 is a tombstone — must not appear in esp32 postings
            posts = reader.postings_for("esp32")
            assert all(doc_id != "M-023" for doc_id, *_ in posts)
            # doc_ids must exclude the tombstone
            assert "M-023" not in reader.doc_ids
            # But the tombstone IS in the docs.jsonl (for "newest wins" logic)
            doc = reader.get_doc("M-023")
            assert doc is not None
            assert doc.get("del") is True
        finally:
            reader.close()

    def test_tombstone_in_meta_count(self, tmp_path):
        """Tombstones are not counted in doc_count."""
        writer = SegmentWriter(tmp_path / "seg_tomb2")
        writer.add_document("R-001", ["token"], [], [])
        writer.add_document("R-002", [], [], [], deleted=True)
        writer.flush()

        meta = json.loads((tmp_path / "seg_tomb2" / "segment.meta.json")
                          .read_text())
        assert meta["doc_count"] == 1   # only R-001 is live


# ===========================================================================
# TestEdgeCases
# ===========================================================================

class TestEdgeCases:
    def test_empty_title_and_tags(self, tmp_path):
        """A document with no title/tags tokens still indexes body tokens."""
        writer = SegmentWriter(tmp_path / "seg_edge")
        writer.add_document("E-001", [], [], ["iot", "sensor", "iot"])
        writer.flush()

        r = SegmentReader(tmp_path / "seg_edge")
        try:
            posts = r.postings_for("iot")
            assert len(posts) == 1
            doc_id, tf_t, tf_g, tf_b = posts[0]
            assert doc_id == "E-001"
            assert tf_t == 0
            assert tf_g == 0
            assert tf_b == 2    # "iot" appears twice in body
        finally:
            r.close()

    def test_tf_capped_at_65535(self, tmp_path):
        """TF values exceeding uint16 max are capped."""
        writer = SegmentWriter(tmp_path / "seg_cap")
        big_body = ["esp32"] * 70000
        writer.add_document("R-999", ["esp32"], [], big_body)
        writer.flush()

        r = SegmentReader(tmp_path / "seg_cap")
        try:
            posts = r.postings_for("esp32")
            assert len(posts) == 1
            _, tf_t, tf_g, tf_b = posts[0]
            assert tf_b == 65535     # capped
            assert tf_t == 1
        finally:
            r.close()

    def test_incomplete_segment_raises(self, tmp_path):
        """Opening a segment without segment.meta.json raises FileNotFoundError."""
        seg_path = tmp_path / "seg_incomplete"
        seg_path.mkdir()
        with pytest.raises(FileNotFoundError, match="segment.meta.json"):
            SegmentReader(seg_path)

    def test_single_document_segment(self, tmp_path):
        """A one-document segment is valid."""
        writer = SegmentWriter(tmp_path / "seg_one")
        writer.add_document("P-001",
                            ["smart", "attendance"],
                            ["opencv", "python"],
                            ["smart", "face", "recognition"])
        writer.flush()

        r = SegmentReader(tmp_path / "seg_one")
        try:
            assert r.doc_ids == ["P-001"]
            posts = r.postings_for("smart")
            assert posts == [("P-001", 1, 0, 1)]
        finally:
            r.close()

    def test_term_count(self, reader):
        """Reader exposes the correct term count."""
        # Collect all distinct terms across all docs
        all_terms: set[str] = set()
        for doc in _DOCS:
            all_terms.update(doc["title_tokens"])
            all_terms.update(doc["tags_tokens"])
            all_terms.update(doc["body_tokens"])
        assert reader.term_count == len(all_terms)
