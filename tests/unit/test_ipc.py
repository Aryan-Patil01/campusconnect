"""
tests/unit/test_ipc.py
----------------------
Tests for processcore/heartbeat.py and processcore/ipc.py.

IPC test strategy
-----------------
The round-trip test starts a real subprocess (via multiprocessing.Process)
that runs an echo server using ipc.open_listener / ipc.send_message /
ipc.recv_message.  The test process acts as the client.

The echo server function is defined at module level (not inside a test or
fixture) so that Python's 'spawn' start method on Windows can import and
pickle it without error.  The subprocess is started with
multiprocessing.Process(target=_echo_server, ...) and cleaned up in the
fixture's teardown.

Port choice: 16100 — high enough to avoid conflicts with the real service
ports defined in ipc.py (6100–6102).
"""

import time
import multiprocessing

import pytest

from processcore import heartbeat, ipc

# ---------------------------------------------------------------------------
# Echo server (module-level so 'spawn' can import it on Windows)
# ---------------------------------------------------------------------------
_TEST_ADDRESS = ("127.0.0.1", 16100)
_TEST_SECRET  = "test-secret-ipc"


# One-shot server for the wrong-authkey test (module-level for Windows spawn)
def _oneshot_server(addr, key, flag):
    """Accept one connection (which will fail its handshake), then exit."""
    listener = ipc.open_listener(addr, key)
    flag.set()
    try:
        listener.accept()
    except Exception:
        pass
    finally:
        listener.close()


def _echo_server(address, authkey, ready_flag):
    """
    Minimal echo server: accepts one connection, reflects each received
    message back with an added "echo": True field, exits when it receives
    {"type": "stop"}.

    ``ready_flag`` is a multiprocessing.Event set after the Listener is
    bound, so the client process knows it is safe to connect.
    """
    listener = ipc.open_listener(address, authkey)
    ready_flag.set()                        # tell the test the port is bound
    conn = listener.accept()
    try:
        while True:
            msg = ipc.recv_message(conn, timeout=5.0)
            if msg.get("type") == "stop":
                ipc.send_message(conn, {"type": "stopped"})
                break
            reply = dict(msg)
            reply["echo"] = True
            ipc.send_message(conn, reply)
    finally:
        conn.close()
        listener.close()


# ---------------------------------------------------------------------------
# Fixture: start / stop the echo server subprocess
# ---------------------------------------------------------------------------

@pytest.fixture
def echo_server():
    """
    Start the echo server in a subprocess and yield the (address, authkey)
    pair.  Teardown sends a stop message and joins the process.
    """
    authkey = ipc.make_authkey(_TEST_SECRET)
    ready   = multiprocessing.Event()

    proc = multiprocessing.Process(
        target=_echo_server,
        args=(_TEST_ADDRESS, authkey, ready),
        daemon=True,
    )
    proc.start()

    # Wait up to 5 s for the server to bind its port
    assert ready.wait(timeout=5), "Echo server did not become ready in time"

    yield _TEST_ADDRESS, authkey

    # Teardown: send stop and wait
    try:
        conn = ipc.open_client(_TEST_ADDRESS, authkey, timeout=2.0)
        ipc.send_message(conn, {"type": "stop"})
        ipc.recv_message(conn, timeout=2.0)
        conn.close()
    except Exception:
        pass
    proc.join(timeout=3)
    if proc.is_alive():
        proc.terminate()


# ===========================================================================
# heartbeat tests (no subprocess needed — Array works in-process too)
# ===========================================================================

