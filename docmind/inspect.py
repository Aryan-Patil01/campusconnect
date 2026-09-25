"""
docmind/inspect.py
------------------
Index inspection CLI.  Run as a module:

    python -m docmind.inspect esp32
    python -m docmind.inspect "wi-fi sensor"   # multi-token: tokenized first
    python -m docmind.inspect --manifest

Usage
-----
positional TERM
    Normalize the term through the same tokenizer pipeline used at index time,
    then print, for each live segment that contains it:

      • The term-dictionary entry (byte offset, posting count).
      • Every posting in §5.2 table format:
            doc_id | title_tf | tags_tf | body_tf
        Live postings first (newest-segment-wins: stale copies marked [stale]),
        then tombstones (doc_ids marked as deleted in any segment).
      • Per-category document-frequency summary.

    Multi-token queries show each token separately.

--manifest
    Pretty-print MANIFEST.json: version, segment list with per-segment stats
    (doc_count, per-category N and total_len), WAL seq, file sizes.

--index-dir PATH
    Override the default index directory (default: config.INDEX_DIR).

Exit codes
----------
  0  Normal exit.
  1  Term not found in any segment / no segments / manifest missing.
  2  Bad arguments.
"""

from __future__ import annotations

import json
import pathlib
import struct
import sys
import textwrap
from typing import Optional

# ---------------------------------------------------------------------------
# Resolve default index directory from config (falls back to relative path)
# ---------------------------------------------------------------------------

def _default_index_dir() -> pathlib.Path:
    try:
        import config                          # noqa: PLC0415
        return pathlib.Path(config.INDEX_DIR)
    except (ImportError, AttributeError):
        return pathlib.Path("data") / "index"


# ---------------------------------------------------------------------------
# Manifest helpers
# ---------------------------------------------------------------------------

def _read_manifest(index_dir: pathlib.Path) -> dict:
    """Read MANIFEST.json, fall back to MANIFEST.prev.json, then return {}."""
    for name in ("MANIFEST.json", "MANIFEST.prev.json"):
        p = index_dir / name
        if p.exists():
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
                if "version" in data and "segments" in data:
                    return data
            except Exception:
                pass
    return {}


# ---------------------------------------------------------------------------
# Segment-reader helpers (minimal, no dependency on SegmentReader class)
# ---------------------------------------------------------------------------

_POSTING_FMT  = struct.Struct("<IHHH")
_POSTING_SIZE = _POSTING_FMT.size   # 10 bytes


