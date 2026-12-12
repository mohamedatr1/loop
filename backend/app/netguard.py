"""SSRF guard for server-initiated fetches (webhooks, judge endpoints).

Blocks destinations resolving to private/loopback/link-local/reserved IPs
unless LOOP_ALLOW_PRIVATE_DESTINATIONS=true (local dev/test). DNS is
resolved at check time; TOCTOU/rebinding residual risk is documented in
SECURITY.md — deployments handling untrusted URLs should also egress-filter.
"""
from __future__ import annotations
import ipaddress, os, socket
from urllib.parse import urlparse


def allow_private() -> bool:
    return os.environ.get("LOOP_ALLOW_PRIVATE_DESTINATIONS", "").lower() in ("1", "true", "yes")


def _ip_blocked(ip: str) -> bool:
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return True
    return (addr.is_private or addr.is_loopback or addr.is_link_local
            or addr.is_reserved or addr.is_multicast or addr.is_unspecified)


def is_blocked_destination(url: str) -> bool:
    """True if the URL destination must not be fetched by the server."""
    if allow_private():
        return False
    try:
        parsed = urlparse(url or "")
    except Exception:
        return True
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return True
    host = parsed.hostname
    # Literal IP host?
    try:
        ipaddress.ip_address(host)
        return _ip_blocked(host)
    except ValueError:
        pass
    try:
        infos = socket.getaddrinfo(host, None, proto=socket.IPPROTO_TCP)
    except Exception:
        return True  # fail closed on unresolvable hosts
    if not infos:
        return True
    return any(_ip_blocked(info[4][0]) for info in infos)
