"""SSRF protection and safe external URL validation."""

from __future__ import annotations

import ipaddress
import socket
from urllib.parse import urlparse

BLOCKED_HOSTNAMES = frozenset(
    {
        "localhost",
        "localhost.localdomain",
        "metadata.google.internal",
        "169.254.169.254",
    }
)


class UnsafeURLError(ValueError):
    """Raised when a URL fails SSRF safety checks."""


def _is_forbidden_ip(ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    return (
        ip_obj.is_private
        or ip_obj.is_loopback
        or ip_obj.is_link_local
        or ip_obj.is_multicast
        or ip_obj.is_reserved
        or ip_obj.is_unspecified
    )


def validate_safe_url(url: str, *, resolve_dns: bool = True) -> str:
    """Validate that ``url`` is an HTTP(S) URL targeting a public non-reserved host."""
    raw = (url or "").strip()
    if not raw:
        raise UnsafeURLError("URL must not be empty.")
    parsed = urlparse(raw)
    if parsed.scheme.lower() not in {"http", "https"}:
        raise UnsafeURLError(f"Forbidden URL scheme '{parsed.scheme}'. Only http/https allowed.")
    host = (parsed.hostname or "").strip().lower()
    if not host:
        raise UnsafeURLError("URL is missing a hostname.")
    if host in BLOCKED_HOSTNAMES or host.endswith(".local") or host.endswith(".internal"):
        raise UnsafeURLError(f"Forbidden host '{host}'.")

    # Reject literal forbidden IP addresses immediately.
    try:
        ip_literal = ipaddress.ip_address(host)
    except ValueError:
        ip_literal = None
    if ip_literal is not None:
        if _is_forbidden_ip(ip_literal):
            raise UnsafeURLError(f"Forbidden IP target '{host}'.")
        return raw

    if resolve_dns:
        try:
            infos = socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80))
        except socket.gaierror as exc:
            raise UnsafeURLError(f"Could not resolve hostname '{host}': {exc}") from exc
        if not infos:
            raise UnsafeURLError(f"Hostname '{host}' resolved to no addresses.")
        for info in infos:
            ip_str = info[4][0]
            try:
                ip_obj = ipaddress.ip_address(ip_str)
            except ValueError:
                continue
            if _is_forbidden_ip(ip_obj):
                raise UnsafeURLError(f"Hostname '{host}' resolves to forbidden IP '{ip_str}'.")

    return raw