def _load_terms(seg_path: pathlib.Path) -> dict[str, tuple[int, int]]:
    """Return {term: (byte_offset, n_postings)} from terms.jsonl."""
    result: dict[str, tuple[int, int]] = {}
    p = seg_path / "terms.jsonl"
    if not p.exists():
        return result
    with p.open(encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                e = json.loads(line)
                result[e["t"]] = (e["off"], e["n"])
            except (KeyError, json.JSONDecodeError):
                pass
    return result


def _load_docs(seg_path: pathlib.Path) -> list[dict]:
    """Return all doc records (including tombstones) from docs.jsonl."""
    docs: list[dict] = []
    p = seg_path / "docs.jsonl"
    if not p.exists():
        return docs
    with p.open(encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                docs.append(json.loads(line))
            except json.JSONDecodeError:
                pass
    return docs


def _load_meta(seg_path: pathlib.Path) -> dict:
    p = seg_path / "segment.meta.json"
    if not p.exists():
        return {}
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _read_postings_raw(
    seg_path: pathlib.Path,
    offset: int,
    n: int,
    docs_by_ordinal: list[dict],
) -> list[tuple[str, int, int, int, bool]]:
    """
    Read n posting records starting at byte offset in postings.bin.

    Returns list of (doc_id, tf_title, tf_tags, tf_body, is_tombstone).
    Tombstones in the segment itself are included (is_tombstone=True).
    """
    results = []
    p = seg_path / "postings.bin"
    if not p.exists():
        return results
    with p.open("rb") as f:
        f.seek(offset)
        raw = f.read(n * _POSTING_SIZE)
    for i in range(n):
        chunk = raw[i * _POSTING_SIZE : (i + 1) * _POSTING_SIZE]
        if len(chunk) < _POSTING_SIZE:
            break
        ordinal, tf_title, tf_tags, tf_body = _POSTING_FMT.unpack(chunk)
        if ordinal >= len(docs_by_ordinal):
            continue
        doc = docs_by_ordinal[ordinal]
        is_tomb = bool(doc.get("del"))
        results.append((doc["id"], tf_title, tf_tags, tf_body, is_tomb))
    return results


# ---------------------------------------------------------------------------
# Newest-segment-wins: build the live view across all segments
# ---------------------------------------------------------------------------

def _build_live_view(
    seg_rels: list[str],
    index_dir: pathlib.Path,
) -> dict[str, dict]:
    """
    Iterate segments oldest→newest and build:
      live[doc_id] = {"seg_name": str, "doc": dict}
    If the newest version of a doc is a tombstone, live[doc_id] = None.

    Returns live dict.
    """
    live: dict[str, Optional[dict]] = {}
    for rel in seg_rels:
        seg_path = index_dir / rel
        if not (seg_path / "segment.meta.json").exists():
            continue
        docs = _load_docs(seg_path)
        seg_name = seg_path.name
        for doc in docs:
            doc_id = doc.get("id", "")
            if not doc_id:
                continue
            if doc.get("del"):
                live[doc_id] = None   # tombstone
            else:
                live[doc_id] = {"seg_name": seg_name, "doc": doc}
    return live


# ---------------------------------------------------------------------------
# Term inspection output  (§5.2 layout)
# ---------------------------------------------------------------------------

_CATEGORY_NAMES = {"R": "Resources", "M": "Marketplace", "P": "Projects", "E": "Events"}


def _inspect_term(term: str, index_dir: pathlib.Path) -> int:
    """
    Print the §5.2 table for one already-normalized token.
    Returns 0 on success, 1 if not found.
    """
    manifest = _read_manifest(index_dir)
    if not manifest:
        _err(f"No manifest found in {index_dir}")
        return 1

    seg_rels: list[str] = manifest.get("segments", [])
    if not seg_rels:
        _err("No segments listed in manifest.")
        return 1

    # Build newest-segment-wins live view for tombstone detection
    live_view = _build_live_view(seg_rels, index_dir)

    # Collect postings across all segments, newest-segment-wins
    # Structure: {doc_id: (seg_name, tf_title, tf_tags, tf_body, is_stale)}
    # is_stale = True when this segment is NOT the owner in the live view
    collected: dict[str, tuple[str, int, int, int, bool]] = {}
    tombstones_in_postings: set[str] = set()   # doc_id appears in postings.bin as tombstone
    dict_entries: list[tuple[str, int, int]] = []  # (seg_name, offset, n_postings)
    total_postings_on_disk = 0

    for rel in seg_rels:
        seg_path = index_dir / rel
        if not (seg_path / "segment.meta.json").exists():
            continue

        terms_dict = _load_terms(seg_path)
        if term not in terms_dict:
            continue

        offset, n_postings = terms_dict[term]
        dict_entries.append((seg_path.name, offset, n_postings))
        total_postings_on_disk += n_postings

        docs_by_ordinal = _load_docs(seg_path)
        raw_posts = _read_postings_raw(seg_path, offset, n_postings, docs_by_ordinal)

        for doc_id, tft, tfg, tfb, is_tomb in raw_posts:
            if is_tomb:
                tombstones_in_postings.add(doc_id)
                continue
            # Determine if this is the live (newest) copy
            owner = live_view.get(doc_id)
            is_stale = (owner is None) or (owner["seg_name"] != seg_path.name)
            # If multiple segments have this doc, last write wins
            if doc_id not in collected or not is_stale:
                collected[doc_id] = (seg_path.name, tft, tfg, tfb, is_stale)

    # Additionally: any doc_id whose newest copy is a tombstone (live_view=None)
    # but whose doc_id appeared in some posting list must show in tombstones
    all_tombstones: set[str] = set()
    for doc_id, val in live_view.items():
        if val is None:
            # Only report if the term was ever indexed for this doc
            # (we can't know for sure without scanning all segments for this doc,
            # so we report tombstones that appear directly in this term's postings
            # OR whose doc_id is in collected as stale)
            pass
    # Collect tombstones: docs in postings that are del:true in any segment
    # AND docs that appear in collected as stale because their newest copy is None
    for doc_id, val in collected.items():
        if live_view.get(doc_id) is None:
            all_tombstones.add(doc_id)
    all_tombstones.update(tombstones_in_postings)

    # Filter collected to live only (not stale)
    live_postings = {
        doc_id: (seg_name, tft, tfg, tfb)
        for doc_id, (seg_name, tft, tfg, tfb, is_stale) in collected.items()
        if not is_stale and live_view.get(doc_id) is not None
    }

    if not live_postings and not all_tombstones and not dict_entries:
        _err(f'Term "{term}" not found in any live segment.')
        return 1

    # ── Per-category df ──────────────────────────────────────────────────
    df: dict[str, int] = {}
    for doc_id in live_postings:
        cat = doc_id[0].upper() if doc_id else "?"
        df[cat] = df.get(cat, 0) + 1
    df_total = sum(df.values())

    # ── Header ──────────────────────────────────────────────────────────
    df_parts = "  ".join(
        f"{cat}={df.get(cat, 0)}"
        for cat in sorted(df.keys())
    )
    print(f'term: "{term}"     df per category: {df_parts}   (total {df_total})')

    # ── Dictionary entries (one per segment that has the term) ───────────
    for seg_name, offset, n_postings in dict_entries:
        print(f'  [{seg_name}]  offset={offset}  n={n_postings}')

    # ── Postings table ───────────────────────────────────────────────────
    # Sort: live docs first (category order then doc_id), then stale, then tombstones
    cat_order = {"R": 0, "M": 1, "P": 2, "E": 3}

    def _sort_key(doc_id: str) -> tuple:
        cat = doc_id[0].upper() if doc_id else "Z"
        return (cat_order.get(cat, 9), doc_id)

    print(f'postings:  {"doc_id":<8} | {"title_tf":>8} | {"tags_tf":>7} | {"body_tf":>7}')
    print(f'           {"-"*8}-+-{"-"*8}-+-{"-"*7}-+-{"-"*7}')

    # Determine which segments belong to which generation for the (in …) note
    # Newest segment = last in the manifest list that contains the term
    newest_seg_with_term = dict_entries[-1][0] if dict_entries else ""

    for doc_id in sorted(live_postings.keys(), key=_sort_key):
        seg_name, tft, tfg, tfb = live_postings[doc_id]
        note = f"  (in {seg_name})" if seg_name != dict_entries[0][0] else ""
        print(f'           {doc_id:<8} | {tft:>8} | {tfg:>7} | {tfb:>7}{note}')

    # Stale postings (older copies superseded by newer segments)
    stale_postings = {
        doc_id: (seg_name, tft, tfg, tfb)
        for doc_id, (seg_name, tft, tfg, tfb, is_stale) in collected.items()
        if is_stale and live_view.get(doc_id) is not None
    }
    if stale_postings:
        print(f'  -- stale copies (superseded by newer segment, not scored) --')
        for doc_id in sorted(stale_postings.keys(), key=_sort_key):
            seg_name, tft, tfg, tfb = stale_postings[doc_id]
            print(f'           {doc_id:<8} | {tft:>8} | {tfg:>7} | {tfb:>7}  [stale, in {seg_name}]')

    # ── Tombstones ───────────────────────────────────────────────────────
    if all_tombstones:
        tomb_str = "  ".join(sorted(all_tombstones))
        print(f'tombstones: {tomb_str}')
    else:
        print('tombstones: (none)')

    return 0


# ---------------------------------------------------------------------------
# --manifest output
# ---------------------------------------------------------------------------

def _inspect_manifest(index_dir: pathlib.Path) -> int:
    """Pretty-print MANIFEST.json and per-segment stats. Returns 0 or 1."""
    manifest = _read_manifest(index_dir)
    if not manifest:
        _err(f"No readable manifest found in {index_dir}")
        return 1

    version      = manifest.get("version", 0)
    seg_rels     = manifest.get("segments", [])
    last_wal_seq = manifest.get("last_wal_seq", 0)

    print(f"MANIFEST  {index_dir / 'MANIFEST.json'}")
    print(f"  version       : {version}")
    print(f"  last_wal_seq  : {last_wal_seq}")
    print(f"  segments      : {len(seg_rels)}")

    if not seg_rels:
        print("  (no segments)")
        return 0

    # WAL info
    wal_path = index_dir / "wal.log"
    if wal_path.exists():
        wal_lines = 0
        try:
            with wal_path.open(encoding="utf-8", errors="replace") as f:
                wal_lines = sum(1 for l in f if l.strip())
        except Exception:
            pass
        wal_size = wal_path.stat().st_size
        print(f"  wal.log       : {wal_lines} entries  ({_fmt_bytes(wal_size)})")

    print()

    # Per-segment details
    total_docs = 0
    for rel in seg_rels:
        seg_path = index_dir / rel
        seg_name = seg_path.name
        meta     = _load_meta(seg_path)

        is_complete = (seg_path / "segment.meta.json").exists()
        status_tag  = "" if is_complete else "  [INCOMPLETE — no meta]"

        print(f"  segment: {seg_name}{status_tag}")
        print(f"    path          : {seg_path}")

        if meta:
            doc_count = meta.get("doc_count", "?")
            total_docs += doc_count if isinstance(doc_count, int) else 0
            print(f"    doc_count     : {doc_count}")

            stats = meta.get("stats", {})
            if stats:
                for cat in sorted(stats.keys()):
                    s = stats[cat]
                    n         = s.get("n", 0)
                    total_len = s.get("total_len", 0)
                    avgdl     = round(total_len / n, 1) if n else 0
                    cat_name  = _CATEGORY_NAMES.get(cat, cat)
                    print(f"    {cat_name:<14}: N={n:>5}  total_len={total_len:>8}  avgdl={avgdl:>7.1f}")

            sizes = meta.get("sizes", {})
            if sizes:
                parts = "  ".join(
                    f"{fname}={_fmt_bytes(sz)}"
                    for fname, sz in sizes.items()
                )
                print(f"    file sizes    : {parts}")

            checksums = meta.get("checksums", {})
            if checksums:
                for fname, cksum in sorted(checksums.items()):
                    print(f"    sha256({fname:<14}): {cksum[:16]}…")
        else:
            # Try to count docs directly
            docs = _load_docs(seg_path)
            live = sum(1 for d in docs if not d.get("del"))
            tombs = sum(1 for d in docs if d.get("del"))
            print(f"    live docs     : {live}  (tombstones: {tombs})")
            total_docs += live

        # Term count from terms.jsonl
        terms_path = seg_path / "terms.jsonl"
        if terms_path.exists():
            try:
                n_terms = sum(1 for l in terms_path.open(encoding="utf-8") if l.strip())
                print(f"    distinct terms: {n_terms}")
            except Exception:
                pass

        print()

    print(f"  Total live docs across all segments: {total_docs}")
    return 0


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _fmt_bytes(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"


def _err(msg: str) -> None:
    print(f"error: {msg}", file=sys.stderr)


# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(
        prog="python -m docmind.inspect",
        description=(
            "Inspect the CampusConnect inverted index.\n\n"
            "Examples:\n"
            "  python -m docmind.inspect esp32\n"
            "  python -m docmind.inspect --manifest\n"
            "  python -m docmind.inspect --manifest --index-dir /tmp/myindex\n"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "term",
        nargs="?",
        metavar="TERM",
        help=(
            "Term to inspect (tokenized before lookup — same pipeline as "
            "the indexer, so 'ESP-32' and 'esp32' are equivalent). "
            "Multi-word input is split and each resulting token is shown."
        ),
    )
    parser.add_argument(
        "--manifest",
        action="store_true",
        help="Pretty-print the current manifest and per-segment statistics.",
    )
    parser.add_argument(
        "--index-dir",
        metavar="PATH",
        help=f"Index directory (default: {_default_index_dir()})",
    )
    parser.add_argument(
        "--raw",
        action="store_true",
        help=(
            "When inspecting a term, also show the raw (un-tokenized) "
            "disk lookup, useful for debugging tokenization mismatches."
        ),
    )

    args = parser.parse_args(argv)

    if not args.term and not args.manifest:
        parser.print_help()
        return 2

    index_dir = pathlib.Path(args.index_dir) if args.index_dir else _default_index_dir()

    if not index_dir.exists():
        _err(f"Index directory does not exist: {index_dir}")
        return 1

    # ── --manifest ────────────────────────────────────────────────────────
    if args.manifest:
        return _inspect_manifest(index_dir)

    # ── term lookup ───────────────────────────────────────────────────────
    from docmind.tokenizer import tokenize  # noqa: PLC0415

    raw_input = args.term

    if args.raw:
        # Treat the input literally (no tokenization) — debug mode
        tokens = [raw_input.lower()]
        print(f"[--raw mode: using literal token {tokens[0]!r}]")
    else:
        tokens = tokenize(raw_input)

    if not tokens:
        _err(
            f'"{raw_input}" produces no tokens after normalization '
            f"(all stop words or empty). Use --raw to bypass tokenization."
        )
        return 1

    if len(tokens) > 1:
        print(
            f'Note: "{raw_input}" normalized to {len(tokens)} tokens: '
            + "  ".join(f'"{t}"' for t in tokens)
        )
        print()

    overall_rc = 0
    for i, token in enumerate(tokens):
        if i > 0:
            print()
            print("-" * 60)
            print()
        rc = _inspect_term(token, index_dir)
        if rc != 0:
            overall_rc = rc

    return overall_rc


if __name__ == "__main__":
    sys.exit(main())
