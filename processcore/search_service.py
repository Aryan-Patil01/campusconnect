"""
processcore/search_service.py
------------------------------
P4: The search process (§11.1, §12.8, §17.4b).

Responsibilities
----------------
1. On startup: run the §12.8 index reload procedure — read MANIFEST.json,
   open every listed segment, build the in-memory "latest" view
   (doc_id → newest-segment record, minus tombstones), compute per-category
   N and avgdl statistics.  Print "Index recovered: X docs, Y terms, Z ms".

2. Open a Listener on ipc.SERVER_ADDRESS (§11.3 request/reply over
   multiprocessing.connection).  Accept one persistent connection from the
   API server (P1).

3. For every incoming search request (§17.4b "API → Search process"):
     a. Tokenize q with docmind.tokenizer.tokenize.
     b. Look up postings for each term across all live segments,
        respecting "newest segment wins" — older copies of the same doc_id
        are skipped, tombstones are skipped.
     c. Accumulate per-doc TF vectors {term: [tf_title, tf_tags, tf_body]}.
     d. Apply MVP filters (category, college, semester, price_max) on
        the doc's stored facets.
     e. Forward candidates + per-category statistics to P5 Ranking via a
        second request/reply call (ipc.RANKING_ADDRESS).
     f. Return the ranked reply directly to the caller (P1).

4. Listen for {"type":"reload","manifest_version":N} from the Indexer (P3).
   On receipt: reload the index snapshot in the background (swap reference
   atomically so in-flight queries finish on the old snapshot).

5. Beat the heartbeat every loop iteration.

Message contracts (§17.4b)
---------------------------
Inbound from P1:
    {"type":"search","request_id":"a1f3","q":"ESP32",
     "filters":{"category":null,"college":null,"semester":null,
                "price_max":null},"top_k":5}

Reply to P1:
    {"request_id":"a1f3","status":"ok","terms":["esp32"],"took_ms":31,
     "groups":{"R":{"total":5,"items":[{"doc_id":"R-012","score":4.945}]},
               "M":{"total":3,"items":[{"doc_id":"M-007","score":3.819}]},
               "P":{"total":3,"items":[{"doc_id":"P-014","score":2.950}]},
               "E":{"total":3,"items":[{"doc_id":"E-005","score":3.454}]}}}
    status is "ok", "partial" (ranking timed out, candidates returned unranked),
    or "error".

Inbound reload from P3:
    {"type":"reload","manifest_version":7}

Reply to P3:
    {"type":"reloaded","manifest_version":7,"docs":121,"ms":85}

Outbound rank request to P5:
    {"type":"rank","request_id":"a1f3","terms":["esp32"],"top_k":5,
     "stats":{"R":{"N":60,"avgdl":450},...},
     "df":{"R":{"esp32":5},...},
     "candidates":[{"doc_id":"R-012","len":520,"state":"open",
                    "tf":{"esp32":[1,1,14]}}]}

Index snapshot design (§12.8, §12.9)
--------------------------------------
IndexSnapshot holds the current view.  A reload builds a *new* snapshot
object and swaps one reference; in-flight queries that hold a reference to
the old snapshot can finish safely on the old data.

    snapshot.latest     : dict[doc_id → DocRecord]
    snapshot.readers    : list[SegmentReader]  (one per segment in order)
    snapshot.stats      : dict[cat → {"N": int, "total_len": int}]
    snapshot.version    : int   (manifest version)
    snapshot.term_count : int   (distinct terms across all live docs)

Filter facet keys (from docs.jsonl "f" dict, §12.2 field-mapping):
    college    → "college" (short name string)
    semester   → "sem"     (int, Resources only)
    price_max  → "price_inr" (int, Marketplace only)
    category   → derived from doc_id prefix: R/M/P/E

Public API
----------
load_snapshot(index_dir) -> IndexSnapshot
    Runs the §12.8 reload.  Returns an IndexSnapshot.
    Callable from tests without a running process.

handle_search(snapshot, msg, ranking_conn) -> dict
    Execute one search request end-to-end.
    Callable from tests (ranking_conn may be None → candidates returned
    unranked with status="partial").

search_main(hb, slot, index_dir)
    Process entry point.
"""

