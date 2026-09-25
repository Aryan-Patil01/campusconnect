"""
processcore/worker.py
---------------------
P2: Document-processing worker (§11.1, §13 step 5).

Each worker is a separate process started by the supervisor.  It
receives job messages from the dispatcher over a private duplex Pipe,
extracts and tokenizes the document, writes a spool file, and
acknowledges back over the same pipe.

Message contracts (§17.4b)
--------------------------
Inbound (from dispatcher):

    {
        "type": "job",
        "job_id": 41,
        "op": "add" | "delete",
        "doc_type": "R" | "M" | "P" | "E",
        "source_id": 45,
        "file_path": "storage/resources/2026/9c1e.pdf",   # omitted for delete
        "fields": {
            "title": "...",
            "tags": "...",
            "description": "..."
        },
        "facets": {
            "college": "LCE",
            "semester": 5,
            "subject": "Embedded Systems",
            "date": "2026-09-02"
        }
    }

Outbound (to dispatcher):

    {"type": "done",   "job_id": 41, "spool": "spool/41.json", "state": "extracted"}
    {"type": "failed", "job_id": 41, "reason": "...", "fallback": "metadata_only"}

Spool file format (§17.4b, written to data/spool/<job_id>.json):

    {
        "doc_id": "R-045",
        "op": "add",
        "len": 300,
        "tf": {
            "esp32": {"t": 1, "g": 1, "b": 5},
            ...
        },
        "facets": { ... }
    }

    Delete spool: {"doc_id": "R-045", "op": "delete"}

Text extraction (§6.2, §6.3 step 5)
-------------------------------------
This module supports:
  - TXT / MD  — read as UTF-8 (decode errors replaced)
  - PDF       — extracted via pypdf (text-layer only; scanned PDFs yield "")
  - DOCX      — extracted via python-docx
  - PPTX      — extracted via python-pptx

All other extensions → body = "" (metadata-only indexing, §6.3 failure).

The extraction helpers are importable standalone so they can be unit-tested
without spinning up the full process.

Field mapping (§12.2 table)
----------------------------
Category  title (×3)  tags (×2)           body (×1)
---------  ----------  ------------------  ----------------------------------
R          title       tags+course+subject description + extracted file text
M          title       category+cond+tags  description
P          title       tags+role skills    description
E          title       type+tags           body (event body text)

Public API (callable from tests and from the process entry point)
-----------------------------------------------------------------
process_job(msg, spool_dir, root_dir) -> dict
    Execute one job message end-to-end.  Returns the ACK dict
    ({"type":"done",...} or {"type":"failed",...}).
    Writes the spool file as a side-effect.

worker_main(hb, slot, pipe_child, worker_id, db_path, spool_dir, root_dir)
    Process entry point.  Reads jobs from pipe_child, calls process_job,
    sends the ACK back, beats the heartbeat.
    Runs until the pipe is closed (EOFError) or a KeyboardInterrupt.
"""

import json
import logging
import os
import pathlib
import sys
import time
from collections import defaultdict

from processcore import heartbeat as hb_mod
from docmind.tokenizer import tokenize

log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Document-ID helpers
# ---------------------------------------------------------------------------

_DOC_TYPE_PREFIX = {"R": "R", "M": "M", "P": "P", "E": "E"}

def _doc_id(doc_type: str, source_id: int) -> str:
    """Build a canonical doc_id such as 'R-045' (§17.5)."""
    return f"{_DOC_TYPE_PREFIX[doc_type]}-{source_id:03d}"


# ---------------------------------------------------------------------------
# Text extraction (§6.2, §6.3 step 5)
# ---------------------------------------------------------------------------

def extract_text(file_path: pathlib.Path) -> str:
    """
    Return the body text of the file, or "" if extraction fails or the
    file type is unsupported.

    Supported: .txt .md (UTF-8), .pdf (text layer), .docx, .pptx
    All failures are caught and logged; the caller proceeds with metadata-only.
    """
    if not file_path.exists():
        log.warning("extract_text: file not found: %s", file_path)
        return ""

    suffix = file_path.suffix.lower()

    try:
        if suffix in (".txt", ".md"):
            return file_path.read_text(encoding="utf-8", errors="replace")

        if suffix == ".pdf":
            return _extract_pdf(file_path)

        if suffix == ".docx":
            return _extract_docx(file_path)

        if suffix == ".pptx":
            return _extract_pptx(file_path)

    except Exception as exc:
        log.warning("extract_text failed for %s: %s", file_path, exc)

    return ""


def _extract_pdf(path: pathlib.Path) -> str:
    try:
        import pypdf  # type: ignore[import]
    except ImportError:
        log.warning("pypdf not installed — PDF body will be empty")
        return ""
    reader = pypdf.PdfReader(str(path))
    pages = reader.pages[:100]  # cap at 100 pages (§6.2)
    return "\n".join(p.extract_text() or "" for p in pages)


