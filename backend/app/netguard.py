"""SSRF protection enforced at the actual connection boundary, with
bounded resource use.

Layers:
1. Pre-flight policy (`is_blocked_destination`) for config-time rejection.
2. `PinnedTransport` (httpx.BaseTransport): resolves the hostname ONCE,
   rejects if ANY A/AAAA answer is private/loopback/link-local/reserved/
   multicast (incl. IPv4-mapped IPv6 and encoded IP forms), denies mixed
   public/private answers, then connects to the validated IP directly with
   TLS SNI + certificate hostname verification and HTTP Host semantics.
3. Bounded responses: hard caps on status line, header count/bytes, body
   bytes (counted on the wire, never trusting Content-Length), chunk and
   trailer sizes. Compressed responses are rejected (we never advertise
   Accept-Encoding; no decompression-bomb surface). Malformed or ambiguous
   framing (duplicate Content-Length, TE+CL together, bad chunk sizes,
   obs-fold, invalid status lines) is rejected.
4. Total monotonic deadline across DNS → connect → TLS → write → headers →
   body → redirects (never reset by received bytes; slowloris terminates).
5. Redirects revalidated per hop (bounded, loop-detected, no HTTPS→HTTP
   downgrade, Authorization stripped cross-host). No proxies, no pooling
   (Connection: close), so no unsafe route can be reused.

Destination policy:
- Default: only public destinations on ports 80/443.
- `LOOP_ALLOWED_PRIVATE_HOSTS` (comma list): narrow per-host exceptions for
  legitimate internal integrations (still pinned + TLS-verified).
- `LOOP_ALLOW_PRIVATE_DESTINATIONS=true`: global dev override — **disabled
  automatically when LOOP_ENV=production**, and application startup refuses
  production mode with the override set (see production_check.py).

Residual risk: DNS answers are resolved once and pinned, so rebinding
between check and connect is closed by construction; egress filtering at
the host firewall/proxy remains recommended defense-in-depth.
"""
from __future__ import annotations
import ipaddress, os, socket, ssl, threading, time
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as _FuturesTimeout
from urllib.parse import urljoin, urlparse

import httpx

# Bounded DNS resolution: a fixed worker pool plus a hard cap on pending
# operations. A created-but-timed-out resolution may linger inside the
# resolver until the OS answers, but it can never proliferate beyond these
# bounds, and excess requests are rejected immediately (fail-fast) instead
# of spawning unbounded threads.
_DNS_WORKERS = 8
_DNS_MAX_PENDING = 16
_DNS_POOL = ThreadPoolExecutor(max_workers=_DNS_WORKERS, thread_name_prefix="loop-dns")
_DNS_SLOTS = threading.BoundedSemaphore(_DNS_MAX_PENDING)

MAX_HEADER_BYTES = 32768
MAX_HEADER_COUNT = 100
MAX_LINE_BYTES = 8192
MAX_TRAILER_BYTES = 8192


class SSRFBlocked(Exception):
    """Destination violates outbound policy (controlled, path-free message)."""


class BoundedHTTPError(Exception):
    """Malformed/oversized/timed-out HTTP response (controlled message)."""


def _env_mode() -> str:
    return (os.environ.get("LOOP_ENV") or os.environ.get("ENV") or "development").lower()


def is_production() -> bool:
    return _env_mode() == "production"


def allow_private() -> bool:
    """Global private-destination override — NEVER effective in production."""
    if is_production():
        return False
    return os.environ.get("LOOP_ALLOW_PRIVATE_DESTINATIONS", "").lower() in ("1", "true", "yes")


def allowed_private_hosts() -> set[str]:
    raw = os.environ.get("LOOP_ALLOWED_PRIVATE_HOSTS", "")
    return {h.strip().lower().strip("[]") for h in raw.split(",") if h.strip()}


def _host_allowlisted(host: str) -> bool:
    return host.lower().strip("[]") in allowed_private_hosts()


def _ip_blocked(ip: str) -> bool:
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return True
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped is not None:
        addr = addr.ipv4_mapped
    return (addr.is_private or addr.is_loopback or addr.is_link_local
            or addr.is_reserved or addr.is_multicast or addr.is_unspecified)


def _literal_ip(host: str) -> str | None:
    """Normalize literal IP hosts, including inet_aton encodings
    (decimal 2130706433, hex 0x7f000001, octal 0177.0.0.1)."""
    try:
        return str(ipaddress.ip_address(host))
    except ValueError:
        pass
    try:
        packed = socket.inet_aton(host)
        return str(ipaddress.IPv4Address(packed))
    except (OSError, ValueError):
        return None