import json
import logging
import os
import pathlib
import sys
import time
from dataclasses import dataclass, field
from typing import Optional

from docmind.index.segment import SegmentReader
from docmind.tokenizer import tokenize
import config
from processcore import heartbeat as hb_mod
from processcore import ipc
from processcore.indexer_process import _read_manifest

log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Tuning
# ---------------------------------------------------------------------------
RANKING_TIMEOUT  = 2.0    # seconds to wait for P5 reply (§5.7)
RELOAD_CHECK_S   = 1.0    # manifest-version poll interval (§11.3 fallback)
TOP_K_DEFAULT    = 5      # default top-K per category


# ---------------------------------------------------------------------------
# DocRecord — minimal in-memory document record
# ---------------------------------------------------------------------------

@dataclass
class DocRecord:
    """
    In-memory record for one live document, built during snapshot load.

    doc_id   : e.g. "R-012"
    seg_idx  : index of the owning SegmentReader in IndexSnapshot.readers
    ordinal  : row index within that segment's docs.jsonl
    length   : total token count (stored as "len" in docs.jsonl)
    facets   : the "f" dict from docs.jsonl (college, sem, price_inr, state…)
    deleted  : True for tombstones (excluded from search; included in latest
               so that older segment copies stay suppressed)
    """
    doc_id  : str
    seg_idx : int
    ordinal : int
    length  : int
    facets  : dict
    deleted : bool = False


# ---------------------------------------------------------------------------
# IndexSnapshot
# ---------------------------------------------------------------------------

@dataclass
class IndexSnapshot:
    """
    Immutable in-memory view of all live segments.  Built by load_snapshot().
    Replaced atomically on reload (§12.9: "swap one reference").

    latest     : doc_id → DocRecord for the *newest* segment copy.
                 Tombstoned docs are present (deleted=True) so older copies
                 in earlier segments are still suppressed.
    readers    : SegmentReader list in segment order (oldest → newest).
                 Closed when the snapshot is garbage-collected.
    stats      : {cat: {"N": int, "total_len": int}} — live docs only.
    version    : manifest version at load time.
    term_count : number of distinct terms across all live segments.
    """
    latest     : dict   = field(default_factory=dict)
    readers    : list   = field(default_factory=list)
    stats      : dict   = field(default_factory=dict)
    version    : int    = 0
    term_count : int    = 0

    def doc_count(self) -> int:
        return sum(1 for r in self.latest.values() if not r.deleted)

    def close(self) -> None:
        """Close all SegmentReader file handles."""
        for r in self.readers:
            try:
                r.close()
            except Exception:
                pass


_EMPTY_SNAPSHOT = IndexSnapshot()   # cold-start placeholder


# ---------------------------------------------------------------------------
# §12.8 — load_snapshot
# ---------------------------------------------------------------------------

