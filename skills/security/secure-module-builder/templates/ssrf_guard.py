"""Template: SSRF-safe HTTP URL guard (stdlib only, adapt to your project)."""

from __future__ import annotations

import ipaddress
import socket
from urllib.parse import urlparse

_BLOCKED_HOSTS = frozenset({"metadata.google.internal", "metadata", "localhost"})
_PRIVATE = (
    ipaddress.ip_network("127.0.0.0/8"), ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("172.16.0.0/12"), ipaddress.ip_network("192.168.0.0/16"),
    ipaddress.ip_network("169.254.0.0/16"), ipaddress.ip_network("::1/128"),
    ipaddress.ip_network("fc00::/7"), ipaddress.ip_network("fe80::/10"),
)


class SSRFBlocked(ValueError):
    """Raised when a URL targets a private, metadata or non-allowlisted host."""


def validate_url(url: str, allowlist: frozenset[str] | None = None) -> str:
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise SSRFBlocked("URL must be http(s) with a hostname")
    if parsed.username or parsed.password:
        raise SSRFBlocked("Credentials in URL are not allowed")
    host = parsed.hostname.lower()
    if host in _BLOCKED_HOSTS:
        raise SSRFBlocked(f"Blocked host: {host}")
    if allowlist is not None and host not in allowlist:
        raise SSRFBlocked(f"Host not in allowlist: {host}")
    for info in socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80)):
        ip = ipaddress.ip_address(info[4][0])
        if any(ip in net for net in _PRIVATE):
            raise SSRFBlocked(f"Resolved private address blocked: {ip}")
    return url
