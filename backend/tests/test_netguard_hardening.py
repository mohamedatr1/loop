"""DNS-pool bounds, resolver deadline, slow-write stage timeout (real sockets)."""
import os, socket, sys, threading, time
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import httpx
import pytest

from app import netguard
from app.netguard import BoundedHTTPError, PinnedTransport, _resolve_with_deadline


def test_dns_pool_bounds_concurrency(monkeypatch):
    lock = threading.Lock()
    state = {"cur": 0, "max": 0}

    def slow_resolve(host, port):
        with lock:
            state["cur"] += 1
            state["max"] = max(state["max"], state["cur"])
        time.sleep(0.4)
        with lock:
            state["cur"] -= 1
        return ["93.184.216.34"]

    monkeypatch.setattr(netguard, "_resolve_all", slow_resolve)
    outcomes = {"ok": 0, "capacity": 0, "other": 0}
    olock = threading.Lock()

    def attempt(i):
        try:
            ips = _resolve_with_deadline(f"h{i}.test", 443, time.monotonic() + 15)
            assert ips == ["93.184.216.34"]
            with olock: outcomes["ok"] += 1
        except BoundedHTTPError as e:
            with olock:
                if "capacity" in str(e): outcomes["capacity"] += 1
                else: outcomes["other"] += 1
        except Exception:
            with olock: outcomes["other"] += 1

    threads = [threading.Thread(target=attempt, args=(i,)) for i in range(40)]
    t0 = time.time()
    for t in threads: t.start()
    for t in threads: t.join(timeout=30)
    assert time.time() - t0 < 25
    assert state["max"] <= netguard._DNS_WORKERS, f"resolver concurrency {state['max']} exceeded pool bound"
    assert outcomes["ok"] >= 8  # pool did the work
    assert outcomes["capacity"] >= 1  # excess rejected fast, not queued unboundedly
    assert outcomes["other"] == 0


def test_dns_deadline_and_pool_recovery(monkeypatch):
    calls = {"n": 0}
    real_sleep = time.sleep

    def flaky(host, port):
        calls["n"] += 1
        if calls["n"] == 1:
            real_sleep(5)
        return ["93.184.216.34"]

    monkeypatch.setattr(netguard, "_resolve_all", flaky)
    t0 = time.time()
    with pytest.raises(BoundedHTTPError) as ei:
        _resolve_with_deadline("slow.test", 443, time.monotonic() + 0.5)
    assert "deadline" in str(ei.value)
    assert time.time() - t0 < 3
    # pool not wedged: next resolution (fast path) still succeeds promptly
    assert _resolve_with_deadline("fast.test", 443, time.monotonic() + 5) == ["93.184.216.34"]


def test_slow_write_hits_total_deadline(monkeypatch):
    monkeypatch.setenv("LOOP_ALLOW_PRIVATE_DESTINATIONS", "true")
    monkeypatch.delenv("LOOP_ENV", raising=False)
    srv = socket.socket()
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    port = srv.getsockname()[1]

    def serve():
        try:
            conn, _ = srv.accept()
            conn.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
            time.sleep(4)  # never reads promptly: client write must hit deadline
            conn.close()
        except OSError:
            pass
        finally:
            srv.close()

    threading.Thread(target=serve, daemon=True).start()
    transport = PinnedTransport(total_timeout=2, max_response_bytes=1024)
    body = b"x" * (4 * 1024 * 1024)
    t0 = time.time()
    with pytest.raises(BoundedHTTPError):
        with httpx.Client(timeout=15, transport=transport, trust_env=False) as c:
            c.post(f"http://127.0.0.1:{port}/hook", content=body)
    assert time.time() - t0 < 8