def load_snapshot(index_dir: pathlib.Path) -> IndexSnapshot:
    """
    Run the §12.8 index reload procedure.

    1. Read MANIFEST.json (fall back to prev on damage).
    2. For each segment listed: open a SegmentReader.
       Skip segments whose directory is missing or lacks segment.meta.json.
    3. Build "latest": iterate segments oldest→newest; for each doc_id in
       the segment, update latest[doc_id] so that the newest copy wins.
    4. Aggregate per-category N and total_len (live docs only).
    5. Count distinct terms (sum over all readers whose doc is in latest).

    Returns an IndexSnapshot ready to serve queries.
    """
    t0 = time.monotonic()

    manifest = _read_manifest(index_dir)
    version  = manifest.get("version", 0)
    seg_rels = manifest.get("segments", [])   # relative paths like "segments/seg_000001"

    readers: list[SegmentReader] = []
    latest: dict[str, DocRecord] = {}

    for seg_idx, seg_rel in enumerate(seg_rels):
        seg_path = index_dir / seg_rel
        try:
            reader = SegmentReader(seg_path)
        except FileNotFoundError:
            log.warning("load_snapshot: segment %s missing or incomplete — skipped", seg_rel)
            # Insert a placeholder so seg_idx stays aligned
            readers.append(None)   # type: ignore[arg-type]
            continue
        except Exception as exc:
            log.warning("load_snapshot: cannot open segment %s: %s — skipped", seg_rel, exc)
            readers.append(None)   # type: ignore[arg-type]
            continue

        readers.append(reader)

        # Iterate docs in this segment; newest copy of each doc_id wins.
        raw_docs = reader._docs_by_ordinal   # list of dicts from docs.jsonl
        for raw in raw_docs:
            doc_id  = raw["id"]
            deleted = bool(raw.get("del", False))
            latest[doc_id] = DocRecord(
                doc_id  = doc_id,
                seg_idx = seg_idx,
                ordinal = raw["o"],
                length  = raw.get("len", 0),
                facets  = raw.get("f", {}),
                deleted = deleted,
            )

    # Build per-category stats from live docs only
    stats: dict[str, dict] = {}
    for rec in latest.values():
        if rec.deleted:
            continue
        cat = rec.doc_id[0].upper()
        if cat not in stats:
            stats[cat] = {"N": 0, "total_len": 0}
        stats[cat]["N"]         += 1
        stats[cat]["total_len"] += rec.length

    # Count distinct terms across all open readers
    term_set: set[str] = set()
    for reader in readers:
        if reader is not None:
            term_set.update(reader._terms.keys())
    term_count = len(term_set)

    elapsed_ms = round((time.monotonic() - t0) * 1000)
    doc_count  = sum(1 for r in latest.values() if not r.deleted)
    log.info(
        "Index recovered: %d docs, %d terms, %d ms (manifest version=%d, segments=%d)",
        doc_count, term_count, elapsed_ms, version, len([r for r in readers if r]),
    )

    return IndexSnapshot(
        latest=latest,
        readers=readers,
        stats=stats,
        version=version,
        term_count=term_count,
    )


# ---------------------------------------------------------------------------
# Filter application (§3.2 MVP filters: category, college, semester, price)
# ---------------------------------------------------------------------------

def _passes_filters(rec: DocRecord, filters: dict) -> bool:
    """
    Return True if the document record passes all non-null filters.

    Filter keys (§17.4b):
        category  : "R" | "M" | "P" | "E"  (matched against doc_id prefix)
        college   : short-name string        (matched against facets["college"])
        semester  : int                      (matched against facets["sem"])
        price_max : int                      (matched against facets["price_inr"])
    """
    if not filters:
        return True

    cat = rec.doc_id[0].upper()

    category = filters.get("category")
    if category is not None:
        # Allow both the single-letter code ("R") and human names
        # ("resources", "marketplace", "projects", "events")
        _CAT_MAP = {
            "resources":   "R", "r": "R",
            "marketplace": "M", "m": "M",
            "projects":    "P", "p": "P",
            "events":      "E", "e": "E",
        }
        wanted = _CAT_MAP.get(str(category).lower(), str(category).upper())
        if cat != wanted:
            return False

    college = filters.get("college")
    if college is not None:
        doc_college = rec.facets.get("college", "")
        if str(college).lower() != str(doc_college).lower():
            return False

    semester = filters.get("semester")
    if semester is not None:
        doc_sem = rec.facets.get("sem")
        if doc_sem is None or int(doc_sem) != int(semester):
            return False

    price_max = filters.get("price_max")
    if price_max is not None:
        doc_price = rec.facets.get("price_inr")
        if doc_price is None or int(doc_price) > int(price_max):
            return False

    return True


# ---------------------------------------------------------------------------
# Postings gathering — "newest segment wins" (§12.3)
# ---------------------------------------------------------------------------

