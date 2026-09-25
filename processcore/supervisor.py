"""
processcore/supervisor.py
-------------------------
P0: the supervisor process + dispatcher thread.  Implements §11.4.

Responsibilities
----------------
- Start child processes in the order specified in §11.2C:
    1. P3 Indexer   (dummy for now; real implementation later)
    2. P4 Search    (dummy)
    3. P5 Ranking   (dummy)
    4. P2 Workers   (N_WORKERS real worker_main instances)
    5. P6 External  (dummy)
    6. P1 Web/API   (dummy — uvicorn wiring in a later milestone)
- Every second: check liveness (is_alive) and heartbeat (is_stale).
- If a process is hung (stale but alive): kill it, then restart.
- If a process is dead: restart with exponential back-off (2**restarts).
- After 5 restarts within the last 60 seconds: mark it degraded.
- Print a one-line status summary every second.
- Run a dispatcher thread that polls index_jobs every 500 ms and sends
  jobs to idle workers over their private Pipes (§11.3, §11.4).
- On worker restart: requeue the dead worker's in-flight jobs (§11.5).
- On SIGINT / KeyboardInterrupt: shut down all children gracefully.

Dispatcher design (§11.3)
--------------------------
The dispatcher is a daemon thread inside P0.  It keeps a per-worker
"idle" flag and a queue of pipe parent-ends.  When a job is available
and a worker is idle, it:
  1. Claims the job from the DB (sets status='processing').
  2. Sends the job message over the worker's private Pipe.
  3. Marks the worker as busy.

A separate "ACK collector" thread reads ACKs from all worker Pipes using
multiprocessing.connection.wait(), updates the DB (extracted/failed),
and marks the worker idle again.  If the worker pipe throws an EOF the
job is requeued by the ACK collector before the supervisor restarts the
worker process.

Worker Pipes (§11.3)
--------------------
Each worker gets a pair of multiprocessing.Connection objects created
with multiprocessing.Pipe(duplex=True).  The parent end stays in P0;
the child end is passed as an argument to the worker process.  Killing
one worker never affects the pipe of another.

Dummy child targets
-------------------
Non-worker processes (Indexer, Search, Ranking, External, Web/API) still
use dummy heartbeat loops.  They will be replaced in later milestones.

All module-level functions are used as multiprocessing.Process targets
so that Python's 'spawn' start method on Windows can pickle them (§W6).

Public API
----------
main()
    Build the process table, start children, start the dispatcher thread,
    and enter the supervision loop.  Never returns normally; exits on SIGINT.
"""

import json
import logging
import multiprocessing
import multiprocessing.connection
import os
import pathlib
import sys
import threading
import time
from dataclasses import dataclass, field

import config
from datavault import db as datavault_db
from datavault.repos import jobs as jobs_repo
from processcore import heartbeat
from processcore.indexer_process import indexer_main
from processcore.ranking_service import ranking_main
from processcore.search_service import search_main
from processcore.worker import worker_main
from webverse.external.external_process import external_main

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [SUP] %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Tuning constants
# ---------------------------------------------------------------------------
HEARTBEAT_TIMEOUT   = 5.0    # seconds: stale threshold (§11.4)
MAX_RESTARTS_WINDOW = 60.0   # seconds: crash-loop detection window
MAX_RESTARTS        = 5      # restarts within the window before degraded
TICK_INTERVAL       = 1.0    # supervisor loop period (seconds)
DISPATCH_INTERVAL   = 0.5    # dispatcher poll period (seconds, §11.4)
N_WORKERS           = 2      # P2 worker count

# ---------------------------------------------------------------------------
# Web/API process target (module-level for §W6 — must be picklable)
# ---------------------------------------------------------------------------

def _api_main(hb, slot: int) -> None:
    """
    P1: start uvicorn serving webverse.app:app and beat the heartbeat on a
    background thread so the supervisor knows the web process is alive.

    This is a module-level function (not a lambda) so Python's 'spawn'
    start method on Windows can pickle it (§W6).
    """
    import threading
    import uvicorn
    from processcore import heartbeat as hb_mod

    def _beat() -> None:
        while True:
            hb_mod.beat(hb, slot)
            time.sleep(1.0)

    beater = threading.Thread(target=_beat, daemon=True, name="api-heartbeat")
    beater.start()

    uvicorn.run(
        "webverse.app:app",
        host="0.0.0.0",
        port=8000,
        log_level="info",
        # Disable uvicorn's own signal handlers so the supervisor's
        # SIGINT handler stays in control.
        use_colors=False,
    )


