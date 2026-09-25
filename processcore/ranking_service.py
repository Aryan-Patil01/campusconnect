"""
processcore/ranking_service.py
-------------------------------
P5: The ranking process (§11.1, §12.5, §17.4b).

Responsibilities
----------------
1. Open a Listener on ipc.RANKING_ADDRESS.
2. Accept one persistent connection from P4 (Search).
3. For every incoming "rank" message (§17.4b Search→Ranking contract):
     a. Delegate to scoring.rank_candidates() — BM25F-lite per category.
     b. Return {"request_id": ..., "groups": {...}} to P4.
4. Beat the heartbeat every iteration.
5. If P4 reconnects (EOFError / disconnect), accept a new connection.

This process is fully stateless — it holds no index data and no DB
connections.  A restart is instant and has zero side-effects (§11.5).

Message contracts (§17.4b)
---------------------------
Inbound "rank" from P4:
    {"type": "rank",
     "request_id": "a1f3",
     "terms":      ["esp32"],
     "top_k":      5,
     "stats": {"R": {"N": 60, "avgdl": 450}, ...},
     "df":    {"R": {"esp32": 5}, ...},
     "candidates": [
         {"doc_id": "R-012", "len": 520, "state": "open",
          "tf": {"esp32": [1, 1, 14]}}
     ]}

Reply to P4:
    {"request_id": "a1f3",
     "groups": {
         "R": {"total": 5, "items": [{"doc_id": "R-012", "score": 4.945}]},
         "M": {"total": 3, "items": [...]},
         "P": {"total": 3, "items": [...]},
         "E": {"total": 3, "items": [...]}
     }}

Error reply (on unexpected exceptions):
    {"request_id": "...", "error": "<message>"}

Public API
----------
handle_rank(msg) -> dict
    Execute one rank message and return the reply.
    Pure function — testable without a running process.

ranking_main(hb, slot)
    Process entry point.
"""

import json
import logging
import os
import sys
import time
from typing import Optional

from processcore import heartbeat as hb_mod
from processcore import ipc
from processcore.scoring import rank_candidates

log = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Core handler — pure function, testable without a process
# ---------------------------------------------------------------------------

def handle_rank(msg: dict) -> dict:
    """
    Score and rank candidates from a §17.4b "rank" message.

    Parameters
    ----------
    msg : the inbound rank dict from P4

    Returns
    -------
    {"request_id": ..., "groups": {...}}
    or {"request_id": ..., "error": "<message>"} on failure
    """
    request_id = msg.get("request_id", "")

    try:
        candidates = msg.get("candidates", [])
        terms      = msg.get("terms", [])
        stats      = msg.get("stats", {})
        df         = msg.get("df", {})
        top_k      = int(msg.get("top_k") or 5)

        groups = rank_candidates(candidates, terms, stats, df, top_k)

        return {
            "request_id": request_id,
            "groups":     groups,
        }

    except Exception as exc:
        log.exception("handle_rank: error for request_id=%r: %s", request_id, exc)
        return {
            "request_id": request_id,
            "error":      str(exc),
        }


# ---------------------------------------------------------------------------
# Process entry point (module-level for Windows spawn, §W6)
# ---------------------------------------------------------------------------

def ranking_main(hb, slot: int) -> None:
    """
    Ranking process (P5) entry point.

    1. Open ipc.Listener on RANKING_ADDRESS.
    2. Accept connection from P4 (blocks until connected).
    3. Loop: beat → poll → handle "rank" message → send reply.
    4. On EOFError/disconnect: accept a new connection.
    """
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [RANKING] %(message)s",
        datefmt="%H:%M:%S",
    )
    log.info("Ranking service starting (pid=%d, slot=%d)", os.getpid(), slot)

    import config
    authkey  = ipc.make_authkey(config.IPC_SECRET)
    listener = ipc.open_listener(ipc.RANKING_ADDRESS, authkey)
    log.info("Ranking service listening on %s:%d", *ipc.RANKING_ADDRESS)

    hb_mod.beat(hb, slot)

    try:
        while True:
            # Wait for P4 to connect (or reconnect after a restart)
            log.info("Ranking service: waiting for Search (P4) to connect…")
            conn = listener.accept()
            log.info("Ranking service: P4 connected")

            try:
                _serve_connection(hb, slot, conn)
            except Exception as exc:
                log.warning("Ranking service: connection error: %s", exc)
            finally:
                try:
                    conn.close()
                except Exception:
                    pass

    except KeyboardInterrupt:
        log.info("Ranking service: interrupted, exiting.")
    finally:
        try:
            listener.close()
        except Exception:
            pass


def _serve_connection(hb, slot: int, conn) -> None:
    """
    Serve ranking requests on one open connection until it closes.
    """
    while True:
        hb_mod.beat(hb, slot)

        # Poll with a 1-second timeout so the heartbeat stays fresh
        if not conn.poll(1.0):
            continue

        try:
            raw = conn.recv_bytes()
        except EOFError:
            log.info("Ranking service: P4 disconnected")
            return

        msg = json.loads(raw.decode())

        if msg.get("type") != "rank":
            log.warning("Ranking service: unexpected message type %r", msg.get("type"))
            continue

        reply = handle_rank(msg)
        conn.send_bytes(json.dumps(reply, ensure_ascii=False).encode())
        hb_mod.beat(hb, slot)


# ---------------------------------------------------------------------------
# Entry-point guard (§W6)
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    print("ranking_service.py is not meant to be run directly; use run_all.py",
          file=sys.stderr)
    sys.exit(1)