def _gather_candidates(
    snapshot: IndexSnapshot,
    terms: list[str],
    filters: dict,
) -> dict[str, dict]:
    """
    For each term, collect postings across all segments.
    Apply "newest segment wins": only include the posting if the posting's
    doc_id is owned by the same segment as recorded in snapshot.latest.
    Skip tombstones and docs that fail filters.

    Returns:
        {doc_id: {"len": int, "facets": dict,
                  "tf": {term: [tf_title, tf_tags, tf_body]}}}
    """
    candidates: dict[str, dict] = {}

    for term in terms:
        for seg_idx, reader in enumerate(snapshot.readers):
            if reader is None:
                continue

            postings = reader.postings_for(term)
            # postings_for already skips tombstones within this segment,
            # but we must also skip docs whose *latest* copy lives elsewhere.
            for doc_id, tf_t, tf_g, tf_b in postings:
                rec = snapshot.latest.get(doc_id)
                if rec is None or rec.deleted:
                    continue
                # "Newest segment wins": skip this posting if a newer
                # segment owns this doc_id.
                if rec.seg_idx != seg_idx:
                    continue
                # Apply filters before adding to candidates
                if not _passes_filters(rec, filters):
                    continue

                if doc_id not in candidates:
                    candidates[doc_id] = {
                        "len":    rec.length,
                        "facets": rec.facets,
                        "tf":     {},
                    }
                candidates[doc_id]["tf"][term] = [tf_t, tf_g, tf_b]

    return candidates


# ---------------------------------------------------------------------------
# Per-category document-frequency counts (needed by ranking)
# ---------------------------------------------------------------------------

def _compute_df(
    snapshot: IndexSnapshot,
    terms: list[str],
    candidates: dict[str, dict],
) -> dict[str, dict[str, int]]:
    """
    Compute df[cat][term] = number of *live* docs in category cat that
    contain term, measured across ALL segments (not filtered).

    This is §12.5 "df_cat(t) computed over the whole live collection,
    before filters, so filtering never changes scores."
    """
    df: dict[str, dict[str, int]] = {}

    for term in terms:
        for seg_idx, reader in enumerate(snapshot.readers):
            if reader is None:
                continue
            postings = reader.postings_for(term)
            for doc_id, *_ in postings:
                rec = snapshot.latest.get(doc_id)
                if rec is None or rec.deleted:
                    continue
                if rec.seg_idx != seg_idx:
                    continue   # not the owner segment
                cat = doc_id[0].upper()
                if cat not in df:
                    df[cat] = {}
                df[cat][term] = df[cat].get(term, 0) + 1

    return df


# ---------------------------------------------------------------------------
# Ranking RPC (§17.4b Search → Ranking)
# ---------------------------------------------------------------------------

def _rank_via_p5(
    ranking_conn,
    request_id: str,
    terms: list[str],
    top_k: int,
    snapshot: IndexSnapshot,
    candidates: dict[str, dict],
    df: dict[str, dict[str, int]],
) -> dict:
    """
    Build the rank message, send to P5, and return its reply groups dict.
    On timeout or connection error, returns None (caller falls back to
    unranked status="partial").
    """
    # Build stats for ranking: {cat: {"N": int, "avgdl": float}}
    rank_stats: dict[str, dict] = {}
    for cat, s in snapshot.stats.items():
        n = s["N"]
        avg = (s["total_len"] / n) if n else 0.0
        rank_stats[cat] = {"N": n, "avgdl": round(avg, 2)}

    # Candidate list in §17.4b format
    # tf order: [title, tags, body]
    candidate_list = []
    for doc_id, info in candidates.items():
        facets = info["facets"]
        # "state" for team posts (open/closed); "status" for marketplace (active/sold)
        state = facets.get("state") or facets.get("status") or "open"
        candidate_list.append({
            "doc_id": doc_id,
            "len":    info["len"],
            "state":  state,
            "tf":     info["tf"],
        })

    msg = {
        "type":       "rank",
        "request_id": request_id,
        "terms":      terms,
        "top_k":      top_k,
        "stats":      rank_stats,
        "df":         df,
        "candidates": candidate_list,
    }

    try:
        reply = ipc.request(ranking_conn, msg, timeout=RANKING_TIMEOUT)
        return reply.get("groups", {})
    except (TimeoutError, EOFError, OSError) as exc:
        log.warning("_rank_via_p5: ranking timed out or failed (%s)", exc)
        return None