# ---------------------------------------------------------------------------
# Dummy child-process targets (non-worker processes, module-level for §W6)
# ---------------------------------------------------------------------------

def _dummy_healthy(hb, slot: int, beat_interval: float = 1.0) -> None:
    """Loops forever, beats every beat_interval seconds."""
    while True:
        time.sleep(beat_interval)
        heartbeat.beat(hb, slot)


def _dummy_crasher(
    hb, slot: int, beat_interval: float = 1.0, crash_after: float = 8.0
) -> None:
    """Beats normally, then sys.exit(1) after crash_after seconds."""
    start = time.monotonic()
    while True:
        if time.monotonic() - start >= crash_after:
            sys.exit(1)
        time.sleep(beat_interval)
        heartbeat.beat(hb, slot)


def _dummy_hanger(
    hb, slot: int, beat_interval: float = 1.0, hang_after: float = 8.0
) -> None:
    """Beats normally, then stops beating (but stays alive)."""
    start = time.monotonic()
    while True:
        if time.monotonic() - start < hang_after:
            heartbeat.beat(hb, slot)
        time.sleep(beat_interval)


# ---------------------------------------------------------------------------
# Process descriptor
# ---------------------------------------------------------------------------

@dataclass
class _PDesc:
    """
    Everything the supervisor needs to know about one child process.

    name          : human-readable label for logs and /health.
    slot          : heartbeat slot index (one of heartbeat.SLOT_*).
    target        : callable passed to multiprocessing.Process.
    args_factory  : callable(hb, pipe_parent) -> tuple
                    Builds the full args tuple on each (re)start.
                    pipe_parent is None for non-worker processes.
    is_worker     : True for P2 worker processes — they use the pipe.
    pipe_parent   : the supervisor's end of the duplex Pipe (workers only).
    pipe_child    : the worker's end of the duplex Pipe (workers only).
    worker_id     : stable string ID used in the job ledger (workers only).
    process       : live multiprocessing.Process (None before first start).
    restart_times : recent restart monotonic timestamps (for crash guard).
    degraded      : True after the crash-loop guard fires.
    idle          : True when the worker is not currently processing a job.
    """
    name          : str
    slot          : int
    target        : object
    args_factory  : object           # callable(hb, pipe_parent) -> tuple
    is_worker     : bool  = False
    pipe_parent   : object = None    # Connection | None
    pipe_child    : object = None    # Connection | None
    worker_id     : str   = ""
    process       : object = None    # multiprocessing.Process | None
    restart_times : list  = field(default_factory=list)
    degraded      : bool  = False
    idle          : bool  = True     # only meaningful for workers

    @property
    def restarts_last_window(self) -> int:
        now = time.monotonic()
        self.restart_times = [t for t in self.restart_times
                              if now - t <= MAX_RESTARTS_WINDOW]
        return len(self.restart_times)


# ---------------------------------------------------------------------------
# Build the process table (§11.2C order)
# ---------------------------------------------------------------------------

def _make_worker_args(hb, pipe_child, slot, worker_id):
    """Return the args tuple for a worker_main call."""
    return (
        hb,
        slot,
        pipe_child,
        worker_id,
        pathlib.Path(config.SPOOL_DIR),
        pathlib.Path(config.ROOT),
    )