def _resolve_all(host: str, port: int) -> list[str]:
    lit = _literal_ip(host)
    if lit is not None:
        return [lit]
    infos = socket.getaddrinfo(host, port, proto=socket.IPPROTO_TCP)
    ips: list[str] = []
    for info in infos:
        ip = info[4][0]
        if ip not in ips:
            ips.append(ip)
    return ips


def _validate_url(url: str) -> tuple[str, str, int]:
    try:
        parsed = urlparse(url or "")
    except Exception:
        raise SSRFBlocked("invalid destination URL")
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise SSRFBlocked("unsupported destination URL")
    if parsed.username or parsed.password:
        raise SSRFBlocked("userinfo in destination URL is not allowed")
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    if not allow_private() and not _host_allowlisted(parsed.hostname) and port not in (80, 443):
        raise SSRFBlocked("destination port not allowed")
    return parsed.scheme, parsed.hostname, port


def _resolve_with_deadline(host: str, port: int, deadline: float) -> list[str]:
    """Single resolution bounded by the total deadline, executed on a
    bounded worker pool with a hard cap on pending operations. Excess
    demand is rejected immediately instead of spawning unbounded threads.
    A timed-out future may still occupy its pool worker until the OS
    resolver answers, but pool size + pending cap bound that cost strictly.
    """
    lit = _literal_ip(host)
    if lit is not None:
        return [lit]
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise BoundedHTTPError("request deadline exceeded")
    if not _DNS_SLOTS.acquire(blocking=False):
        raise BoundedHTTPError("resolver capacity exhausted")
    try:
        fut = _DNS_POOL.submit(_resolve_all, host, port)
    except Exception:
        _DNS_SLOTS.release()
        raise SSRFBlocked("destination does not resolve")
    fut.add_done_callback(lambda _f: _DNS_SLOTS.release())
    try:
        return fut.result(timeout=remaining) or []
    except _FuturesTimeout:
        raise BoundedHTTPError("request deadline exceeded")
    except SSRFBlocked:
        raise
    except Exception:
        raise SSRFBlocked("destination does not resolve")


def _resolve_validated(host: str, port: int, deadline: float) -> list[str]:
    ips = _resolve_with_deadline(host, port, deadline)
    if not ips:
        raise SSRFBlocked("destination does not resolve")
    if allow_private() or _host_allowlisted(host):
        return ips
    if any(_ip_blocked(ip) for ip in ips):
        raise SSRFBlocked("destination resolves to a blocked address")
    return ips


def is_blocked_destination(url: str) -> bool:
    """Pre-flight policy check (config time). Connection-time enforcement
    lives in PinnedTransport."""
    try:
        _validate_url(url)
    except SSRFBlocked:
        return True
    if allow_private():
        return False  # dev mode: scheme/userinfo/port validated; DNS at connect time
    parsed = urlparse(url)
    if _host_allowlisted(parsed.hostname):
        return False
    try:
        _resolve_validated(parsed.hostname, parsed.port or (443 if parsed.scheme == "https" else 80),
                             time.monotonic() + 10)
        return False
    except (SSRFBlocked, BoundedHTTPError):
        return True


class _BoundedReader:
    """Manual buffered socket reader enforcing the total deadline before
    EVERY recv (a buffered readline would hide trickled bytes from checks)."""

    def __init__(self, sock, deadline: float):
        self.sock = sock
        self.deadline = deadline
        self.buf = bytearray()
        self.eof = False

    def _remaining(self) -> float:
        left = self.deadline - time.monotonic()
        if left <= 0:
            raise BoundedHTTPError("request deadline exceeded")
        return left

    def _fill(self) -> bool:
        """Recv once (bounded by remaining deadline). False at EOF."""
        if self.eof:
            return False
        self.sock.settimeout(self._remaining())
        try:
            data = self.sock.recv(65536)
        except (TimeoutError, socket.timeout):
            raise BoundedHTTPError("request deadline exceeded")
        if not data:
            self.eof = True
            return False
        self.buf.extend(data)
        return True

    def readline(self, limit: int) -> bytes:
        while True:
            idx = self.buf.find(b"\n")
            if idx >= 0:
                line = bytes(self.buf[:idx + 1])
                del self.buf[:idx + 1]
                if len(line) > limit:
                    raise BoundedHTTPError("response line too long")
                return line
            if len(self.buf) > limit:
                raise BoundedHTTPError("response line too long")
            if self.eof:
                line = bytes(self.buf)
                self.buf.clear()
                return line
            self._fill()

    def read_exactly(self, n: int) -> bytes:
        chunks, got = [], 0
        while got < n:
            if self.buf:
                take = min(n - got, len(self.buf))
                chunks.append(bytes(self.buf[:take]))
                del self.buf[:take]
                got += take
                continue
            if self.eof:
                raise BoundedHTTPError("truncated response body")
            self._fill()
        return b"".join(chunks)

    def read_capped(self, max_bytes: int) -> bytes:
        chunks, total = [], 0
        while True:
            if self.buf:
                take = min(len(self.buf), max_bytes - total + 1)
                chunks.append(bytes(self.buf[:take]))
                del self.buf[:take]
                total += take
                if total > max_bytes:
                    raise BoundedHTTPError("response body too large")
                continue
            if self.eof:
                break
            self._fill()
        return b"".join(chunks)

    def close(self):
        pass  # socket owned/closed by caller


