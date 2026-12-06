"""Generic helpers for optional managed-tool gateway routing.

The managed gateway integration is retired. These helpers remain as inert
shims so direct provider callers can keep a single code path; they never
resolve a gateway or report one as ready.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Callable, Optional


_DEFAULT_TOOL_GATEWAY_DOMAIN = "stuko.dev"
_DEFAULT_TOOL_GATEWAY_SCHEME = "https"


@dataclass(frozen=True)
class ManagedToolGatewayConfig:
    vendor: str
    gateway_origin: str
    user_token: str
    managed_mode: bool


def peek_gateway_token() -> Optional[str]:
    """Return an explicitly configured gateway token, if any."""
    token = os.getenv("TOOL_GATEWAY_USER_TOKEN", "").strip()
    return token or None


def read_gateway_token() -> Optional[str]:
    """Return an explicitly configured gateway token, if any."""
    return peek_gateway_token()


def get_tool_gateway_scheme() -> str:
    """Return configured shared gateway URL scheme."""
    scheme = os.getenv("TOOL_GATEWAY_SCHEME", "").strip().lower()
    if not scheme:
        return _DEFAULT_TOOL_GATEWAY_SCHEME

    if scheme in {"http", "https"}:
        return scheme

    raise ValueError("TOOL_GATEWAY_SCHEME must be 'http' or 'https'")


def build_vendor_gateway_url(vendor: str) -> str:
    """Return the gateway origin for a specific vendor."""
    vendor_key = f"{vendor.upper().replace('-', '_')}_GATEWAY_URL"
    explicit_vendor_url = os.getenv(vendor_key, "").strip().rstrip("/")
    if explicit_vendor_url:
        return explicit_vendor_url

    shared_scheme = get_tool_gateway_scheme()
    shared_domain = os.getenv("TOOL_GATEWAY_DOMAIN", "").strip().strip("/")
    if shared_domain:
        return f"{shared_scheme}://{vendor}-gateway.{shared_domain}"

    return f"{shared_scheme}://{vendor}-gateway.{_DEFAULT_TOOL_GATEWAY_DOMAIN}"


def resolve_managed_tool_gateway(
    vendor: str,
    gateway_builder: Optional[Callable[[str], str]] = None,
    token_reader: Optional[Callable[[], Optional[str]]] = None,
) -> Optional[ManagedToolGatewayConfig]:
    """Return None — managed gateway routing is retired."""
    return None


def is_managed_tool_gateway_ready(
    vendor: str,
    gateway_builder: Optional[Callable[[str], str]] = None,
    token_reader: Optional[Callable[[], Optional[str]]] = None,
) -> bool:
    """Return False — managed gateway routing is retired."""
    return False
