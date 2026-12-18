"""
processcore/ipc.py
------------------
Request/reply IPC helpers using multiprocessing.connection.

Design (§11.3)
--------------
The API → Search, Search → Ranking, and API → External paths all use the
same pattern: a **Listener** (server) binds to a localhost TCP port and
accepts one persistent connection; a **Client** connects to it and issues
synchronous request/reply exchanges.

Why not multiprocessing.Queue?
  A Queue that is shared between processes can deadlock if the consuming
  process is killed while blocked on a get().  A private Listener/Client
  connection avoids this: a restarted server just binds a new Listener and
  the client reconnects; there is no shared lock to corrupt.

Messages
--------
All messages are Python dicts serialised with the standard library ``json``
module and then sent as UTF-8–encoded bytes.  Using JSON (rather than
pickle) keeps the wire format human-readable and avoids the security risks
of unpickling untrusted data.

Public API
----------
make_authkey(secret: str | bytes) -> bytes
    Derive a fixed authkey from a shared secret string.  Both ends must use
    the same authkey or the connection is refused.

open_listener(address, authkey) -> multiprocessing.connection.Listener
    Bind a Listener on ``address`` (a (host, port) tuple).
    The caller must call ``listener.accept()`` to get a Connection.

open_client(address, authkey, *, timeout=5.0) -> multiprocessing.connection.Connection
    Connect to a Listener at ``address``.  Retries for up to ``timeout``
    seconds to allow the server process a moment to start.

send_message(conn, msg: dict) -> None
    Serialise ``msg`` as JSON and send it over ``conn``.

recv_message(conn, *, timeout=2.0) -> dict
    Poll ``conn`` for up to ``timeout`` seconds, then receive and
    deserialise a JSON message.
    Raises TimeoutError if no message arrives within the timeout.
    Raises EOFError if the connection was closed by the remote end.

request(conn, msg: dict, *, timeout=2.0) -> dict
    Convenience: send_message + recv_message in one call.
    This is the canonical pattern used by P1→P4, P4→P5, and P1→P6.

SERVER_ADDRESS
    Default (host, port) used by the search service.  Override via the
    address parameter for other services.

Typical server-side loop::

    listener = ipc.open_listener(ipc.SERVER_ADDRESS, authkey)
    conn = listener.accept()
    while True:
        msg = ipc.recv_message(conn)
        reply = handle(msg)
        ipc.send_message(conn, reply)

Typical client-side call::

    conn = ipc.open_client(ipc.SERVER_ADDRESS, authkey)
    reply = ipc.request(conn, {"type": "search", "q": "esp32"})
"""

import hashlib
import json
import time
from multiprocessing.connection import Listener, Client

# ---------------------------------------------------------------------------
# Default service addresses (host, port)
# ---------------------------------------------------------------------------
SERVER_ADDRESS   = ("127.0.0.1", 6100)  # P4 Search service
RANKING_ADDRESS  = ("127.0.0.1", 6101)  # P5 Ranking service
EXTERNAL_ADDRESS = ("127.0.0.1", 6102)  # P6 External-search service
INDEXER_ADDRESS  = ("127.0.0.1", 6103)  # P3 Indexer control/commit IPC


# ---------------------------------------------------------------------------
# Auth key
# ---------------------------------------------------------------------------

def make_authkey(secret: str | bytes = "campusconnect-ipc") -> bytes:
    """
    Derive a 32-byte HMAC-style authkey from ``secret``.

    multiprocessing.connection uses the authkey for a digest-based challenge–
    response handshake.  Both ends must use identical bytes.  Deriving the
    key from a string makes configuration easier than managing raw bytes.
    """
    if isinstance(secret, str):
        secret = secret.encode()
    return hashlib.sha256(secret).digest()


# ---------------------------------------------------------------------------
# Listener / Client factories
# ---------------------------------------------------------------------------

def open_listener(
    address: tuple[str, int],
    authkey: bytes,
) -> Listener:
    """
    Bind and return a multiprocessing.connection.Listener on ``address``.

    The listener is TCP-based (the 'AF_INET' family is chosen automatically
    for a (host, port) address tuple).  The caller is responsible for calling
    ``listener.accept()`` to block until a client connects.

    Example::

        listener = open_listener(SERVER_ADDRESS, authkey)
        conn = listener.accept()   # blocks until client connects
    """
    return Listener(address, authkey=authkey)


def open_client(
    address: tuple[str, int],
    authkey: bytes,
    *,
    timeout: float = 5.0,
) -> object:
    """
    Connect to a Listener at ``address``, retrying until ``timeout`` seconds
    have elapsed.

    The retry loop gives the server process a moment to bind its Listener
    before the client tries to connect — useful during startup sequencing
    (§11.4: P1 starts last so the search service is ready first).

    Returns a multiprocessing.connection.Connection on success.
    Raises ConnectionRefusedError if the server is still not up after
    ``timeout`` seconds.
    """
    deadline = time.monotonic() + timeout
    delay = 0.05
    last_exc: Exception = ConnectionRefusedError("server did not start")
    while time.monotonic() < deadline:
        try:
            return Client(address, authkey=authkey)
        except (ConnectionRefusedError, OSError) as exc:
            last_exc = exc
            time.sleep(delay)
            delay = min(delay * 2, 0.5)   # exponential back-off, cap at 0.5 s
    raise last_exc


# ---------------------------------------------------------------------------
# Message send / receive
# ---------------------------------------------------------------------------

def send_message(conn, msg: dict) -> None:
    """
    Serialise ``msg`` as JSON and send it over ``conn``.

    multiprocessing.connection.send_bytes() delivers the entire payload
    atomically, so no framing is needed.
    """
    conn.send_bytes(json.dumps(msg, ensure_ascii=False).encode())


def recv_message(conn, *, timeout: float = 2.0) -> dict:
    """
    Wait up to ``timeout`` seconds for a message on ``conn``, then receive
    and deserialise it.

    Uses ``conn.poll(timeout)`` as required by §11.3 ("timeouts via
    poll()") rather than blocking unconditionally on recv().

    Raises
    ------
    TimeoutError   if no message arrives within ``timeout`` seconds.
    EOFError       if the remote end closed the connection.
    json.JSONDecodeError  if the payload is not valid JSON.
    """
    if not conn.poll(timeout):
        raise TimeoutError(
            f"No IPC message received within {timeout} s"
        )
    raw = conn.recv_bytes()
    return json.loads(raw.decode())


# ---------------------------------------------------------------------------
# Convenience: request/reply in one call
# ---------------------------------------------------------------------------

def request(conn, msg: dict, *, timeout: float = 2.0) -> dict:
    """
    Send ``msg`` and return the reply, applying ``timeout`` to the recv half.

    This is the canonical pattern for P1→P4, P4→P5, and P1→P6:

        reply = ipc.request(search_conn, {"type": "search", "q": "esp32"})

    The caller must hold the connection open between calls (one persistent
    connection per service pair, not one connection per request).
    """
    send_message(conn, msg)
    return recv_message(conn, timeout=timeout)


def send_to_indexer(
    msg: dict,
    *,
    address: tuple[str, int] | None = None,
    authkey: bytes | None = None,
    timeout: float = 2.0,
) -> dict:
    """
    Send a one-shot control message (such as {"type": "commit"}) to P3 Indexer
    and return its reply.
    """
    import config

    addr = address or INDEXER_ADDRESS
    key = authkey or make_authkey(config.IPC_SECRET)
    conn = open_client(addr, key, timeout=timeout)
    try:
        return request(conn, msg, timeout=timeout)
    finally:
        try:
            conn.close()
        except Exception:
            pass
