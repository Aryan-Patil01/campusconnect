"""
docmind/index/segment.py
------------------------
On-disk segment format for the CampusConnect inverted index (§12.3).

A segment is a directory containing four files written in this order:

  postings.bin        — binary posting records (written first)
  terms.jsonl         — sorted term dictionary with byte offsets into postings.bin
  docs.jsonl          — per-document metadata and facets (one line per document)
  segment.meta.json   — per-category statistics and file checksums (written LAST)

The meta file being written last is the commit marker: a segment directory
that lacks segment.meta.json is considered incomplete and is ignored by the
reader (crash-recovery rule B/C from §12.7).

Format details (§12.3)
-----------------------
postings.bin
    For each term, a contiguous block of N records in ``struct`` format
    ``<IHHH`` (10 bytes, little-endian):
        4 bytes  uint32  ordinal     — row index in docs.jsonl (0-based)
        2 bytes  uint16  tf_title    — term frequency in the title field
        2 bytes  uint16  tf_tags     — term frequency in the tags field
        2 bytes  uint16  tf_body     — term frequency in the body field
    Records within a term's block are sorted by ordinal.
    TF values are capped at 65535 (max uint16).

terms.jsonl
    One JSON line per term, sorted lexicographically.
    {"t":"esp32","off":48210,"n":14}
      t   — the term string
      off — byte offset of the first posting record in postings.bin
      n   — number of posting records for this term

docs.jsonl
    One JSON line per document, in ordinal order (ordinal == line index).
    {"o":0,"id":"R-012","len":520,"f":{"college":"SIT","sem":6}}
    {"o":7,"id":"M-023","del":true}     # tombstone

segment.meta.json
    {
      "doc_count": <total live docs>,
      "stats": {
        "R": {"n": <count>, "total_len": <sum of doc lengths>},
        "M": {...}, "P": {...}, "E": {...}
      },
      "sizes": {"terms.jsonl": N, "postings.bin": N, "docs.jsonl": N},
      "checksums": {"terms.jsonl": "<sha256hex>", ...}
    }

Public API
----------
SegmentWriter(path: Path | str)
    .add_document(doc_id, title_tokens, tags_tokens, body_tokens,
                  facets=None, deleted=False)
        Stage one document.  Tokens are lists of strings from tokenizer.py.
    .flush()
        Write all four files.  Raises if called on an empty writer.
        Returns the segment directory path.

SegmentReader(path: Path | str)
    .postings_for(term) -> list[tuple[str, int, int, int]]
        Returns [(doc_id, tf_title, tf_tags, tf_body), ...] sorted by ordinal.
        Returns [] for unknown terms.
    .get_doc(doc_id) -> dict | None
        Return the docs.jsonl record for doc_id, or None if not present.
    .stats -> dict
        The parsed segment.meta.json, ready for use by the ranking process.
    .doc_ids -> list[str]
        Ordered list of non-tombstone doc_ids in this segment.
"""

import hashlib
import json
import pathlib
import struct
from collections import defaultdict
from typing import NamedTuple

# Struct format: little-endian, 4-byte ordinal + 3 × 2-byte TF values.
_POSTING_FMT = struct.Struct("<IHHH")
_POSTING_SIZE = _POSTING_FMT.size   # 10 bytes

# Maximum value for a uint16 TF field.
_TF_MAX = 65535