def _extract_docx(path: pathlib.Path) -> str:
    try:
        import docx  # type: ignore[import]
    except ImportError:
        log.warning("python-docx not installed — DOCX body will be empty")
        return ""
    doc = docx.Document(str(path))
    return "\n".join(p.text for p in doc.paragraphs)


def _extract_pptx(path: pathlib.Path) -> str:
    try:
        from pptx import Presentation  # type: ignore[import]
    except ImportError:
        log.warning("python-pptx not installed — PPTX body will be empty")
        return ""
    prs = Presentation(str(path))
    parts = []
    for slide in prs.slides:
        for shape in slide.shapes:
            if hasattr(shape, "text"):
                parts.append(shape.text)
    return "\n".join(parts)


# ---------------------------------------------------------------------------
# tf computation
# ---------------------------------------------------------------------------

def _count_tf(tokens: list[str]) -> dict[str, int]:
    """Return {term: count} for a list of tokens."""
    counts: dict[str, int] = defaultdict(int)
    for t in tokens:
        counts[t] += 1
    return dict(counts)


def _merge_tf(
    tf_title: dict[str, int],
    tf_tags: dict[str, int],
    tf_body: dict[str, int],
) -> dict[str, dict[str, int]]:
    """
    Merge three per-field term-frequency dicts into the spool format:
        {"term": {"t": tf_title, "g": tf_tags, "b": tf_body}}

    Only terms that appear in at least one field are included.
    """
    all_terms = set(tf_title) | set(tf_tags) | set(tf_body)
    return {
        term: {
            "t": tf_title.get(term, 0),
            "g": tf_tags.get(term, 0),
            "b": tf_body.get(term, 0),
        }
        for term in all_terms
    }


# ---------------------------------------------------------------------------
# Field assembly per category (§12.2 field mapping table)
# ---------------------------------------------------------------------------

def _build_fields(doc_type: str, fields: dict, body_text: str) -> tuple[str, str, str]:
    """
    Return (title_text, tags_text, body_text) ready for tokenization,
    following the §12.2 field-mapping table.

    doc_type: one of "R", "M", "P", "E"
    fields:   the "fields" sub-dict from the job message
    body_text: extracted file text (already read)
    """
    title = fields.get("title", "")
    tags  = fields.get("tags", "")
    desc  = fields.get("description", "")

    if doc_type == "R":
        tags_text = " ".join(filter(None, [
            tags,
            fields.get("course_code", ""),
            fields.get("subject", ""),
            fields.get("resource_type", ""),
        ]))
        body_combined = " ".join(filter(None, [desc, body_text]))
        return title, tags_text, body_combined

    if doc_type == "M":
        tags_text = " ".join(filter(None, [
            fields.get("category", ""),
            fields.get("condition", ""),
            tags,
        ]))
        return title, tags_text, desc

    if doc_type == "P":
        # "tags + skills from roles" — roles_skills passed as tags for now
        tags_text = " ".join(filter(None, [
            tags,
            fields.get("roles_skills", ""),
        ]))
        return title, tags_text, desc

    if doc_type == "E":
        tags_text = " ".join(filter(None, [
            fields.get("post_type", ""),
            tags,
        ]))
        # body is the event body field
        body_combined = " ".join(filter(None, [desc, body_text]))
        return title, tags_text, body_combined

    # Fallback: treat everything as body
    return title, tags, " ".join(filter(None, [desc, body_text]))


# ---------------------------------------------------------------------------
# Core job processor (testable without a real process)
# ---------------------------------------------------------------------------

