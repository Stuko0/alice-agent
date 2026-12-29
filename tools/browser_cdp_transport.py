"""Single CDP transport for Alice's browser tools.

All CDP WebSocket access goes through this module so endpoint resolution and
low-level protocol handling live in one place. ``agent-browser`` (0.45.x)
drives the browser over ``--cdp`` / ``--auto-connect`` with accessibility
refs; this transport is the narrow escape hatch for raw CDP methods that the
CLI does not expose (e.g. ``Target.*``, ``Storage.*``, OOPIF frame routing).
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)

try:
    import websockets
    from websockets.exceptions import WebSocketException

    _WS_AVAILABLE = True
except ImportError:  # pragma: no cover — optional for environments without CDP
    websockets = None  # type: ignore[assignment]
    WebSocketException = Exception  # type: ignore[assignment,misc]
    _WS_AVAILABLE = False


def cdp_ws_available() -> bool:
    return _WS_AVAILABLE


def run_async(coro):
    """Sync wrapper for CDP async calls, safe inside or outside an event loop."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)
    import concurrent.futures

    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(asyncio.run, coro).result()


def resolve_cdp_endpoint() -> str:
    """Return the normalized CDP WebSocket URL, or empty string if unavailable.

    Precedence:
    1. ``browser_tool._get_cdp_override`` (BROWSER_CDP_URL env or
       ``browser.cdp_url`` in config.yaml)
    2. attached desktop surface's CDP URL
    """
    try:
        from tools.browser_tool import _get_cdp_override  # type: ignore[import-not-found]

        override = (_get_cdp_override() or "").strip()
        if override:
            return override
    except Exception as exc:  # pragma: no cover — defensive
        logger.debug("cdp transport: failed to resolve CDP override: %s", exc)
    try:
        from tools.browser_surface import surface_mode_active, surface_status

        if surface_mode_active():
            return str(surface_status().get("cdp_url") or "")
    except Exception:
        pass
    return ""


async def cdp_call(
    ws_url: str,
    method: str,
    params: Optional[Dict[str, Any]],
    target_id: Optional[str],
    timeout: float,
) -> Dict[str, Any]:
    """Make a single CDP call, optionally attaching to a target with flatten=True."""
    if websockets is None:
        raise RuntimeError("websockets package is required for raw CDP escape hatch")
    params = params or {}

    async with websockets.connect(
        ws_url,
        max_size=None,  # CDP responses (e.g. DOM.getDocument) can be large
        open_timeout=timeout,
        close_timeout=5,
        ping_interval=None,
    ) as ws:
        next_id = 1
        session_id: Optional[str] = None
        loop = asyncio.get_running_loop()

        if target_id:
            attach_id = next_id
            next_id += 1
            await ws.send(json.dumps({
                "id": attach_id,
                "method": "Target.attachToTarget",
                "params": {"targetId": target_id, "flatten": True},
            }))
            deadline = loop.time() + timeout
            while True:
                remaining = deadline - loop.time()
                if remaining <= 0:
                    raise TimeoutError(f"Timed out attaching to target {target_id}")
                msg = json.loads(await asyncio.wait_for(ws.recv(), timeout=remaining))
                if msg.get("id") == attach_id:
                    if "error" in msg:
                        raise RuntimeError(f"Target.attachToTarget failed: {msg['error']}")
                    session_id = msg.get("result", {}).get("sessionId")
                    if not session_id:
                        raise RuntimeError("Target.attachToTarget did not return a sessionId")
                    break

        call_id = next_id
        req: Dict[str, Any] = {"id": call_id, "method": method, "params": params}
        if session_id:
            req["sessionId"] = session_id
        await ws.send(json.dumps(req))

        deadline = loop.time() + timeout
        while True:
            remaining = deadline - loop.time()
            if remaining <= 0:
                raise TimeoutError(f"Timed out waiting for response to {method}")
            msg = json.loads(await asyncio.wait_for(ws.recv(), timeout=remaining))
            if msg.get("id") == call_id:
                if "error" in msg:
                    raise RuntimeError(f"CDP error: {msg['error']}")
                return msg.get("result", {})
