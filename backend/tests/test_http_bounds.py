"""Bounded HTTP response handling + total deadlines + production guards.

All network tests use REAL sockets (raw TCP servers on 127.0.0.1), not mocks.
"""
import os, socket, sys, threading, time
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import httpx
import pytest

from app.netguard import BoundedHTTPError, PinnedTransport, allow_private, is_blocked_destination


def raw_server(responder):
    srv = socket.socket()
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("127.0.0.1", 0))
    srv.listen(5)
    port = srv.getsockname()[1]

    def serve():
        try:
            conn, _ = srv.accept()
            conn.settimeout(10)
            data = b""
            while b"\r\n\r\n" not in data and len(data) < 65536:
                chunk = conn.recv(4096)
                if not chunk:
                    break
                data += chunk
            try:
                responder(conn)
            except (BrokenPipeError, ConnectionResetError, OSError):
                pass
            finally:
                try:
                    conn.close()
                except OSError:
                    pass
        except OSError:
            pass
        finally:
            srv.close()

    t = threading.Thread(target=serve, daemon=True)
    t.start()
    return port


@pytest.fixture(autouse=True)
def _allow_local(monkeypatch):
    monkeypatch.setenv("LOOP_ALLOW_PRIVATE_DESTINATIONS", "true")
    monkeypatch.delenv("LOOP_ENV", raising=False)
    monkeypatch.delenv("ENV", raising=False)


def fetch(port, path="/", transport=None, method="GET"):
    transport = transport or PinnedTransport(total_timeout=10, max_response_bytes=1024)
    with httpx.Client(timeout=15, transport=transport, trust_env=False) as c:
        return c.request(method, f"http://127.0.0.1:{port}{path}")


def test_oversized_content_length_rejected_before_body_read():
    def resp(conn):
        conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 10000000\r\nConnection: close\r\n\r\nshort")
    port = raw_server(resp)
    t0 = time.time()
    with pytest.raises(BoundedHTTPError):
        fetch(port)
    assert time.time() - t0 < 8


def test_chunked_oversized_rejected():
    def resp(conn):
        conn.sendall(b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\nConnection: close\r\n\r\n")
        for _ in range(20):
            chunk = b"x" * 200
            conn.sendall(b"%x\r\n%s\r\n" % (len(chunk), chunk))
        conn.sendall(b"0\r\n\r\n")
    port = raw_server(resp)
    with pytest.raises(BoundedHTTPError):
        fetch(port)


def test_unknown_length_endless_rejected():
    def resp(conn):
        conn.sendall(b"HTTP/1.1 200 OK\r\nConnection: close\r\n\r\n")
        for _ in range(200):
            try:
                conn.sendall(b"y" * 200)
            except OSError:
                return
            time.sleep(0.02)
    port = raw_server(resp)
    with pytest.raises(BoundedHTTPError):
        fetch(port)


def test_invalid_chunk_size_rejected():
    def resp(conn):
        conn.sendall(b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\nConnection: close\r\n\r\nZZZ\r\nhello\r\n")
    port = raw_server(resp)
    with pytest.raises(BoundedHTTPError):
        fetch(port)


def test_duplicate_content_length_rejected():
    def resp(conn):
        conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 5\r\nContent-Length: 5\r\n\r\nhello")
    port = raw_server(resp)
    with pytest.raises(BoundedHTTPError):
        fetch(port)


def test_te_plus_cl_conflict_rejected():
    def resp(conn):
        conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 5\r\nTransfer-Encoding: chunked\r\n\r\n0\r\n\r\n")
    port = raw_server(resp)
    with pytest.raises(BoundedHTTPError):
        fetch(port)


def test_too_many_headers_rejected():
    def resp(conn):
        hdrs = b"".join(b"X-H-%d: v\r\n" % i for i in range(150))
        conn.sendall(b"HTTP/1.1 200 OK\r\n" + hdrs + b"Content-Length: 2\r\n\r\nok")
    port = raw_server(resp)
    with pytest.raises(BoundedHTTPError):
        fetch(port)


def test_malformed_status_line_rejected():
    def resp(conn):
        conn.sendall(b"GARBAGE NOT HTTP\r\n\r\n")
    port = raw_server(resp)
    with pytest.raises(BoundedHTTPError):
        fetch(port)


def test_chunked_valid_response_decodes():
    def resp(conn):
        conn.sendall(b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\nConnection: close\r\n\r\n5\r\nhello\r\n6\r\n world\r\n0\r\n\r\n")
    port = raw_server(resp)
    r = fetch(port)
    assert r.status_code == 200 and r.content == b"hello world"


def test_slowloris_headers_hit_total_deadline():
    def resp(conn):
        conn.sendall(b"HTTP/1.1 200 OK\r\n")
        for _ in range(60):
            try:
                conn.sendall(b"X")
            except OSError:
                return
            time.sleep(0.3)
    port = raw_server(resp)
    transport = PinnedTransport(total_timeout=2, max_response_bytes=1024)
    t0 = time.time()
    with pytest.raises(BoundedHTTPError) as ei:
        fetch(port, transport=transport)
    assert time.time() - t0 < 7
    assert "deadline" in str(ei.value)


def test_trickling_body_hit_total_deadline():
    def resp(conn):
        conn.sendall(b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\nConnection: close\r\n\r\n")
        conn.sendall(b"3e8\r\n")  # declares 1000 bytes, sends few slowly
        for _ in range(40):
            try:
                conn.sendall(b"z")
            except OSError:
                return
            time.sleep(0.25)
    port = raw_server(resp)
    transport = PinnedTransport(total_timeout=2, max_response_bytes=100000)
    t0 = time.time()
    with pytest.raises(BoundedHTTPError) as ei:
        fetch(port, transport=transport)
    assert time.time() - t0 < 7
    assert "deadline" in str(ei.value)


def test_production_mode_disables_allow_private(monkeypatch):
    monkeypatch.setenv("LOOP_ALLOW_PRIVATE_DESTINATIONS", "true")
    monkeypatch.setenv("LOOP_ENV", "production")
    assert allow_private() is False
    assert is_blocked_destination("http://127.0.0.1:8000/health") is True


def test_production_startup_refuses_override(tmp_path, monkeypatch):
    from app.config import get_settings
    from app.db import make_engine
    from app.main import create_app
    monkeypatch.setenv("LOOP_ENV", "production")
    monkeypatch.setenv("LOOP_ALLOW_PRIVATE_DESTINATIONS", "true")
    get_settings.cache_clear()
    try:
        with pytest.raises(RuntimeError, match="production"):
            create_app(make_engine(f"sqlite:///{tmp_path}/prod.db"))
    finally:
        get_settings.cache_clear()


def test_scoped_allowlist_permits_named_host(monkeypatch):
    monkeypatch.delenv("LOOP_ALLOW_PRIVATE_DESTINATIONS", raising=False)
    monkeypatch.setenv("LOOP_ALLOWED_PRIVATE_HOSTS", "127.0.0.1")
    monkeypatch.delenv("LOOP_ENV", raising=False)
    assert is_blocked_destination("http://127.0.0.1:9999/hook") is False
    assert is_blocked_destination("http://127.0.0.2:9999/hook") is True