# ---------------------------------------------------------------------------
# Fallback: unranked groups (status="partial")
# ---------------------------------------------------------------------------

def _unranked_groups(candidates: dict[str, dict], top_k: int) -> dict:
    """
    When ranking is unavailable, return candidates grouped by category
    with score=0 (partial result, §17.4b status="partial").
    """
    groups: dict[str, dict] = {}
    for doc_id, info in candidates.items():
        cat = doc_id[0].upper()
        if cat not in groups:
            groups[cat] = {"total": 0, "items": []}
        groups[cat]["total"] += 1
        if len(groups[cat]["items"]) < top_k:
            groups[cat]["items"].append({"doc_id": doc_id, "score": 0.0})
    return groups


# ---------------------------------------------------------------------------
# Main search handler (pure function — testable without a process)
# ---------------------------------------------------------------------------

def handle_search(
    snapshot: IndexSnapshot,
    msg: dict,
    ranking_conn,          # open ipc Connection to P5, or None
) -> dict:
    """
    Execute one search request end-to-end and return the reply dict.

    Parameters
    ----------
    snapshot     : current IndexSnapshot
    msg          : the inbound search message (§17.4b format)
    ranking_conn : live connection to P5, or None to skip ranking

    Returns
    -------
    Reply dict matching the §17.4b "Reply to P1" shape.
    """
    t0 = time.monotonic()

    request_id = msg.get("request_id", "")
    q          = msg.get("q", "")
    filters    = msg.get("filters") or {}
    top_k      = int(msg.get("top_k") or TOP_K_DEFAULT)

    # Step a: tokenize
    terms = tokenize(q)

    if not terms:
        return {
            "request_id": request_id,
            "status":     "ok",
            "terms":      [],
            "took_ms":    0,
            "groups":     {
                "R": {"total": 0, "items": []},
                "M": {"total": 0, "items": []},
                "P": {"total": 0, "items": []},
                "E": {"total": 0, "items": []},
            },
        }

    # Steps b–d: gather candidates with filters
    candidates = _gather_candidates(snapshot, terms, filters)

    # Step e (pre-filter): compute df over whole collection (not filtered)
    df = _compute_df(snapshot, terms, candidates)

    # Step f: forward to P5 ranking
    status = "ok"
    groups: dict = {}

    if ranking_conn is not None and candidates:
        ranked = _rank_via_p5(
            ranking_conn, request_id, terms, top_k, snapshot, candidates, df
        )
        if ranked is not None:
            groups = ranked
        else:
            # Ranking failed — return partial result
            groups = _unranked_groups(candidates, top_k)
            status = "partial"
    elif candidates:
        groups = _unranked_groups(candidates, top_k)
        status = "partial"

    # Fill in any missing category groups
    for cat in ("R", "M", "P", "E"):
        if cat not in groups:
            groups[cat] = {"total": 0, "items": []}

    took_ms = round((time.monotonic() - t0) * 1000)

    return {
        "request_id": request_id,
        "status":     status,
        "terms":      terms,
        "took_ms":    took_ms,
        "groups":     groups,
    }


# ---------------------------------------------------------------------------
# Open a connection to P5 Ranking (with retry)
# ---------------------------------------------------------------------------

def _connect_ranking(authkey: bytes, address: tuple[str, int] | None = None) -> Optional[object]:
    """
    Try to connect to P5.  Return the Connection or None if unavailable.
    Errors are logged, not raised — ranking is non-essential for a partial reply.
    """
    try:
        return ipc.open_client(address or ipc.RANKING_ADDRESS, authkey, timeout=3.0)
    except (ConnectionRefusedError, OSError) as exc:
        log.warning("search_service: cannot connect to ranking service: %s", exc)
        return None


# ---------------------------------------------------------------------------
# Connection handler helpers (multi-client + background manifest watch)
# ---------------------------------------------------------------------------

class _SnapshotSlot:
    """Reference-counted wrapper around one IndexSnapshot for safe concurrent closes."""
    __slots__ = ("snap", "refcount", "retired")

    def __init__(self, snap: IndexSnapshot) -> None:
        self.snap = snap
        self.refcount = 0
        self.retired = False