def _build_process_table() -> list[_PDesc]:
    """
    Return descriptors for all child processes in §11.2C start order.

    Workers and the indexer are given real Pipes.
    P3/P4/P5 now use their real implementations.
    """
    table: list[_PDesc] = []

    # 1. P3 Indexer — real indexer_main with a private Pipe
    indexer_parent, indexer_child = multiprocessing.Pipe(duplex=True)
    table.append(_PDesc(
        name="indexer",
        slot=heartbeat.SLOT_INDEXER,
        target=indexer_main,
        args_factory=lambda hb, pipe_child: (
            hb,
            heartbeat.SLOT_INDEXER,
            pipe_child,
            pathlib.Path(config.INDEX_DIR),
            pathlib.Path(config.SPOOL_DIR),
            pathlib.Path(config.ROOT),
            pathlib.Path(config.DB_PATH),
        ),
        is_worker=False,
        pipe_parent=indexer_parent,
        pipe_child=indexer_child,
    ))

    # 2. P4 Search — real search_main (binds SERVER_ADDRESS = 127.0.0.1:6100)
    table.append(_PDesc(
        name="search",
        slot=heartbeat.SLOT_SEARCH,
        target=search_main,
        args_factory=lambda hb, _pipe: (
            hb,
            heartbeat.SLOT_SEARCH,
            pathlib.Path(config.INDEX_DIR),
        ),
    ))

    # 3. P5 Ranking — real ranking_main (binds RANKING_ADDRESS = 127.0.0.1:6101)
    table.append(_PDesc(
        name="ranking",
        slot=heartbeat.SLOT_RANKING,
        target=ranking_main,
        args_factory=lambda hb, _pipe: (
            hb,
            heartbeat.SLOT_RANKING,
        ),
    ))

    # 4. P2 Workers — real worker_main with private Pipes
    worker_slots = [heartbeat.SLOT_WORKER_0, heartbeat.SLOT_WORKER_1]
    for i in range(N_WORKERS):
        slot = worker_slots[i]
        parent_conn, child_conn = multiprocessing.Pipe(duplex=True)
        worker_id = f"worker-{i}"
        table.append(_PDesc(
            name=worker_id,
            slot=slot,
            target=worker_main,
            args_factory=lambda hb, pipe_child, _slot=slot, _wid=worker_id: (
                _make_worker_args(hb, pipe_child, _slot, _wid)
            ),
            is_worker=True,
            pipe_parent=parent_conn,
            pipe_child=child_conn,
            worker_id=worker_id,
        ))

    # 5. P6 External — real external_main (YouTube / web search, §10.2)
    table.append(_PDesc(
        name="external",
        slot=heartbeat.SLOT_EXTERNAL,
        target=external_main,
        args_factory=lambda hb, _pipe: (
            hb,
            heartbeat.SLOT_EXTERNAL,
            str(config.DB_PATH),
        ),
    ))

    # 6. P1 Web/API — real uvicorn server via _api_main
    table.append(_PDesc(
        name="api",
        slot=heartbeat.SLOT_API,
        target=_api_main,
        args_factory=lambda hb, _pipe: (hb, heartbeat.SLOT_API),
    ))

    return table


# ---------------------------------------------------------------------------
# Supervisor helpers
# ---------------------------------------------------------------------------

def _start(desc: _PDesc, hb) -> None:
    """Spawn a new Process for desc and record it."""
    # For workers the args_factory returns a tuple; unwrap it so Process
    # receives individual positional args.
    args = desc.args_factory(hb, desc.pipe_child)
    if isinstance(args, tuple) and len(args) == 1 and isinstance(args[0], tuple):
        args = args[0]  # unwrap single-tuple wrapper from lambda
    proc = multiprocessing.Process(
        target=desc.target,
        args=args,
        name=desc.name,
        daemon=True,
    )
    proc.start()
    desc.process = proc
    log.info("STARTED  %s  pid=%d", desc.name, proc.pid)


def _restart(desc: _PDesc, hb) -> None:
    """
    Kill (if alive), apply back-off, requeue lost jobs, then restart.
    Back-off: 2**recent_restarts seconds, capped at 30 s.
    Marks degraded after MAX_RESTARTS within MAX_RESTARTS_WINDOW.
    """
    if desc.restarts_last_window >= MAX_RESTARTS:
        if not desc.degraded:
            log.warning(
                "DEGRADED %s — %d restarts in %.0fs; will not restart again "
                "until the window expires",
                desc.name, MAX_RESTARTS, MAX_RESTARTS_WINDOW,
            )
            desc.degraded = True
        return

    desc.degraded = False

    # Kill any lingering process
    if desc.process is not None and desc.process.is_alive():
        log.info("KILLING  %s  pid=%d (hung)", desc.name, desc.process.pid)
        desc.process.kill()
        desc.process.join(timeout=2)

    # Requeue in-flight jobs that were owned by this worker (§11.5)
    if desc.is_worker and desc.worker_id:
        try:
            with datavault_db.get_connection() as conn:
                n = jobs_repo.requeue_lost(conn, desc.worker_id)
            if n:
                log.info("REQUEUED %d lost job(s) from %s", n, desc.worker_id)
        except Exception as exc:
            log.warning("Could not requeue lost jobs for %s: %s", desc.name, exc)

    # Mark worker as idle again (it will receive new jobs after restart)
    if desc.is_worker:
        desc.idle = True

    # Back-off before restarting
    backoff = min(2 ** desc.restarts_last_window, 30)
    if backoff > 0:
        log.info("BACKOFF  %s  sleeping %.1fs", desc.name, backoff)
        time.sleep(backoff)

    # Reset the heartbeat slot
    hb[desc.slot] = heartbeat._UNBEATEN

    desc.restart_times.append(time.monotonic())
    _start(desc, hb)


