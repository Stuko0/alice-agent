"""Desktop browser surface: one visible Chromium that Alice drives.

The Wails desktop cannot hand its WebKitGTK view to the agent (WebKit has no
CDP), so the surface works the other way round: the *agent's* Chromium is what
the panel shows.

  * ``ensure_surface()`` starts (or reuses) a dedicated ``agent-browser``
    session, turns on its live WebSocket stream, publishes the browser's CDP
    URL so the whole tool layer drives that session, and returns the stream
    coordinates the panel needs.
  * ``surface_input()`` forwards pane pointer/keyboard/resize events to the
    same Chromium over CDP (``Input.dispatchMouseEvent`` / ``dispatchKeyEvent``
    / ``insertText``). The stream is output-only, so input cannot ride on it.
  * ``close_surface()`` tears the stream down and clears the CDP override.

Everything here is best-effort and returns JSON-able dicts; the gateway RPC
layer and ``/api/browser/stream`` are thin wrappers around it.
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
import uuid
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

# Session used by every browser tool while the desktop panel is open. Shared by
# the agent and the visible panel by construction.
SURFACE_SESSION = "desktop-surface"

# Set while the surface owns the browser. ``browser_tool`` reads this to route
# every call to ``SURFACE_SESSION`` regardless of the agent's task_id.
SURFACE_ENV = "ALICE_BROWSER_SURFACE"
_SURFACE_TRUE = {"desktop", "1", "true", "yes", "on"}

_state_lock = threading.RLock()  # re-entrant: ensure_surface() reports via surface_status()
_surface_state: Dict[str, Any] = {
    "session": SURFACE_SESSION,
    "stream_ws": "",
    "stream_port": 0,
    "cdp_url": "",
    "viewport": {"width": 0, "height": 0},
    "started_at": 0.0,
}

# ── CDP input client ──────────────────────────────────────────────────────
# One persistent browser-level socket per CDP URL, with a flattened page
# session attached. Reconnecting per event would add ~50 ms per keystroke.
_cdp_lock = threading.Lock()
_cdp_conn: Dict[str, Any] = {"url": "", "ws": None, "next_id": 0, "session_id": ""}

_KEY_SPECIAL = {
    "Enter": ("Enter", 13, "\r"),
    "Tab": ("Tab", 9, "\t"),
    "Backspace": ("Backspace", 8, ""),
    "Escape": ("Escape", 27, ""),
    "ArrowLeft": ("ArrowLeft", 37, ""),
    "ArrowUp": ("ArrowUp", 38, ""),
    "ArrowRight": ("ArrowRight", 39, ""),
    "ArrowDown": ("ArrowDown", 40, ""),
    "Delete": ("Delete", 46, ""),
    "Home": ("Home", 36, ""),
    "End": ("End", 35, ""),
    "PageUp": ("PageUp", 33, ""),
    "PageDown": ("PageDown", 34, ""),
}


def surface_mode_active() -> bool:
    """True while the desktop panel owns the browser."""
    return os.environ.get(SURFACE_ENV, "").strip().lower() in _SURFACE_TRUE


def _set_surface_mode(enabled: bool) -> None:
    if enabled:
        os.environ[SURFACE_ENV] = "desktop"
    else:
        os.environ.pop(SURFACE_ENV, None)


def _browser_cli():
    """The agent-browser CLI path (raises FileNotFoundError when missing)."""
    from tools.browser_tool import _find_agent_browser

    return _find_agent_browser()


def _run(command: str, args: Optional[List[str]] = None, timeout: Optional[int] = None) -> Dict[str, Any]:
    """Run an agent-browser command against the surface session."""
    from tools.browser_tool import _run_browser_command

    return _run_browser_command(
        SURFACE_SESSION, command, args or [], timeout=timeout
    )


def _parse_stream_status(payload: Dict[str, Any]) -> Dict[str, Any]:
    data = payload.get("data") if isinstance(payload, dict) else None
    if isinstance(data, dict):
        return data
    return payload if isinstance(payload, dict) else {}


def _stream_port(status: Dict[str, Any]) -> int:
    try:
        return int(status.get("port") or 0)
    except (TypeError, ValueError):
        return 0


def ensure_surface(viewport: Optional[Dict[str, int]] = None) -> Dict[str, Any]:
    """Ensure the visible surface exists and tell the caller where to look.

    Idempotent: safe to call on every panel mount. Enables surface mode *before*
    starting the browser so the very next tool call targets the same session.
    """
    with _state_lock:
        _set_surface_mode(True)

        opened = _run("open", ["about:blank"], timeout=90)
        if not opened.get("success"):
            error = opened.get("error") or "failed to start the browser"
            logger.warning("browser surface: open failed: %s", error)
            return {"success": False, "error": str(error)}

        if viewport:
            try:
                width = int(_clamp(viewport.get("width"), _MIN_VIEWPORT, _MAX_VIEWPORT))
                height = int(_clamp(viewport.get("height"), _MIN_VIEWPORT, _MAX_VIEWPORT))
                if width and height:
                    _run("set", ["viewport", f"{width}x{height}"], timeout=20)
                    _surface_state["viewport"] = {"width": width, "height": height}
            except (TypeError, ValueError):
                pass

        status = _parse_stream_status(_run("stream", ["status"], timeout=30))
        port = _stream_port(status)
        if not status.get("enabled") or not port:
            enabled = _parse_stream_status(_run("stream", ["enable"], timeout=30))
            port = _stream_port(enabled)
            if not port:
                status = _parse_stream_status(_run("stream", ["status"], timeout=30))
                port = _stream_port(status)
        if not port:
            return {
                "success": False,
                "error": "browser stream did not report a port",
            }

        cdp = _parse_stream_status(_run("get", ["cdp-url"], timeout=30))
        cdp_url = str(cdp.get("cdpUrl") or "").strip()
        # Deliberately NOT exported as BROWSER_CDP_URL: that env flag switches
        # the tool layer to the one-shot ``--cdp`` connect path, which targets
        # a fresh attachment per call instead of this streamed session.
        # ``browser_cdp`` reads the surface's endpoint directly instead.

        _surface_state.update(
            {
                "stream_port": port,
                "stream_ws": f"ws://127.0.0.1:{port}",
                "cdp_url": cdp_url,
                "started_at": _surface_state.get("started_at") or time.time(),
                "viewport": _surface_state["viewport"] or {
                    "width": int(status.get("viewportWidth") or 0),
                    "height": int(status.get("viewportHeight") or 0),
                },
            }
        )
        logger.info(
            "browser surface attached (session=%s stream_port=%s)",
            SURFACE_SESSION,
            port,
        )
        return surface_status()


def surface_status() -> Dict[str, Any]:
    with _state_lock:
        return {
            "success": True,
            "active": surface_mode_active(),
            "session": _surface_state["session"],
            "stream_ws": _surface_state["stream_ws"],
            "stream_port": _surface_state["stream_port"],
            "cdp_url": _surface_state["cdp_url"],
            "viewport": dict(_surface_state["viewport"]),
            "started_at": _surface_state["started_at"],
        }


def close_surface() -> Dict[str, Any]:
    """Stop streaming, close the surface browser and drop the CDP override."""
    global _cdp_conn
    with _state_lock:
        try:
            _run("stream", ["disable"], timeout=20)
        except Exception:
            pass
        try:
            _run("close", [], timeout=20)
        except Exception:
            pass
        _set_surface_mode(False)
        _surface_state.update(
            {"stream_ws": "", "stream_port": 0, "cdp_url": "", "started_at": 0.0}
        )
    with _cdp_lock:
        _close_cdp_locked()
    logger.info("browser surface detached")
    return {"success": True, "active": False}


# ── CDP input plumbing ────────────────────────────────────────────────────


def _close_cdp_locked() -> None:
    ws = _cdp_conn.get("ws")
    if ws is not None:
        try:
            ws.close()
        except Exception:
            pass
    _cdp_conn.update({"url": "", "ws": None, "next_id": 0, "session_id": ""})


def _cdp_connect_locked(cdp_url: str):
    """Return (ws, session_id) for the active page target, connecting if needed."""
    if _cdp_conn.get("ws") is not None and _cdp_conn.get("url") == cdp_url:
        return _cdp_conn["ws"], _cdp_conn["session_id"]

    from websockets.sync.client import connect as _ws_connect

    _close_cdp_locked()
    ws = _ws_connect(cdp_url, max_size=None, open_timeout=10)
    _cdp_conn.update({"url": cdp_url, "ws": ws, "next_id": 0, "session_id": ""})

    def send(method: str, params: dict, session_id: str = "") -> dict:
        _cdp_conn["next_id"] += 1
        msg = {"id": _cdp_conn["next_id"], "method": method, "params": params}
        if session_id:
            msg["sessionId"] = session_id
        ws.send(json.dumps(msg))
        deadline = time.time() + 10
        while time.time() < deadline:
            raw = ws.recv(timeout=max(0.1, deadline - time.time()))
            try:
                data = json.loads(raw)
            except Exception:
                continue
            if data.get("id") == msg["id"]:
                return data
        raise TimeoutError(f"CDP {method} timed out")

    targets = send("Target.getTargets", {}).get("result", {}).get("targetInfos", [])
    pages = [t for t in targets if t.get("type") == "page"]
    # Chromium keeps an internal chrome://newtab page around, so "first page"
    # is usually NOT the page the agent navigated. Match the browser's active
    # URL first, then fall back to the last real http(s) page.
    active_url = _active_page_url()
    page = None
    if active_url:
        page = next((t for t in pages if t.get("url") == active_url), None)
        if page is None:
            page = next(
                (t for t in pages if active_url.startswith(t.get("url", "\0"))),
                None,
            )
    if page is None:
        real = [t for t in pages if str(t.get("url", "")).startswith(("http://", "https://", "file://"))]
        page = real[-1] if real else (pages[0] if pages else None)
    if page is None:
        raise RuntimeError("CDP: no page target")
    attached = send(
        "Target.attachToTarget", {"targetId": page["targetId"], "flatten": True}
    )
    session_id = attached.get("result", {}).get("sessionId", "")
    _cdp_conn["session_id"] = session_id
    return ws, session_id


def _active_page_url() -> str:
    """URL the agent-browser session is driving (empty when unknown)."""
    try:
        result = _run("get", ["url"], timeout=15)
        data = result.get("data") if isinstance(result, dict) else None
        if isinstance(data, dict):
            return str(data.get("url") or "").strip()
        if isinstance(data, str):
            return data.strip()
    except Exception:
        pass
    return ""


def _refresh_cdp_url() -> str:
    """Re-read the live CDP endpoint and forget any cached connection.

    The endpoint dies with the browser process: after a surface rebuild, an
    agent-browser reconnect or an idle daemon restart the recorded port is
    closed, and every input event fails with ECONNREFUSED while the stream
    (which re-attaches on its own) still paints.
    """
    url = ""
    try:
        data = _parse_stream_status(_run("get", ["cdp-url"], timeout=20))
        url = str(data.get("cdpUrl") or data.get("cdp_url") or "").strip()
    except Exception:
        url = ""

    if url:
        # Callers hold `_cdp_lock` (or are about to); only the cached URL moves
        # here. The stale connection is dropped by `_cdp_connect_locked` when it
        # sees a different endpoint.
        _surface_state["cdp_url"] = url

    return url


def _cdp_send(method: str, params: dict) -> None:
    cdp_url = _surface_state.get("cdp_url") or os.environ.get("BROWSER_CDP_URL", "")

    if not cdp_url:
        cdp_url = _refresh_cdp_url()

    if not cdp_url:
        raise RuntimeError("browser surface is not attached (no CDP URL)")

    with _cdp_lock:
        for attempt in range(2):
            try:
                if attempt:
                    # Second try: the endpoint may have moved under us.
                    cdp_url = _refresh_cdp_url() or cdp_url

                ws, session_id = _cdp_connect_locked(cdp_url)
                _cdp_conn["next_id"] += 1
                msg_id = _cdp_conn["next_id"]
                ws.send(
                    json.dumps(
                        {
                            "id": msg_id,
                            "method": method,
                            "params": params,
                            "sessionId": session_id,
                        }
                    )
                )
                deadline = time.time() + 10
                while time.time() < deadline:
                    raw = ws.recv(timeout=max(0.1, deadline - time.time()))
                    try:
                        data = json.loads(raw)
                    except Exception:
                        continue
                    if data.get("id") != msg_id:
                        continue  # out-of-band event
                    if data.get("error"):
                        raise RuntimeError(data["error"].get("message") or "CDP error")
                    return
                raise TimeoutError(f"CDP {method} timed out")
            except Exception as exc:
                _close_cdp_locked()
                if attempt == 1:
                    raise RuntimeError(f"CDP input failed: {exc}") from exc


_MAX_COORD = 20_000
_MAX_TEXT = 8_000
_MAX_WHEEL = 5_000
_MIN_VIEWPORT = 200
_MAX_VIEWPORT = 4_096


def _clamp(value: Any, low: float, high: float) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return low
    return max(low, min(high, number))


def _mouse(kind: str, x: float, y: float, button: str = "left", clicks: int = 1) -> None:
    base = {
        "x": _clamp(x, 0, _MAX_COORD),
        "y": _clamp(y, 0, _MAX_COORD),
        "button": button if kind != "mouseMoved" else "none",
        "clickCount": clicks,
    }
    _cdp_send("Input.dispatchMouseEvent", {"type": kind, **base})
    if kind == "mousePressed":
        _cdp_send("Input.dispatchMouseEvent", {"type": "mouseReleased", **base})


def _key(name: str, modifiers: int = 0) -> None:
    key, code, text = _KEY_SPECIAL.get(name, (name, 0, ""))
    base = {
        "key": key,
        "code": key,
        "windowsVirtualKeyCode": code,
        "nativeVirtualKeyCode": code,
        "modifiers": modifiers,
    }
    _cdp_send("Input.dispatchKeyEvent", {"type": "keyDown", **base, "text": text})
    _cdp_send("Input.dispatchKeyEvent", {"type": "keyUp", **base})


def surface_input(event: Dict[str, Any]) -> Dict[str, Any]:
    """Forward one pane input event to the surface browser.

    Supported ``kind`` values: ``click`` (x, y, button, clicks), ``move`` (x, y),
    ``wheel`` (dx, dy, x, y), ``key`` (key, modifiers), ``text`` (text),
    ``resize`` (width, height).
    """
    if not isinstance(event, dict):
        return {"success": False, "error": "event must be an object"}
    kind = str(event.get("kind") or "").strip().lower()
    try:
        if kind == "click":
            _mouse(
                "mousePressed",
                event.get("x", 0),
                event.get("y", 0),
                str(event.get("button") or "left"),
                int(event.get("clicks") or 1),
            )
        elif kind == "move":
            _mouse("mouseMoved", event.get("x", 0), event.get("y", 0))
        elif kind == "wheel":
            _cdp_send(
                "Input.dispatchMouseEvent",
                {
                    "type": "mouseWheel",
                    "x": _clamp(event.get("x"), 0, _MAX_COORD),
                    "y": _clamp(event.get("y"), 0, _MAX_COORD),
                    "deltaX": _clamp(event.get("dx"), -_MAX_WHEEL, _MAX_WHEEL),
                    "deltaY": _clamp(event.get("dy"), -_MAX_WHEEL, _MAX_WHEEL),
                },
            )
        elif kind == "key":
            _key(str(event.get("key") or ""), int(event.get("modifiers") or 0))
        elif kind == "text":
            text = str(event.get("text") or "")
            if not text:
                return {"success": True, "noop": True}
            if len(text) > _MAX_TEXT:
                return {
                    "success": False,
                    "error": f"text too long for a single input event ({len(text)} > {_MAX_TEXT})",
                }
            _cdp_send("Input.insertText", {"text": text})
        elif kind == "resize":
            width = int(_clamp(event.get("width"), _MIN_VIEWPORT, _MAX_VIEWPORT))
            height = int(_clamp(event.get("height"), _MIN_VIEWPORT, _MAX_VIEWPORT))
            _run("set", ["viewport", f"{width}x{height}"], timeout=20)
            _surface_state["viewport"] = {"width": width, "height": height}
        else:
            return {"success": False, "error": f"unknown input kind: {kind!r}"}
    except Exception as exc:
        logger.warning("browser surface input failed (%s): %s", kind, exc)
        return {"success": False, "error": str(exc)}
    return {"success": True, "kind": kind}


_ALLOWED_SCHEMES = ("http://", "https://", "about:", "file://")


def _validate_surface_url(raw: str) -> tuple[bool, str]:
    """Reject secrets-in-URL and non-navigable schemes from the panel bar."""
    from urllib.parse import unquote

    url = str(raw or "").strip()
    if not url:
        return False, "navigate requires a URL"
    lowered = url.lower()
    if not lowered.startswith(_ALLOWED_SCHEMES):
        return False, f"unsupported URL scheme (allowed: {', '.join(_ALLOWED_SCHEMES)})"
    try:
        from agent.redact import _PREFIX_RE

        if _PREFIX_RE.search(url) or _PREFIX_RE.search(unquote(url)):
            return False, (
                "Blocked: URL contains what appears to be an API key or token. "
                "Secrets must not be sent in URLs."
            )
    except Exception:
        pass
    return True, ""


def surface_act(action: str, **kwargs) -> Dict[str, Any]:
    """Panel chrome actions: navigate/back/forward/reload/stop/zoom/tab_*."""
    action = (action or "").strip().lower()
    if action == "navigate":
        ok, error = _validate_surface_url(kwargs.get("url"))
        if not ok:
            return {"success": False, "error": error}
        result = _run("open", [str(kwargs.get("url") or "").strip()], timeout=90)
        return {"success": bool(result.get("success")), "data": result.get("data"), "error": result.get("error")}
    if action in {"back", "forward", "reload", "stop"}:
        result = _run(action, [], timeout=30)
        return {"success": bool(result.get("success")), "error": result.get("error")}
    if action == "zoom":
        result = _run("set", ["zoom", str(kwargs.get("level") or 1)], timeout=20)
        return {"success": bool(result.get("success")), "error": result.get("error")}
    if action == "tabs":
        result = _run("tab", ["list"], timeout=20)
        return {"success": bool(result.get("success")), "data": result.get("data"), "error": result.get("error")}
    if action == "tab_new":
        result = _run("tab", ["new", str(kwargs.get("url") or "about:blank")], timeout=60)
        return {"success": bool(result.get("success")), "data": result.get("data"), "error": result.get("error")}
    if action == "tab_select":
        result = _run("tab", [str(kwargs.get("target") or "")], timeout=30)
        return {"success": bool(result.get("success")), "error": result.get("error")}
    if action == "tab_close":
        target = str(kwargs.get("target") or "")
        args = ["close", target] if target else ["close"]
        result = _run("tab", args, timeout=30)
        return {"success": bool(result.get("success")), "error": result.get("error")}
    return {"success": False, "error": f"unknown action: {action!r}"}


__all__ = [
    "SURFACE_ENV",
    "SURFACE_SESSION",
    "close_surface",
    "ensure_surface",
    "surface_act",
    "surface_input",
    "surface_mode_active",
    "surface_status",
]