class _SnapshotManager:
    """
    Manage the active IndexSnapshot with reference counting so old readers are
    only closed once all in-flight searches finish using them (§12.9).
    """

    def __init__(self, index_dir: pathlib.Path) -> None:
        import threading
        self._index_dir = index_dir
        self._lock = threading.Lock()
        self._current = _SnapshotSlot(load_snapshot(index_dir))

    @property
    def version(self) -> int:
        with self._lock:
            return self._current.snap.version

    def acquire(self) -> tuple[_SnapshotSlot, IndexSnapshot]:
        with self._lock:
            slot = self._current
            slot.refcount += 1
            return slot, slot.snap

    def release(self, slot: _SnapshotSlot) -> None:
        to_close: Optional[IndexSnapshot] = None
        with self._lock:
            slot.refcount -= 1
            if slot.retired and slot.refcount == 0:
                to_close = slot.snap
        if to_close is not None:
            to_close.close()

    def reload(self, *, force: bool = True) -> Optional[dict]:
        """
        Reload segments from disk and atomically swap the current snapshot.
        If force=False and MANIFEST version has not advanced, does nothing.
        """
        if not force:
            current_ver = self.version
            manifest_ver = _read_manifest(self._index_dir).get("version", 0)
            if manifest_ver <= current_ver:
                return None

        t0 = time.monotonic()
        new_snap = load_snapshot(self._index_dir)
        new_slot = _SnapshotSlot(new_snap)
        to_close: Optional[IndexSnapshot] = None

        with self._lock:
            old_slot = self._current
            if not force and new_snap.version <= old_slot.snap.version:
                to_close = new_snap
            else:
                self._current = new_slot
                old_slot.retired = True
                if old_slot.refcount == 0:
                    to_close = old_slot.snap

        if to_close is not None:
            to_close.close()

        elapsed_ms = round((time.monotonic() - t0) * 1000)
        log.info(
            "Search service: reloaded snapshot version=%d  docs=%d  ms=%d",
            new_snap.version, new_snap.doc_count(), elapsed_ms,
        )
        return {
            "type":             "reloaded",
            "manifest_version": new_snap.version,
            "docs":             new_snap.doc_count(),
            "ms":               elapsed_ms,
        }


def _handle_ranking_search(
    snap: IndexSnapshot,
    msg: dict,
    ranking_conn_box: list,
    ranking_lock,
    authkey: bytes,
    rank_address: tuple[str, int] | None = None,
) -> dict:
    with ranking_lock:
        if ranking_conn_box[0] is None:
            ranking_conn_box[0] = _connect_ranking(authkey, rank_address)
        reply = handle_search(snap, msg, ranking_conn_box[0])
        if reply.get("status") == "partial" and ranking_conn_box[0] is not None:
            try:
                ranking_conn_box[0].close()
            except Exception:
                pass
            ranking_conn_box[0] = None
        return reply


def _serve_api_connection(
    api_conn,
    manager: _SnapshotManager,
    ranking_conn_box: list,
    ranking_lock,
    authkey: bytes,
    rank_address: tuple[str, int] | None = None,
) -> bool:
    """Serve search / reload messages on one accepted client connection.
    Returns True if client explicitly requested server stop (tests), else False.
    """
    while True:
        try:
            if not api_conn.poll(0.5):
                continue
            raw = api_conn.recv_bytes()
            msg = json.loads(raw.decode())
        except (EOFError, OSError, ConnectionResetError, BrokenPipeError):
            log.info("Search service: client disconnected")
            return False

        msg_type = msg.get("type")

        if msg_type == "stop":
            try:
                api_conn.send_bytes(json.dumps({"type": "stopped"}).encode())
            except Exception:
                pass
            return True

        if msg_type == "search":
            slot, snap = manager.acquire()
            try:
                reply = _handle_ranking_search(
                    snap, msg, ranking_conn_box, ranking_lock, authkey, rank_address
                )
            except Exception as exc:
                log.exception("Search service: search failed: %s", exc)
                reply = {
                    "request_id": msg.get("request_id", ""),
                    "status": "error",
                    "message": str(exc),
                    "groups": {},
                    "terms": [],
                    "took_ms": 0,
                }
            finally:
                manager.release(slot)

            try:
                api_conn.send_bytes(json.dumps(reply, ensure_ascii=False).encode())
            except (EOFError, OSError, ConnectionResetError, BrokenPipeError):
                log.info("Search service: client write failed (disconnected)")
                return False

        elif msg_type == "reload":
            reply = manager.reload(force=True)
            try:
                api_conn.send_bytes(json.dumps(reply, ensure_ascii=False).encode())
            except (EOFError, OSError, ConnectionResetError, BrokenPipeError):
                log.info("Search service: client write failed on reload")
                return False

        else:
            log.warning("Search service: unknown message type %r", msg_type)