def _status_line(descs: list[_PDesc], hb) -> str:
    """Build a compact one-line status summary."""
    parts = []
    for d in descs:
        if d.degraded:
            state = "DEGRADED"
        elif d.process is None:
            state = "PENDING"
        elif not d.process.is_alive():
            state = "DEAD"
        elif heartbeat.is_stale(hb, d.slot, HEARTBEAT_TIMEOUT):
            age = time.monotonic() - heartbeat.slot_value(hb, d.slot)
            state = f"STALE({age:.0f}s)"
        else:
            state = "ok"
        parts.append(f"{d.name}={state}")
    return "  ".join(parts)


# ---------------------------------------------------------------------------
# Dispatcher (runs as a daemon thread inside P0, §11.1 "dispatcher thread")
# ---------------------------------------------------------------------------

def _fetch_source_row(conn, doc_type: str, source_id: int) -> dict:
    """
    Pull fields and facets for a job from the appropriate source table.
    Returns a dict with 'fields' and 'facets' sub-dicts ready for the
    job message (§17.4b).
    """
    fields: dict = {}
    facets: dict = {}

    if doc_type == "R":
        row = conn.execute(
            "SELECT r.*, c.short_name AS college_short "
            "FROM resources r "
            "LEFT JOIN colleges c ON c.id = r.college_id "
            "WHERE r.id = ?",
            (source_id,),
        ).fetchone()
        if row:
            row = dict(row)
            fields = {
                "title":         row.get("title", ""),
                "tags":          row.get("tags", "") or "",
                "description":   row.get("description", "") or "",
                "course_code":   row.get("course_code", "") or "",
                "subject":       row.get("subject", "") or "",
                "resource_type": row.get("resource_type", ""),
            }
            facets = {
                "college":    row.get("college_short", ""),
                "semester":   row.get("semester"),
                "subject":    row.get("subject", "") or "",
                "department": row.get("department", "") or "",
                "date":       row.get("created_at", "")[:10],
            }

    elif doc_type == "M":
        row = conn.execute(
            "SELECT l.*, c.short_name AS college_short "
            "FROM listings l "
            "LEFT JOIN colleges c ON c.id = l.college_id "
            "WHERE l.id = ?",
            (source_id,),
        ).fetchone()
        if row:
            row = dict(row)
            fields = {
                "title":       row.get("title", ""),
                "tags":        row.get("tags", "") or "",
                "description": row.get("description", "") or "",
                "category":    row.get("category", ""),
                "condition":   row.get("condition", ""),
            }
            facets = {
                "college":   row.get("college_short", ""),
                "price_inr": row.get("price_inr", 0),
                "condition": row.get("condition", ""),
                "state":     row.get("status", "active"),
            }

    elif doc_type == "P":
        row = conn.execute(
            "SELECT tp.*, c.short_name AS college_short "
            "FROM team_posts tp "
            "LEFT JOIN colleges c ON c.id = tp.college_id "
            "WHERE tp.id = ?",
            (source_id,),
        ).fetchone()
        if row:
            row = dict(row)
            fields = {
                "title":       row.get("title", ""),
                "tags":        row.get("tags", "") or "",
                "description": row.get("description", "") or "",
            }
            facets = {
                "college": row.get("college_short", ""),
                "state":   row.get("status", "open"),
                "type":    row.get("post_type", ""),
                "date":    row.get("created_at", "")[:10],
            }

    elif doc_type == "E":
        row = conn.execute(
            "SELECT * FROM events WHERE id = ?",
            (source_id,),
        ).fetchone()
        if row:
            row = dict(row)
            fields = {
                "title":     row.get("title", ""),
                "tags":      row.get("tags", "") or "",
                "description": row.get("body", "") or "",
                "post_type": row.get("post_type", ""),
            }
            facets = {
                "date":      row.get("event_date", "") or "",
                "type":      row.get("post_type", ""),
            }

    return {"fields": fields, "facets": facets}