def _read_body(reader: _BoundedReader, headers: list, max_bytes: int, no_body: bool) -> bytes:
    if no_body:
        return b""
    header_map = {}
    for k, v in headers:
        header_map.setdefault(k.lower(), []).append(v)
    if "content-encoding" in header_map:
        # We never advertise Accept-Encoding; refuse compressed bodies
        # outright instead of opening a decompression-bomb surface.
        raise BoundedHTTPError("compressed responses are not accepted")
    te = header_map.get("transfer-encoding")
    cls = header_map.get("content-length")
    if te is not None and cls is not None:
        raise BoundedHTTPError("conflicting transfer-encoding and content-length")
    if te is not None:
        if len(te) != 1 or te[0].strip().lower() != "chunked":
            raise BoundedHTTPError("unsupported transfer-encoding")
        chunks, total = [], 0
        while True:
            size_line = reader.readline(MAX_LINE_BYTES).rstrip(b"\r\n")
            if not size_line:
                raise BoundedHTTPError("malformed chunk header")
            size_token = size_line.split(b";", 1)[0].strip()
            try:
                size = int(size_token, 16)
            except ValueError:
                raise BoundedHTTPError("invalid chunk size")
            if size < 0:
                raise BoundedHTTPError("invalid chunk size")
            if size == 0:
                trailer_bytes = 0
                while True:
                    line = reader.readline(MAX_LINE_BYTES)
                    trailer_bytes += len(line)
                    if trailer_bytes > MAX_HEADER_BYTES:
                        raise BoundedHTTPError("response trailers too large")
                    if line in (b"\r\n", b"\n", b""):
                        break
                break
            if total + size > max_bytes:
                raise BoundedHTTPError("response body too large")
            chunks.append(reader.read_exactly(size))
            total += size
            crlf = reader.read_exactly(2) if True else b""
            if crlf == b"\r\n":
                pass
            else:
                raise BoundedHTTPError("invalid chunk terminator")
        return b"".join(chunks)
    if cls is not None:
        try:
            n = int(cls[0].strip())
        except ValueError:
            raise BoundedHTTPError("invalid content-length")
        if n < 0 or n > max_bytes:
            raise BoundedHTTPError("response body too large")
        return reader.read_exactly(n) if n else b""
    return reader.read_capped(max_bytes)


def _check_redirect(old_scheme: str, new_url: str) -> None:
    new_scheme = urlparse(new_url).scheme
    if old_scheme == "https" and new_scheme == "http" and not allow_private():
        raise SSRFBlocked("HTTPS to HTTP downgrade redirect rejected")