# Category prefix chars expected in doc IDs.
_CATEGORIES = frozenset("RMPE")


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _sha256_file(path: pathlib.Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _cap(value: int) -> int:
    """Cap a TF value at uint16 maximum."""
    return min(value, _TF_MAX)


def _count_tokens(tokens: list[str]) -> dict[str, int]:
    """Return {term: count} for a list of tokens."""
    counts: dict[str, int] = defaultdict(int)
    for tok in tokens:
        counts[tok] += 1
    return dict(counts)


def _category(doc_id: str) -> str:
    """Extract the single-letter category from a doc_id like 'R-012'."""
    return doc_id[0].upper()


# ---------------------------------------------------------------------------
# SegmentWriter
# ---------------------------------------------------------------------------

class SegmentWriter:
    """
    Accumulates documents in memory and writes a complete segment on flush().

    Usage::

        writer = SegmentWriter("data/index/segments/seg_000001")
        writer.add_document("R-012",
                            title_tokens=["esp32", "lab", "manual"],
                            tags_tokens=["esp32", "iot"],
                            body_tokens=["esp32"] * 14,
                            facets={"college": "SIT", "sem": 6})
        writer.flush()
    """

    def __init__(self, path: "pathlib.Path | str"):
        self._path = pathlib.Path(path)
        # List of staged doc records in insertion order.
        # Each entry: (doc_id, tf_title, tf_tags, tf_body, total_len, facets, deleted)
        self._docs: list[dict] = []
        # Inverted index built during add_document().
        # {term: [(ordinal, tf_title, tf_tags, tf_body), ...]}
        self._index: dict[str, list[tuple]] = defaultdict(list)

    # ------------------------------------------------------------------
    # Public: add a document
    # ------------------------------------------------------------------

    def add_document(
        self,
        doc_id: str,
        title_tokens: list[str],
        tags_tokens:  list[str],
        body_tokens:  list[str],
        facets: dict | None = None,
        deleted: bool = False,
    ) -> None:
        """
        Stage one document.

        Parameters
        ----------
        doc_id        : identifier like "R-012", "M-007", "P-014", "E-005".
        title_tokens  : tokens from the title field (weight 3 in BM25F).
        tags_tokens   : tokens from tags/category/subject (weight 2).
        body_tokens   : tokens from description/extracted text (weight 1).
        facets        : optional dict of filter metadata (college, sem, …).
        deleted       : True to write a tombstone record (del:true).
        """
        ordinal = len(self._docs)

        if deleted:
            self._docs.append({
                "o": ordinal, "id": doc_id, "del": True,
            })
            return

        tf_t = _count_tokens(title_tokens)
        tf_g = _count_tokens(tags_tokens)
        tf_b = _count_tokens(body_tokens)

        # Total document length = unique tokens across all fields counted
        # once per occurrence (i.e., sum of all field token counts).
        total_len = len(title_tokens) + len(tags_tokens) + len(body_tokens)

        # Build per-term TF tuples for the inverted index.
        all_terms = set(tf_t) | set(tf_g) | set(tf_b)
        for term in all_terms:
            self._index[term].append((
                ordinal,
                _cap(tf_t.get(term, 0)),
                _cap(tf_g.get(term, 0)),
                _cap(tf_b.get(term, 0)),
            ))

        self._docs.append({
            "o":   ordinal,
            "id":  doc_id,
            "len": total_len,
            "f":   facets or {},
        })

    # ------------------------------------------------------------------
    # Public: write segment files
    # ------------------------------------------------------------------

    def flush(self) -> pathlib.Path:
        """
        Write all four segment files and return the segment directory path.

        Write order (crash-safety):
          1. postings.bin   — binary data, written term-by-term
          2. terms.jsonl    — dictionary with byte offsets (needs postings first)
          3. docs.jsonl     — document records
          4. segment.meta.json — commit marker (written LAST)

        Raises ValueError if no documents have been staged.
        """
        if not self._docs:
            raise ValueError("Cannot flush an empty SegmentWriter.")

        self._path.mkdir(parents=True, exist_ok=True)

        # ---- 1. postings.bin + 2. terms.jsonl ----------------------------
        sorted_terms = sorted(self._index.keys())

        postings_path = self._path / "postings.bin"
        terms_path    = self._path / "terms.jsonl"

        term_entries: list[str] = []
        current_offset = 0

        with postings_path.open("wb") as pf:
            for term in sorted_terms:
                postings = sorted(self._index[term], key=lambda x: x[0])  # sort by ordinal
                n = len(postings)
                for ordinal, tf_title, tf_tags, tf_body in postings:
                    pf.write(_POSTING_FMT.pack(ordinal, tf_title, tf_tags, tf_body))
                term_entries.append(
                    json.dumps({"t": term, "off": current_offset, "n": n},
                               ensure_ascii=False)
                )
                current_offset += n * _POSTING_SIZE

        with terms_path.open("w", encoding="utf-8") as tf:
            tf.write("\n".join(term_entries))
            if term_entries:
                tf.write("\n")

        # ---- 3. docs.jsonl -----------------------------------------------
        docs_path = self._path / "docs.jsonl"
        with docs_path.open("w", encoding="utf-8") as df:
            for doc in self._docs:
                df.write(json.dumps(doc, ensure_ascii=False) + "\n")

        # ---- 4. segment.meta.json (written LAST — commit marker) ----------
        meta = self._build_meta()
        meta_path = self._path / "segment.meta.json"
        with meta_path.open("w", encoding="utf-8") as mf:
            json.dump(meta, mf, indent=2, ensure_ascii=False)
            mf.write("\n")

        return self._path

    # ------------------------------------------------------------------
    # Private: build meta
    # ------------------------------------------------------------------

    def _build_meta(self) -> dict:
        # Per-category statistics (live docs only, not tombstones).
        stats: dict[str, dict] = {}
        live_count = 0
        for doc in self._docs:
            if doc.get("del"):
                continue
            live_count += 1
            cat = _category(doc["id"])
            if cat not in stats:
                stats[cat] = {"n": 0, "total_len": 0}
            stats[cat]["n"]         += 1
            stats[cat]["total_len"] += doc["len"]

        # File sizes and checksums.
        files = ("terms.jsonl", "postings.bin", "docs.jsonl")
        sizes = {}
        checksums = {}
        for fname in files:
            fp = self._path / fname
            sizes[fname]     = fp.stat().st_size
            checksums[fname] = _sha256_file(fp)

        return {
            "doc_count":  live_count,
            "stats":      stats,
            "sizes":      sizes,
            "checksums":  checksums,
        }


# ---------------------------------------------------------------------------
# SegmentReader
# ---------------------------------------------------------------------------

class SegmentReader:
    """
    Read-only view of a flushed segment directory.

    Opens the segment lazily: the term dictionary and docs table are loaded
    into memory on construction; postings.bin is read on demand via seek().

    The segment is considered valid only if segment.meta.json exists.
    Raises FileNotFoundError if the directory or meta file is missing
    (indicating an incomplete/crashed write).

    Usage::

        reader = SegmentReader("data/index/segments/seg_000001")
        postings = reader.postings_for("esp32")
        # [("R-012", 1, 1, 14), ("R-019", 1, 0, 6), ...]
    """

    def __init__(self, path: "pathlib.Path | str"):
        self._path = pathlib.Path(path)

        meta_path = self._path / "segment.meta.json"
        if not meta_path.exists():
            raise FileNotFoundError(
                f"Segment at {self._path} is incomplete "
                f"(segment.meta.json missing — crashed write?)"
            )

        # Load meta.
        with meta_path.open(encoding="utf-8") as f:
            self._meta: dict = json.load(f)

        # Load term dictionary: {term: (offset, n_postings)}
        terms_path = self._path / "terms.jsonl"
        self._terms: dict[str, tuple[int, int]] = {}
        with terms_path.open(encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                entry = json.loads(line)
                self._terms[entry["t"]] = (entry["off"], entry["n"])

        # Load docs table: list of dicts in ordinal order.
        docs_path = self._path / "docs.jsonl"
        self._docs_by_ordinal: list[dict] = []
        self._docs_by_id: dict[str, dict] = {}
        with docs_path.open(encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                doc = json.loads(line)
                self._docs_by_ordinal.append(doc)
                self._docs_by_id[doc["id"]] = doc

        # Keep postings file open for seeks.  Closed in __del__ / close().
        self._pf = (self._path / "postings.bin").open("rb")

    # ------------------------------------------------------------------
    # Context-manager support
    # ------------------------------------------------------------------

    def close(self) -> None:
        if self._pf and not self._pf.closed:
            self._pf.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def __del__(self):
        try:
            self.close()
        except Exception:
            pass

    # ------------------------------------------------------------------
    # Public: postings lookup
    # ------------------------------------------------------------------

    def postings_for(
        self, term: str
    ) -> "list[tuple[str, int, int, int]]":
        """
        Return postings for ``term`` as a list of
        (doc_id, tf_title, tf_tags, tf_body) tuples, sorted by ordinal.

        Returns an empty list if the term is not in this segment.
        """
        if term not in self._terms:
            return []

        offset, n = self._terms[term]
        self._pf.seek(offset)
        raw = self._pf.read(n * _POSTING_SIZE)

        results: list[tuple[str, int, int, int]] = []
        for i in range(n):
            chunk = raw[i * _POSTING_SIZE : (i + 1) * _POSTING_SIZE]
            ordinal, tf_title, tf_tags, tf_body = _POSTING_FMT.unpack(chunk)
            doc = self._docs_by_ordinal[ordinal]
            if doc.get("del"):
                continue   # tombstoned doc — skip
            results.append((doc["id"], tf_title, tf_tags, tf_body))

        return results

    # ------------------------------------------------------------------
    # Public: document lookup
    # ------------------------------------------------------------------

    def get_doc(self, doc_id: str) -> "dict | None":
        """Return the docs.jsonl record for doc_id, or None."""
        return self._docs_by_id.get(doc_id)

    # ------------------------------------------------------------------
    # Public: properties
    # ------------------------------------------------------------------

    @property
    def stats(self) -> dict:
        """The parsed segment.meta.json dict."""
        return self._meta

    @property
    def doc_ids(self) -> list[str]:
        """Ordered list of non-tombstone doc_ids in this segment."""
        return [d["id"] for d in self._docs_by_ordinal if not d.get("del")]

    @property
    def term_count(self) -> int:
        """Number of distinct terms in this segment."""
        return len(self._terms)
