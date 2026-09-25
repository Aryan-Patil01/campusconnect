"""
tests/unit/test_worker.py
--------------------------
Unit tests for processcore/worker.py.

All tests call process_job() directly — no subprocess required.
The fixture creates a temporary directory for spool files and a small
set of text files to simulate uploaded documents.
"""

import json
import pathlib

import pytest

from processcore.worker import (
    _doc_id,
    _count_tf,
    _merge_tf,
    _build_fields,
    extract_text,
    process_job,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def tmp_dirs(tmp_path):
    """
    Return (root_dir, spool_dir) both as pathlib.Path objects.
    Creates a minimal storage tree under tmp_path.
    """
    root  = tmp_path / "project"
    spool = root / "data" / "spool"
    store = root / "data" / "storage"
    root.mkdir()
    spool.mkdir(parents=True)
    store.mkdir(parents=True)
    return root, spool


def _txt_file(root: pathlib.Path, text: str) -> str:
    """Write a .txt file under root and return its path relative to root."""
    f = root / "data" / "storage" / "test.txt"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(text, encoding="utf-8")
    return str(f.relative_to(root))


# ---------------------------------------------------------------------------
# _doc_id
# ---------------------------------------------------------------------------

class TestDocId:
    def test_resource(self):
        assert _doc_id("R", 12) == "R-012"

    def test_marketplace(self):
        assert _doc_id("M", 7) == "M-007"

    def test_project(self):
        assert _doc_id("P", 999) == "P-999"

    def test_event(self):
        assert _doc_id("E", 5) == "E-005"


# ---------------------------------------------------------------------------
# _count_tf
# ---------------------------------------------------------------------------

class TestCountTf:
    def test_empty(self):
        assert _count_tf([]) == {}

    def test_single_term(self):
        assert _count_tf(["esp32"]) == {"esp32": 1}

    def test_repeated_term(self):
        assert _count_tf(["esp32", "esp32", "wifi"]) == {"esp32": 2, "wifi": 1}


# ---------------------------------------------------------------------------
# _merge_tf
# ---------------------------------------------------------------------------

class TestMergeTf:
    def test_term_in_all_fields(self):
        merged = _merge_tf({"esp32": 1}, {"esp32": 2}, {"esp32": 5})
        assert merged == {"esp32": {"t": 1, "g": 2, "b": 5}}

    def test_term_in_body_only(self):
        merged = _merge_tf({}, {}, {"sensor": 3})
        assert merged == {"sensor": {"t": 0, "g": 0, "b": 3}}

    def test_empty(self):
        assert _merge_tf({}, {}, {}) == {}

    def test_independent_terms(self):
        merged = _merge_tf({"a": 1}, {"b": 2}, {"c": 3})
        assert merged["a"] == {"t": 1, "g": 0, "b": 0}
        assert merged["b"] == {"t": 0, "g": 2, "b": 0}
        assert merged["c"] == {"t": 0, "g": 0, "b": 3}


# ---------------------------------------------------------------------------
# _build_fields
# ---------------------------------------------------------------------------

class TestBuildFields:
    def test_resource_combines_desc_and_body(self):
        title, tags, body = _build_fields(
            "R",
            {"title": "ESP32 Guide", "tags": "esp32", "description": "intro",
             "course_code": "CS301", "subject": "IoT", "resource_type": "notes"},
            "extracted body text",
        )
        assert title == "ESP32 Guide"
        assert "cs301" in tags.lower() or "CS301" in tags
        assert "intro" in body
        assert "extracted body text" in body

    def test_marketplace_no_file_body(self):
        title, tags, body = _build_fields(
            "M",
            {"title": "ESP32 Kit", "tags": "esp32", "description": "brand new",
             "category": "microcontroller", "condition": "new"},
            "",
        )
        assert title == "ESP32 Kit"
        assert "microcontroller" in tags
        assert body == "brand new"

    def test_project_fields(self):
        title, tags, body = _build_fields(
            "P",
            {"title": "Smart Door", "tags": "opencv", "description": "face rec"},
            "",
        )
        assert title == "Smart Door"
        assert "opencv" in tags
        assert body == "face rec"

    def test_event_uses_body_field(self):
        title, tags, body = _build_fields(
            "E",
            {"title": "IoT Workshop", "tags": "esp32", "description": "hands-on",
             "post_type": "workshop"},
            "",
        )
        assert title == "IoT Workshop"
        assert "workshop" in tags
        assert "hands-on" in body


# ---------------------------------------------------------------------------
# extract_text
# ---------------------------------------------------------------------------

class TestExtractText:
    def test_txt_file(self, tmp_path):
        f = tmp_path / "doc.txt"
        f.write_text("hello esp32 world", encoding="utf-8")
        assert "esp32" in extract_text(f)

    def test_md_file(self, tmp_path):
        f = tmp_path / "readme.md"
        f.write_text("# ESP32\nGetting started", encoding="utf-8")
        text = extract_text(f)
        assert "ESP32" in text or "esp32" in text.lower()

    def test_missing_file_returns_empty(self, tmp_path):
        assert extract_text(tmp_path / "nope.txt") == ""

    def test_unsupported_extension_returns_empty(self, tmp_path):
        f = tmp_path / "data.csv"
        f.write_text("a,b,c")
        assert extract_text(f) == ""


# ---------------------------------------------------------------------------
# process_job — add (TXT)
# ---------------------------------------------------------------------------

class TestProcessJobAdd:
    def test_add_txt_returns_done(self, tmp_dirs):
        root, spool = tmp_dirs
        rel_path = _txt_file(root, "ESP32 Wi-Fi sensor node project")
        msg = {
            "type":      "job",
            "job_id":    1,
            "op":        "add",
            "doc_type":  "R",
            "source_id": 45,
            "file_path": rel_path,
            "fields": {
                "title":       "ESP32 Getting Started",
                "tags":        "esp32 wifi sensor",
                "description": "Intro guide",
            },
            "facets": {"college": "SIT", "semester": 6},
        }
        ack = process_job(msg, spool, root)
        assert ack["type"] == "done"
        assert ack["job_id"] == 1
        assert ack["state"] == "extracted"
        assert ack["spool"].endswith("1.json")

    def test_add_spool_file_exists(self, tmp_dirs):
        root, spool = tmp_dirs
        rel_path = _txt_file(root, "arduino microcontroller tutorial")
        msg = {
            "type": "job", "job_id": 2, "op": "add", "doc_type": "R",
            "source_id": 10, "file_path": rel_path,
            "fields": {"title": "Arduino Guide", "tags": "arduino",
                       "description": ""},
            "facets": {},
        }
        ack = process_job(msg, spool, root)
        spool_path = root / ack["spool"]
        assert spool_path.exists()

    def test_add_spool_file_format(self, tmp_dirs):
        root, spool = tmp_dirs
        rel_path = _txt_file(root, "ESP32 sensor reading loop")
        msg = {
            "type": "job", "job_id": 3, "op": "add", "doc_type": "R",
            "source_id": 12, "file_path": rel_path,
            "fields": {"title": "ESP32 Sensor", "tags": "esp32 sensor",
                       "description": "sensor loop code"},
            "facets": {"college": "LCE", "semester": 5},
        }
        process_job(msg, spool, root)
        spool_data = json.loads((root / f"data/spool/3.json").read_text())
        assert spool_data["doc_id"] == "R-012"
        assert spool_data["op"] == "add"
        assert "len" in spool_data
        assert "tf" in spool_data
        assert spool_data["facets"]["college"] == "LCE"

    def test_add_tf_contains_title_terms(self, tmp_dirs):
        """Terms from the title must appear in tf with t > 0."""
        root, spool = tmp_dirs
        rel_path = _txt_file(root, "")
        msg = {
            "type": "job", "job_id": 4, "op": "add", "doc_type": "R",
            "source_id": 20, "file_path": rel_path,
            "fields": {"title": "ESP32 Getting Started", "tags": "",
                       "description": ""},
            "facets": {},
        }
        process_job(msg, spool, root)
        spool_data = json.loads((root / "data/spool/4.json").read_text())
        tf = spool_data["tf"]
        # "esp32" should appear from the title (t >= 1)
        assert "esp32" in tf
        assert tf["esp32"]["t"] >= 1

    def test_add_body_terms_in_tf(self, tmp_dirs):
        """Terms unique to the file body must appear with b > 0."""
        root, spool = tmp_dirs
        rel_path = _txt_file(root, "photosensor photodiode phototransistor")
        msg = {
            "type": "job", "job_id": 5, "op": "add", "doc_type": "R",
            "source_id": 30, "file_path": rel_path,
            "fields": {"title": "Optics", "tags": "", "description": ""},
            "facets": {},
        }
        process_job(msg, spool, root)
        spool_data = json.loads((root / "data/spool/5.json").read_text())
        tf = spool_data["tf"]
        # At least one of the body-only terms should be present with b > 0
        body_terms = {t: v for t, v in tf.items() if v["b"] > 0}
        assert body_terms, "Expected at least one body-only term in tf"

    def test_missing_file_still_returns_done(self, tmp_dirs):
        """A missing file falls back to metadata-only but still returns 'done'."""
        root, spool = tmp_dirs
        msg = {
            "type": "job", "job_id": 6, "op": "add", "doc_type": "R",
            "source_id": 50, "file_path": "data/storage/ghost.txt",
            "fields": {"title": "Ghost File", "tags": "sensor",
                       "description": ""},
            "facets": {},
        }
        ack = process_job(msg, spool, root)
        # Still done (metadata-only or extracted); not a hard failure
        assert ack["type"] == "done"

    def test_marketplace_job(self, tmp_dirs):
        root, spool = tmp_dirs
        msg = {
            "type": "job", "job_id": 7, "op": "add", "doc_type": "M",
            "source_id": 7, "file_path": "",
            "fields": {
                "title":       "ESP32 DevKit V1",
                "tags":        "esp32 microcontroller",
                "description": "brand new 30-pin board",
                "category":    "microcontroller",
                "condition":   "new",
            },
            "facets": {"college": "SIT", "price_inr": 450},
        }
        ack = process_job(msg, spool, root)
        assert ack["type"] == "done"
        spool_data = json.loads((root / "data/spool/7.json").read_text())
        assert spool_data["doc_id"] == "M-007"
        assert "esp32" in spool_data["tf"]


# ---------------------------------------------------------------------------
# process_job — delete
# ---------------------------------------------------------------------------

class TestProcessJobDelete:
    def test_delete_returns_done(self, tmp_dirs):
        root, spool = tmp_dirs
        msg = {
            "type": "job", "job_id": 10, "op": "delete",
            "doc_type": "M", "source_id": 23,
        }
        ack = process_job(msg, spool, root)
        assert ack["type"] == "done"
        assert ack["state"] == "extracted"

    def test_delete_spool_format(self, tmp_dirs):
        root, spool = tmp_dirs
        msg = {
            "type": "job", "job_id": 11, "op": "delete",
            "doc_type": "M", "source_id": 23,
        }
        process_job(msg, spool, root)
        spool_data = json.loads((root / "data/spool/11.json").read_text())
        assert spool_data == {"doc_id": "M-023", "op": "delete"}

    def test_delete_doc_id_uses_correct_prefix(self, tmp_dirs):
        root, spool = tmp_dirs
        for dt, sid, expected in [("R", 1, "R-001"), ("P", 14, "P-014"),
                                   ("E", 5, "E-005")]:
            msg = {
                "type": "job", "job_id": 20, "op": "delete",
                "doc_type": dt, "source_id": sid,
            }
            process_job(msg, spool, root)
            spool_data = json.loads((root / "data/spool/20.json").read_text())
            assert spool_data["doc_id"] == expected