class PinnedTransport(httpx.BaseTransport):
    """httpx transport: single resolution, validated-IP connect, TLS SNI/cert
    vs original hostname, bounded headers/body, total monotonic deadline."""

    def __init__(self, max_redirects: int = 5, total_timeout: float | None = None,
                 max_response_bytes: int | None = None):
        self.max_redirects = max_redirects
        if total_timeout is None:
            try:
                total_timeout = float(os.environ.get("LOOP_HTTP_TOTAL_TIMEOUT", "30"))
            except ValueError:
                total_timeout = 30.0
        self.total_timeout = total_timeout
        if max_response_bytes is None:
            try:
                max_response_bytes = int(os.environ.get("LOOP_MAX_RESPONSE_BYTES", "1048576"))
            except ValueError:
                max_response_bytes = 1048576
        self.max_response_bytes = max_response_bytes

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        deadline = time.monotonic() + self.total_timeout
        return self._request(request, redirects=0, visited=set(), deadline=deadline)

    def _remaining(self, deadline: float) -> float:
        left = deadline - time.monotonic()
        if left <= 0:
            raise BoundedHTTPError("request deadline exceeded")
        return left

    def _request(self, request: httpx.Request, redirects: int, visited: set, deadline: float) -> httpx.Response:
        url = request.url
        url_str = str(url)
        if url_str in visited:
            raise SSRFBlocked("redirect loop detected")
        visited.add(url_str)
        scheme, host, port = _validate_url(url_str)
        ips = _resolve_validated(host, port, deadline)
        ip = ips[0]

        family = socket.AF_INET6 if ":" in ip else socket.AF_INET
        sock = socket.socket(family, socket.SOCK_STREAM)
        reader = None
        try:
            sock.settimeout(self._remaining(deadline))  # connect stage bounded by remaining
            sock.connect((ip, port))
            if scheme == "https":
                # Refresh: TLS handshake gets only the time still left
                sock.settimeout(self._remaining(deadline))
                ctx = ssl.create_default_context()
                sock = ctx.wrap_socket(sock, server_hostname=host)
            path = url.path or "/"
            if url.query:
                path += "?" + url.query
            body = request.content or b""
            for k, v in request.headers.items():
                if any(ord(ch) < 32 or ord(ch) == 127 for ch in k + v):
                    raise BoundedHTTPError("invalid outbound header")
            host_header = host if port in (80, 443) else f"{host}:{port}"
            if ":" in host and not host.startswith("["):
                host_header = f"[{host}]" + (f":{port}" if port not in (80, 443) else "")
            lines = [f"{request.method} {path} HTTP/1.1", f"Host: {host_header}"]
            for k, v in request.headers.items():
                if k.lower() in ("host", "content-length", "connection", "transfer-encoding"):
                    continue
                lines.append(f"{k}: {v}")
            if body:
                lines.append(f"Content-Length: {len(body)}")
            lines.append("Connection: close")
            lines.append("")
            head = ("\r\n".join(lines) + "\r\n").encode("iso-8859-1")
            sock.settimeout(self._remaining(deadline))  # write stage bounded by remaining
            sock.sendall(head + body)

            reader = _BoundedReader(sock, deadline)
            status_raw = reader.readline(MAX_LINE_BYTES)
            if not status_raw:
                raise BoundedHTTPError("empty response from destination")
            status_line = status_raw.decode("iso-8859-1", "replace").strip()
            parts = status_line.split(" ", 2)
            if len(parts) < 2 or not parts[0].startswith("HTTP/"):
                raise BoundedHTTPError("malformed status line")
            try:
                status = int(parts[1])
            except ValueError:
                raise BoundedHTTPError("malformed status line")
            if not (100 <= status <= 599):
                raise BoundedHTTPError("invalid status code")

            header_items: list[tuple[str, str]] = []
            header_bytes = 0
            cl_values: list[str] = []
            while True:
                line_b = reader.readline(MAX_LINE_BYTES)
                header_bytes += len(line_b)
                if header_bytes > MAX_HEADER_BYTES:
                    raise BoundedHTTPError("response headers too large")
                if line_b in (b"\r\n", b"\n", b""):
                    break
                if line_b[:1] in (b" ", b"\t"):
                    raise BoundedHTTPError("obsolete line folding in headers")
                if b":" not in line_b:
                    raise BoundedHTTPError("malformed header line")
                k, v = line_b.decode("iso-8859-1", "replace").split(":", 1)
                k = k.strip().lower()
                if not k or any(c in k for c in " \t"):
                    raise BoundedHTTPError("malformed header name")
                if k == "content-length":
                    cl_values.append(v.strip())
                header_items.append((k, v.strip()))
                if len(header_items) > MAX_HEADER_COUNT:
                    raise BoundedHTTPError("too many response headers")
            if len(cl_values) > 1:
                raise BoundedHTTPError("duplicate content-length headers")

            no_body = request.method.upper() == "HEAD" or status in (204, 304) or (100 <= status < 200)
            resp_body = _read_body(reader, header_items, self.max_response_bytes, no_body)
        except (SSRFBlocked, BoundedHTTPError):
            raise
        except (TimeoutError, socket.timeout):
            raise BoundedHTTPError("request deadline exceeded")
        except ssl.SSLError:
            raise BoundedHTTPError("TLS handshake failed")
        except (OSError, ValueError):
            raise BoundedHTTPError("connection failed")
        finally:
            if reader is not None:
                reader.close()
            try:
                sock.close()
            except Exception:
                pass

        header_map = {}
        for k, v in header_items:
            header_map.setdefault(k, []).append(v)
        if status in (301, 302, 303, 307, 308) and "location" in header_map:
            if redirects >= self.max_redirects:
                raise BoundedHTTPError("too many redirects")
            new_url = urljoin(url_str, header_map["location"][0])
            _check_redirect(scheme, new_url)
            parsed_new = urlparse(new_url)
            method, body2 = request.method, body
            if status == 303 or (status in (301, 302) and method not in ("GET", "HEAD")):
                method, body2 = "GET", b""
            hdrs = {k: v for k, v in request.headers.items()
                    if not (parsed_new.hostname != host and k.lower() in ("authorization", "x-api-key"))}
            new_req = httpx.Request(method, new_url, headers=hdrs, content=body2)
            return self._request(new_req, redirects + 1, visited, deadline)

        encoded = [(k.encode(), v.encode("iso-8859-1", "replace")) for k, v in header_items
                   if k not in ("transfer-encoding", "connection")]
        return httpx.Response(status, headers=encoded, content=resp_body, request=request)