def _build_job_msg(job: dict, conn) -> dict:
    """
    Build the full dispatcher→worker message (§17.4b) for a job row.
    """
    doc_type  = job["doc_type"]
    source_id = job["source_id"]
    op        = job["op"]

    msg: dict = {
        "type":      "job",
        "job_id":    job["id"],
        "op":        op,
        "doc_type":  doc_type,
        "source_id": source_id,
    }

    if op == "add":
        # Resolve the file path (only resources have a file stored on disk)
        if doc_type == "R":
            row = conn.execute(
                "SELECT file_path FROM resources WHERE id = ?", (source_id,)
            ).fetchone()
            if row:
                msg["file_path"] = dict(row)["file_path"]

        extra = _fetch_source_row(conn, doc_type, source_id)
        msg["fields"] = extra["fields"]
        msg["facets"] = extra["facets"]

    return msg


class _Dispatcher(threading.Thread):
    """
    Daemon thread that polls the job ledger and dispatches jobs to idle
    workers over their private Pipes.  ACKs are collected on the same
    thread to keep the logic self-contained and avoid cross-thread
    pipe sharing.

    The thread holds no state that would be lost on crash: the ledger is
    the single source of truth (§11.1 "it keeps no unique state").
    """

    def __init__(
        self,
        worker_descs: list[_PDesc],
        indexer_pipe,            # parent end of the indexer's Pipe
    ) -> None:
        super().__init__(name="dispatcher", daemon=True)
        # Only the worker _PDesc objects; filtered from the full table.
        self._workers: list[_PDesc] = worker_descs
        # Pipe to P3 — used to forward spool paths after worker ACKs (§17.4b)
        self._indexer_pipe = indexer_pipe

    def run(self) -> None:
        log.info("Dispatcher thread started.")
        while True:
            try:
                self._tick()
            except Exception as exc:
                log.exception("Dispatcher tick failed: %s", exc)
            time.sleep(DISPATCH_INTERVAL)

    def _tick(self) -> None:
        """One dispatcher cycle: collect ACKs, then dispatch pending jobs."""
        self._collect_acks()
        self._dispatch()

    def _collect_acks(self) -> None:
        """
        Read any available ACKs from worker pipes using
        multiprocessing.connection.wait() with timeout=0 (non-blocking).

        For each ACK:
          - If "done": update the job to 'extracted' in the ledger.
          - If "failed": call mark_failed (which may reset to 'pending'
            for retry, or set 'failed' after MAX_ATTEMPTS).
        Mark the worker idle in both cases.
        """
        ready_pipes = [d.pipe_parent for d in self._workers
                       if d.pipe_parent is not None and not d.idle]
        if not ready_pipes:
            return

        # wait() with timeout=0 returns immediately with whatever is ready
        readable = multiprocessing.connection.wait(ready_pipes, timeout=0)

        for pipe in readable:
            # Find which worker this pipe belongs to
            desc = next(
                (d for d in self._workers if d.pipe_parent is pipe), None
            )
            if desc is None:
                continue

            try:
                raw = pipe.recv_bytes()
                ack = json.loads(raw.decode())
            except EOFError:
                # Worker died mid-job; the supervisor will restart it and
                # requeue via requeue_lost.  Just mark idle here.
                log.warning(
                    "Dispatcher: pipe EOF from %s — worker died during job",
                    desc.name,
                )
                desc.idle = True
                continue
            except Exception as exc:
                log.warning("Dispatcher: bad ACK from %s: %s", desc.name, exc)
                desc.idle = True
                continue

            job_id = ack.get("job_id")
            ack_type = ack.get("type")

            try:
                with datavault_db.get_connection() as conn:
                    if ack_type == "done":
                        spool_path = ack.get("spool", "")
                        jobs_repo.mark_extracted(conn, job_id, spool_path)
                        log.info(
                            "Dispatcher: job %s extracted → %s",
                            job_id, spool_path,
                        )
                        # Forward spool to P3 indexer (§17.4b contract)
                        try:
                            index_msg = {
                                "type":   "index",
                                "job_id": job_id,
                                "spool":  spool_path,
                            }
                            self._indexer_pipe.send_bytes(
                                json.dumps(index_msg, ensure_ascii=False).encode()
                            )
                        except Exception as idx_exc:
                            log.warning(
                                "Dispatcher: could not forward job %s to indexer: %s",
                                job_id, idx_exc,
                            )
                    else:
                        jobs_repo.mark_failed(
                            conn, job_id, ack.get("reason", "unknown")
                        )
                        log.warning(
                            "Dispatcher: job %s failed: %s (fallback=%s)",
                            job_id, ack.get("reason"), ack.get("fallback"),
                        )
            except Exception as exc:
                log.warning(
                    "Dispatcher: could not update ledger for job %s: %s",
                    job_id, exc,
                )

            desc.idle = True

    def _dispatch(self) -> None:
        """
        Claim one pending job per idle worker and send it over the Pipe.
        """
        for desc in self._workers:
            if not desc.idle:
                continue
            if desc.process is None or not desc.process.is_alive():
                # Worker is not running — don't claim or dispatch
                continue

            try:
                with datavault_db.get_connection() as conn:
                    claimed = jobs_repo.claim(conn, desc.worker_id, limit=1)
                    if not claimed:
                        continue
                    job = claimed[0]
                    msg = _build_job_msg(job, conn)
            except Exception as exc:
                log.warning("Dispatcher: could not claim job for %s: %s", desc.name, exc)
                continue

            try:
                desc.pipe_parent.send_bytes(
                    json.dumps(msg, ensure_ascii=False).encode()
                )
                desc.idle = False
                log.info(
                    "Dispatcher: job %s → %s (op=%s doc_type=%s source_id=%s)",
                    job["id"], desc.name, job["op"], job["doc_type"], job["source_id"],
                )
            except Exception as exc:
                # Pipe broken — requeue and let the supervisor restart the worker
                log.warning(
                    "Dispatcher: pipe send failed for %s, requeueing job %s: %s",
                    desc.name, job["id"], exc,
                )
                try:
                    with datavault_db.get_connection() as conn:
                        jobs_repo.mark_failed(conn, job["id"], f"pipe send failed: {exc}")
                except Exception:
                    pass