class TestHeartbeat:
    def test_factory_creates_correct_length(self):
        hb = heartbeat.Heartbeats(4)
        # array should have 4 slots (accessed by index 0-3)
        for i in range(4):
            assert heartbeat.slot_value(hb, i) == 0.0

    def test_unbeaten_slot_is_stale(self):
        hb = heartbeat.Heartbeats(3)
        assert heartbeat.is_stale(hb, 0, timeout=5.0) is True

    def test_beat_makes_slot_fresh(self):
        hb = heartbeat.Heartbeats(3)
        heartbeat.beat(hb, 0)
        assert heartbeat.is_stale(hb, 0, timeout=5.0) is False

    def test_beat_updates_timestamp(self):
        hb = heartbeat.Heartbeats(3)
        heartbeat.beat(hb, 1)
        t1 = heartbeat.slot_value(hb, 1)
        # Sleep long enough that the difference survives C-double precision
        # at the magnitudes returned by time.monotonic() (~hours of uptime).
        time.sleep(0.05)
        heartbeat.beat(hb, 1)
        t2 = heartbeat.slot_value(hb, 1)
        assert t2 > t1

    def test_stale_after_timeout(self):
        hb = heartbeat.Heartbeats(2)
        heartbeat.beat(hb, 0)
        # Sleep longer than the timeout so the comparison is unambiguous
        # even at the precision of a C double (>50 ms is safely representable).
        time.sleep(0.05)
        assert heartbeat.is_stale(hb, 0, timeout=0.01) is True

    def test_independent_slots(self):
        hb = heartbeat.Heartbeats(heartbeat.N_SLOTS)
        heartbeat.beat(hb, heartbeat.SLOT_SEARCH)
        assert heartbeat.is_stale(hb, heartbeat.SLOT_SEARCH, timeout=5.0) is False
        # Other slots still unbeaten
        assert heartbeat.is_stale(hb, heartbeat.SLOT_RANKING, timeout=5.0) is True

    def test_named_constants_in_range(self):
        slots = [
            heartbeat.SLOT_INDEXER,
            heartbeat.SLOT_SEARCH,
            heartbeat.SLOT_RANKING,
            heartbeat.SLOT_WORKER_0,
            heartbeat.SLOT_WORKER_1,
            heartbeat.SLOT_EXTERNAL,
            heartbeat.SLOT_API,
        ]
        assert len(slots) == heartbeat.N_SLOTS
        assert all(0 <= s < heartbeat.N_SLOTS for s in slots)
        assert len(set(slots)) == heartbeat.N_SLOTS   # all unique


# ===========================================================================
# IPC tests (use the echo_server fixture)
# ===========================================================================

class TestIPC:
    def test_make_authkey_is_bytes(self):
        key = ipc.make_authkey("some-secret")
        assert isinstance(key, bytes)
        assert len(key) == 32

    def test_make_authkey_deterministic(self):
        assert ipc.make_authkey("x") == ipc.make_authkey("x")

    def test_make_authkey_different_secrets(self):
        assert ipc.make_authkey("a") != ipc.make_authkey("b")

    def test_make_authkey_accepts_bytes(self):
        assert ipc.make_authkey(b"raw") == ipc.make_authkey("raw")

    def test_round_trip_single_message(self, echo_server):
        address, authkey = echo_server
        conn = ipc.open_client(address, authkey)
        try:
            reply = ipc.request(conn, {"type": "ping", "id": 1})
            assert reply["type"] == "ping"
            assert reply["id"] == 1
            assert reply["echo"] is True
        finally:
            conn.close()

    def test_round_trip_multiple_messages(self, echo_server):
        address, authkey = echo_server
        conn = ipc.open_client(address, authkey)
        try:
            for i in range(5):
                reply = ipc.request(conn, {"seq": i, "payload": "hello"})
                assert reply["seq"] == i
                assert reply["echo"] is True
        finally:
            conn.close()

    def test_round_trip_preserves_nested_structure(self, echo_server):
        address, authkey = echo_server
        conn = ipc.open_client(address, authkey)
        try:
            msg = {
                "type": "search",
                "request_id": "a1f3",
                "q": "ESP32",
                "filters": {"category": None, "college": None},
                "top_k": 5,
            }
            reply = ipc.request(conn, msg)
            assert reply["type"] == "search"
            assert reply["request_id"] == "a1f3"
            assert reply["filters"]["category"] is None
            assert reply["top_k"] == 5
            assert reply["echo"] is True
        finally:
            conn.close()

    def test_recv_message_timeout_raises(self, echo_server):
        """The server only replies after receiving; polling on a fresh
        connection with a tiny timeout should raise TimeoutError."""
        address, authkey = echo_server
        conn = ipc.open_client(address, authkey)
        try:
            with pytest.raises(TimeoutError):
                # Nothing sent, so nothing to receive → must time out
                ipc.recv_message(conn, timeout=0.05)
        finally:
            conn.close()

    def test_wrong_authkey_is_refused(self):
        """
        Connecting with a mismatched authkey should be refused.
        We use _oneshot_server (module-level) so Windows 'spawn' can pickle it.
        """
        good_key = ipc.make_authkey("correct")
        bad_key  = ipc.make_authkey("wrong")
        TEST_ADDR = ("127.0.0.1", 16101)

        ready = multiprocessing.Event()
        proc = multiprocessing.Process(
            target=_oneshot_server,
            args=(TEST_ADDR, good_key, ready),
            daemon=True,
        )
        proc.start()
        assert ready.wait(timeout=5)

        with pytest.raises(Exception):
            # AuthenticationError or ConnectionResetError depending on OS
            ipc.open_client(TEST_ADDR, bad_key, timeout=2.0)

        proc.join(timeout=3)
        if proc.is_alive():
            proc.terminate()


# Guard required for Windows 'spawn' start method (§W6 in design doc)
if __name__ == "__main__":
    pytest.main([__file__, "-v"])
