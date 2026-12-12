"""SSRF protection enforced at the actual connection boundary.

Two layers:
1. Pre-flight policy (`is_blocked_destination`) for config-time rejection.
2. `PinnedTransport` (httpx.BaseTransport): resolves the hostname ONCE,
   rejects the request if ANY A/AAAA answer is private/loopback/link-local/
   reserved/multicast (including IPv4-mapped IPv6 and encoded IP forms),
   then connects to the validated IP directly while preserving TLS SNI +
   certificate hostname verification and HTTP Host semantics. Redirects are
   followed manually (bounded, loop-detected, revalidated per hop, no
   HTTPS→HTTP downgrade, Authorization stripped on cross-host redirects).
   No connection pooling (Connection: close per request) and no proxy/env
   lookup, so no unsafe route can be reused.

Residual risk: a reverse DNS lookup is not re-checked between the single
resolution and connect — by construction there is only one resolution, and
the socket connects to the validated IP literal, so rebinding cannot swap
the destination. Egress filtering at the host firewall/proxy is still
recommended for production (defense in depth).
"""
from __future__ import annotations
import ipaddress, os, socket, ssl
from urllib.parse import urljoin, urlparse

import httpx


class SSRFBlocked(Exception):
    """Raised when a destination violates the outbound policy."""


def allow_private() -> bool:
    return os.environ.get("LOOP_ALLOW_PRIVATE_DESTINATIONS", "").lower() in ("1", "true", "yes")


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
    if not allow_private() and port not in (80, 443):
        raise SSRFBlocked("destination port not allowed")
    return parsed.scheme, parsed.hostname, port


def _resolve_validated(host: str, port: int) -> list[str]:
    if allow_private():
        # Dev mode: still resolve once; pinning semantics unchanged.
        ips = _resolve_all(host, port)
        if not ips:
            raise SSRFBlocked("destination does not resolve")
        return ips
    try:
        ips = _resolve_all(host, port)
    except Exception:
        raise SSRFBlocked("destination does not resolve")
    if not ips:
        raise SSRFBlocked("destination does not resolve")
    # Strict: ANY blocked answer poisons the whole destination.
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
        return False  # dev mode: scheme/userinfo/port validated above; DNS at connect time
    parsed = urlparse(url)
    try:
        _resolve_validated(parsed.hostname, parsed.port or (443 if parsed.scheme == "https" else 80))
        return False
    except SSRFBlocked:
        return True


def _read_body(f, headers: dict) -> bytes:
    if headers.get("transfer-encoding", "").lower() == "chunked":
        out = b""
        while True:
            size_line = f.readline(65536).strip()
            if not size_line:
                break
            try:
                size = int(size_line.split(b";")[0], 16)
            except ValueError:
                break
            if size == 0:
                # consume trailers until blank line
                while True:
                    line = f.readline(65536)
                    if line in (b"\r\n", b"\n", b""):
                        break
                break
            out += f.read(size)
            f.read(2)
        return out
    length = headers.get("content-length")
    if length is not None:
        try:
            n = int(length)
        except ValueError:
            n = 0
        return f.read(n) if n > 0 else b""
    return f.read() or b""


class PinnedTransport(httpx.BaseTransport):
    """httpx transport that connects ONLY to pre-validated IPs (single
    resolution, TLS SNI/cert against the original hostname)."""

    def __init__(self, max_redirects: int = 5):
        self.max_redirects = max_redirects

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        return self._request(request, redirects=0, visited=set())

    def _request(self, request: httpx.Request, redirects: int, visited: set) -> httpx.Response:
        url = request.url
        url_str = str(url)
        if url_str in visited:
            raise SSRFBlocked("redirect loop detected")
        visited.add(url_str)
        scheme, host, port = _validate_url(url_str)
        ips = _resolve_validated(host, port)
        ip = ips[0]
        timeout_cfg = {}
        try:
            timeout_cfg = request.extensions.get("timeout") or {}
        except Exception:
            pass
        timeout = float(timeout_cfg.get("connect") or timeout_cfg.get("read") or 10)

        family = socket.AF_INET6 if ":" in ip else socket.AF_INET
        sock = socket.socket(family, socket.SOCK_STREAM)
        sock.settimeout(timeout)
        try:
            sock.connect((ip, port))
            if scheme == "https":
                ctx = ssl.create_default_context()
                sock = ctx.wrap_socket(sock, server_hostname=host)
            path = url.path or "/"
            if url.query:
                path += "?" + url.query
            headers = {}
            for k, v in request.headers.items():
                if k.lower() in ("host", "content-length", "connection", "transfer-encoding"):
                    continue
                headers[k] = v
            body = request.content or b""
            host_header = host if port in (80, 443) else f"{host}:{port}"
            if ":" in host and not host.startswith("["):
                host_header = f"[{host}]" + (f":{port}" if port not in (80, 443) else "")
            lines = [f"{request.method} {path} HTTP/1.1", f"Host: {host_header}"]
            for k, v in headers.items():
                lines.append(f"{k}: {v}")
            if body:
                lines.append(f"Content-Length: {len(body)}")
            lines.append("Connection: close")
            lines.append("")
            head = ("\r\n".join(lines) + "\r\n").encode()
            sock.sendall(head + body)
            f = sock.makefile("rb")
            status_line = f.readline(65536).decode("iso-8859-1", "replace").strip()
            if not status_line:
                raise SSRFBlocked("empty response from destination")
            parts = status_line.split(" ", 2)
            status = int(parts[1])
            resp_headers: dict[str, str] = {}
            while True:
                line = f.readline(65536)
                if line in (b"\r\n", b"\n", b""):
                    break
                if b":" in line:
                    k, v = line.decode("iso-8859-1", "replace").split(":", 1)
                    resp_headers[k.strip().lower()] = v.strip()
            resp_body = _read_body(f, resp_headers)
        except SSRFBlocked:
            raise
        except ssl.SSLError:
            raise SSRFBlocked("TLS handshake failed")
        except (OSError, ValueError) as e:
            raise SSRFBlocked(f"connection failed ({type(e).__name__})")
        finally:
            try:
                sock.close()
            except Exception:
                pass

        if status in (301, 302, 303, 307, 308) and "location" in resp_headers:
            if redirects >= self.max_redirects:
                raise SSRFBlocked("too many redirects")
            new_url = urljoin(url_str, resp_headers["location"])
            new_parsed = urlparse(new_url)
            if scheme == "https" and new_parsed.scheme == "http" and not allow_private():
                raise SSRFBlocked("HTTPS to HTTP downgrade redirect rejected")
            method, body2 = request.method, body
            if status == 303 or (status in (301, 302) and method not in ("GET", "HEAD")):
                method, body2 = "GET", b""
            hdrs = {k: v for k, v in request.headers.items()
                    if not (new_parsed.hostname != host and k.lower() in ("authorization", "x-api-key"))}
            new_req = httpx.Request(method, new_url, headers=hdrs, content=body2)
            return self._request(new_req, redirects + 1, visited)

        header_items = [(k.encode(), v.encode()) for k, v in resp_headers.items()
                        if k not in ("transfer-encoding", "connection")]
        return httpx.Response(status, headers=header_items, content=resp_body, request=request)