# ---------------------------------------------------------------------------
# Main supervisor loop
# ---------------------------------------------------------------------------

def main() -> None:
    """
    Build the process table, start children in §11.2C order, start the
    dispatcher thread, and supervise.
    Blocks until SIGINT / KeyboardInterrupt, then shuts down cleanly.
    """
    hb = heartbeat.Heartbeats()
    descs = _build_process_table()

    log.info("Supervisor starting — pid=%d", os.getpid())

    # Start all processes in §11.2C order
    for desc in descs:
        _start(desc, hb)
        time.sleep(0.1)   # small stagger

    log.info("All processes started.")

    # Start the dispatcher thread (workers + indexer pipe)
    worker_descs = [d for d in descs if d.is_worker]
    indexer_desc = next(d for d in descs if d.name == "indexer")
    dispatcher = _Dispatcher(worker_descs, indexer_desc.pipe_parent)
    dispatcher.start()
    log.info("Dispatcher thread started.")

    try:
        while True:
            time.sleep(TICK_INTERVAL)

            for desc in descs:
                if desc.degraded:
                    if desc.restarts_last_window < MAX_RESTARTS:
                        log.info("RECOVERED %s — crash-loop window cleared", desc.name)
                        desc.degraded = False
                    continue

                proc = desc.process
                dead  = proc is not None and not proc.is_alive()
                stale = heartbeat.is_stale(hb, desc.slot, HEARTBEAT_TIMEOUT)
                hung  = stale and not dead

                if hung:
                    log.warning(
                        "HUNG     %s  pid=%d — no heartbeat for >%.0fs",
                        desc.name, proc.pid, HEARTBEAT_TIMEOUT,
                    )
                    _restart(desc, hb)
                elif dead:
                    exit_code = proc.exitcode if proc else "?"
                    log.warning(
                        "DEAD     %s  pid=%d  exitcode=%s",
                        desc.name, proc.pid if proc else 0, exit_code,
                    )
                    _restart(desc, hb)

            log.info("STATUS   %s", _status_line(descs, hb))

    except KeyboardInterrupt:
        log.info("SIGINT received — shutting down.")

    finally:
        _shutdown(descs)


def _shutdown(descs: list[_PDesc]) -> None:
    """Terminate all live children gracefully, then join."""
    for desc in descs:
        proc = desc.process
        if proc is not None and proc.is_alive():
            log.info("STOPPING %s  pid=%d", desc.name, proc.pid)
            proc.terminate()
    for desc in descs:
        proc = desc.process
        if proc is not None:
            proc.join(timeout=3)
            if proc.is_alive():
                proc.kill()
    log.info("All processes stopped.")


# ---------------------------------------------------------------------------
# Entry-point guard (§W6)
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    main()
