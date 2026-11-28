"""Device-token auth for the Alice Mobile app.

The app authenticates with a long-lived **device token** minted by
``POST /api/pair`` (see :mod:`alice_cli.device_pairing`). It is presented as
``Authorization: Bearer <token>`` for REST and ``?token=<token>`` for
WebSockets (browsers cannot set headers on WS upgrades; the app can, but the
query form keeps the transport identical for both).

Both dashboard middlewares (legacy ``_SESSION_TOKEN`` and the OAuth gate) call
:func:`device_bearer_ok` before rejecting, so a paired phone works on loopback,
on a LAN bind and behind the OAuth gate (tunnel) without a browser session.
"""

from __future__ import annotations

from typing import Optional

from starlette.requests import Request


def bearer_token(headers, query_params) -> str:
    """Extract a bearer/query token from headers + query params."""
    auth = ""
    try:
        auth = headers.get("authorization", "") or ""
    except Exception:
        auth = ""
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    try:
        return str(query_params.get("token", "") or "").strip()
    except Exception:
        return ""


def verify_token(token: str) -> Optional[dict]:
    if not token:
        return None
    try:
        from alice_cli.device_pairing import verify_device_token

        return verify_device_token(token)
    except Exception:
        return None


def device_bearer_ok(request: "Request") -> bool:
    """True when the request carries a valid paired-device token."""
    return verify_token(bearer_token(request.headers, request.query_params)) is not None