def search_main(
    hb,
    slot: int,
    index_dir: pathlib.Path,
    *,
    listen_address: tuple[str, int] | None = None,
    rank_address: tuple[str, int] | None = None,
    addr_conn=None,
) -> None:
    """
    Search service process (P4) entry point.

    Accepts concurrent persistent/transient client connections (P1 Web/API and
    P3 Indexer reload notifications) so P3 never blocks behind P1's open socket,
    while a background watcher beats the heartbeat and polls MANIFEST.json.
    """
    import threading
    import config

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [SEARCH] %(message)s",
        datefmt="%H:%M:%S",
    )
    log.info("Search service starting (pid=%d, slot=%d)", os.getpid(), slot)

    authkey = ipc.make_authkey(config.IPC_SECRET)
    manager = _SnapshotManager(pathlib.Path(index_dir))
    hb_mod.beat(hb, slot)

    bind_addr = listen_address or ipc.SERVER_ADDRESS
    listener = ipc.open_listener(bind_addr, authkey)
    log.info("Search service listening on %s:%d", *listener.address)
    if addr_conn is not None:
        addr_conn.send(listener.address)
        addr_conn.close()

    ranking_conn_box = [_connect_ranking(authkey, rank_address)]
    ranking_lock = threading.Lock()
    stop_event = threading.Event()

    def _beat_and_watch() -> None:
        last_check = time.monotonic()
        while not stop_event.is_set():
            hb_mod.beat(hb, slot)
            now = time.monotonic()
            if now - last_check >= RELOAD_CHECK_S:
                last_check = now
                try:
                    manager.reload(force=False)
                except Exception as exc:
                    log.debug("Search service: manifest poll failed: %s", exc)
            time.sleep(0.5)

    watcher = threading.Thread(target=_beat_and_watch, daemon=True, name="search-watcher")
    watcher.start()

    try:
        while not stop_event.is_set():
            log.info("Search service: waiting for client connections…")
            try:
                api_conn = listener.accept()
            except Exception as exc:
                if stop_event.is_set():
                    break
                log.warning("Search service: accept failed: %s", exc)
                time.sleep(0.2)
                continue

            log.info("Search service: client connected")

            def _worker(c=api_conn):
                try:
                    should_stop = _serve_api_connection(
                        c, manager, ranking_conn_box, ranking_lock, authkey, rank_address
                    )
                    if should_stop:
                        stop_event.set()
                        try:
                            listener.close()
                        except Exception:
                            pass
                except Exception as exc:
                    log.warning("Search service: connection handler error: %s", exc)
                finally:
                    try:
                        c.close()
                    except Exception:
                        pass

            t = threading.Thread(target=_worker, daemon=True)
            t.start()

    except KeyboardInterrupt:
        log.info("Search service: interrupted, exiting.")
    finally:
        stop_event.set()
        try:
            listener.close()
        except Exception:
            pass
        if ranking_conn_box[0] is not None:
            try:
                ranking_conn_box[0].close()
            except Exception:
                pass


# ---------------------------------------------------------------------------
# Entry-point guard (§W6)
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    print("search_service.py is not meant to be run directly; use run_all.py",
          file=sys.stderr)
    sys.exit(1)