def process_job(
    msg: dict,
    spool_dir: pathlib.Path,
    root_dir: pathlib.Path,
) -> dict:
    """
    Execute one job message end-to-end.

    Parameters
    ----------
    msg       : the job dict received over the pipe (§17.4b format)
    spool_dir : directory to write spool JSON files (config.SPOOL_DIR)
    root_dir  : project root used to resolve relative file_path values

    Returns
    -------
    ACK dict: {"type":"done","job_id":...,"spool":"spool/N.json","state":"extracted"}
           or {"type":"failed","job_id":...,"reason":"...","fallback":"metadata_only"}
    """
    job_id   = msg["job_id"]
    op       = msg["op"]          # "add" | "delete"
    doc_type = msg["doc_type"]    # "R" | "M" | "P" | "E"
    source_id = msg["source_id"]
    doc_id   = _doc_id(doc_type, source_id)
    facets   = msg.get("facets", {})

    spool_dir.mkdir(parents=True, exist_ok=True)
    spool_path = spool_dir / f"{job_id}.json"

    # ── delete op ────────────────────────────────────────────────────────────
    if op == "delete":
        spool = {"doc_id": doc_id, "op": "delete"}
        spool_path.write_text(json.dumps(spool), encoding="utf-8")
        rel_spool = str(spool_path.relative_to(root_dir))
        return {
            "type": "done",
            "job_id": job_id,
            "spool": rel_spool,
            "state": "extracted",
        }

    # ── add op ───────────────────────────────────────────────────────────────
    fields    = msg.get("fields", {})
    file_path = msg.get("file_path", "")

    # Step 1: extract body text from the file
    abs_file = root_dir / file_path if file_path else None
    body_text = extract_text(abs_file) if abs_file else ""

    # Step 2: assemble per-field text strings (§12.2 field mapping)
    title_text, tags_text, body_combined = _build_fields(doc_type, fields, body_text)

    # Step 3: tokenize each field
    tf_title = _count_tf(tokenize(title_text))
    tf_tags  = _count_tf(tokenize(tags_text))
    tf_body  = _count_tf(tokenize(body_combined))

    # Step 4: merge into spool tf structure
    tf = _merge_tf(tf_title, tf_tags, tf_body)

    # Step 5: total document length = all tokens across all fields
    total_len = sum(tf_title.values()) + sum(tf_tags.values()) + sum(tf_body.values())

    # Step 6: determine state
    if not tf and not body_text and not title_text:
        # Completely empty — nothing to index, but don't hard-fail
        state = "metadata_only"
    else:
        state = "extracted"

    # Write spool file
    spool: dict = {
        "doc_id": doc_id,
        "op": "add",
        "len": total_len,
        "tf": tf,
        "facets": facets,
    }
    spool_path.write_text(json.dumps(spool, ensure_ascii=False), encoding="utf-8")
    rel_spool = str(spool_path.relative_to(root_dir))

    return {
        "type": "done",
        "job_id": job_id,
        "spool": rel_spool,
        "state": state,
    }


# ---------------------------------------------------------------------------
# Process entry point (module-level for Windows spawn compatibility, §W6)
# ---------------------------------------------------------------------------

def worker_main(
    hb,
    slot: int,
    pipe_child,             # multiprocessing.Connection — child end of Pipe()
    worker_id: str,
    spool_dir: pathlib.Path,
    root_dir: pathlib.Path,
) -> None:
    """
    Worker process entry point.

    Loops:
      1. Beat the heartbeat (signals liveness to supervisor).
      2. Wait for a job message on pipe_child.
      3. Call process_job().
      4. Send the ACK back over pipe_child.

    Exits cleanly on EOFError (pipe closed by supervisor during shutdown)
    or KeyboardInterrupt.
    """
    logging.basicConfig(
        level=logging.INFO,
        format=f"%(asctime)s [{worker_id.upper()}] %(message)s",
        datefmt="%H:%M:%S",
    )
    log.info("Worker %s started (pid=%d, slot=%d)", worker_id, os.getpid(), slot)

    try:
        while True:
            hb_mod.beat(hb, slot)

            # Poll waiting for the next job (or pipe closure).
            # 1.0s timeout ensures the heartbeat stays fresh while idle.
            try:
                if not pipe_child.poll(1.0):
                    continue
                raw = pipe_child.recv_bytes()
            except EOFError:
                log.info("Worker %s: pipe closed, exiting.", worker_id)
                break

            msg = json.loads(raw.decode())

            if msg.get("type") != "job":
                log.warning("Worker %s: unexpected message type %r", worker_id, msg.get("type"))
                continue

            log.info(
                "Worker %s: processing job_id=%s op=%s doc_type=%s",
                worker_id, msg.get("job_id"), msg.get("op"), msg.get("doc_type"),
            )

            try:
                ack = process_job(msg, spool_dir, root_dir)
            except Exception as exc:
                log.exception("Worker %s: job %s failed: %s", worker_id, msg.get("job_id"), exc)
                ack = {
                    "type": "failed",
                    "job_id": msg.get("job_id"),
                    "reason": str(exc),
                    "fallback": "metadata_only",
                }

            pipe_child.send_bytes(json.dumps(ack, ensure_ascii=False).encode())
            hb_mod.beat(hb, slot)

    except KeyboardInterrupt:
        log.info("Worker %s: interrupted, exiting.", worker_id)


# ---------------------------------------------------------------------------
# Entry-point guard (§W6 — Windows spawn re-imports every module)
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    # Direct invocation is only used during manual debugging.
    # In normal operation the supervisor creates Process(target=worker_main, ...).
    print("worker.py is not meant to be run directly; start via run_all.py", file=sys.stderr)
    sys.exit(1)
