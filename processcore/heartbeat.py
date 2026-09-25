"""
processcore/heartbeat.py
------------------------
Thin wrapper around multiprocessing.Array('d', N) for liveness tracking.

Design (§11.3, §11.4)
---------------------
Each child process has one slot in a shared-memory array of doubles.  The
slot contains the last ``time.monotonic()`` timestamp written by that child.
Because each slot is written by exactly one process, no lock is needed.

The supervisor reads every slot every second and calls ``is_stale()`` to
decide whether a child is hung.

Public API
----------
Heartbeats(n)
    Create a new heartbeat array for ``n`` processes.
    Wraps multiprocessing.Array('d', n) so it can be passed to child
    processes as a constructor argument.

beat(hb, slot)
    Write the current monotonic time into slot ``slot``.
    Called by the child process itself inside its work loop:
        while True:
            do_work()
            heartbeat.beat(hb, my_slot)

is_stale(hb, slot, timeout=5.0)
    Return True if the slot has not been updated within ``timeout`` seconds.
    Called by the supervisor.

slot_value(hb, slot)
    Return the raw timestamp stored in the slot (useful for /health output).

SLOT_* constants
    Named slot indices for each of the six child processes (P1–P6).
    P0 (supervisor) does not need a heartbeat slot.
"""

import time
from multiprocessing import Array

# ---------------------------------------------------------------------------
# Named slot indices (P0 is the supervisor and monitors the others)
# ---------------------------------------------------------------------------
SLOT_INDEXER  = 0   # P3
SLOT_SEARCH   = 1   # P4
SLOT_RANKING  = 2   # P5
SLOT_WORKER_0 = 3   # P2 worker #0
SLOT_WORKER_1 = 4   # P2 worker #1
SLOT_EXTERNAL = 5   # P6
SLOT_API      = 6   # P1

N_SLOTS = 7         # total heartbeat slots

# Sentinel value written at slot creation so is_stale() is True until the
# first beat() call.  0.0 is safely in the past for any reasonable monotonic
# clock value (monotonic clocks start near 0.0 only at boot, and the
# supervisor always starts after boot).
_UNBEATEN = 0.0


# ---------------------------------------------------------------------------
# Factory
# ---------------------------------------------------------------------------

def Heartbeats(n: int = N_SLOTS):
    """
    Create and return a multiprocessing.Array('d', n) initialised to
    _UNBEATEN so every slot appears stale until the first beat().

    The returned Array can be passed to child Process constructors as an
    argument; multiprocessing handles the shared-memory inheritance.

    Example::

        hb = heartbeat.Heartbeats()
        p = multiprocessing.Process(target=worker_main, args=(hb, SLOT_SEARCH))
        p.start()
    """
    arr = Array("d", n)
    for i in range(n):
        arr[i] = _UNBEATEN
    return arr


# ---------------------------------------------------------------------------
# Child-side: write
# ---------------------------------------------------------------------------

def beat(hb, slot: int) -> None:
    """
    Update slot ``slot`` with the current monotonic timestamp.

    Called by the child process at the end of each work iteration so the
    supervisor knows it is still alive and responsive.

    Parameters
    ----------
    hb   : multiprocessing.Array('d', ...)  returned by Heartbeats()
    slot : int  — one of the SLOT_* constants
    """
    hb[slot] = time.monotonic()


# ---------------------------------------------------------------------------
# Supervisor-side: read
# ---------------------------------------------------------------------------

def is_stale(hb, slot: int, timeout: float = 5.0) -> bool:
    """
    Return True if slot ``slot`` has not been updated within ``timeout``
    seconds (default 5 s, matching §11.4).

    A slot that was never beaten (value == _UNBEATEN) is always stale.

    Parameters
    ----------
    hb      : multiprocessing.Array('d', ...)
    slot    : int
    timeout : float  seconds
    """
    last = hb[slot]
    if last == _UNBEATEN:
        return True
    return (time.monotonic() - last) > timeout


def slot_value(hb, slot: int) -> float:
    """Return the raw monotonic timestamp stored in slot ``slot``."""
    return hb[slot]
