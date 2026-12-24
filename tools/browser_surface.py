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

import hashlib
import json
import logging
import os
import shutil
import tempfile
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)


def _surface_session_name() -> str:
    """Stable per-profile agent-browser session name.

    The old hard-coded ``desktop-surface`` name (and its shared socket dir)
    let two Alice profiles/windows close or reap each other's browser. Hashing
    ALICE_HOME keeps the profile's cookies/history under one name while
    isolating profiles from one another.
    """
    home = (os.environ.get("ALICE_HOME") or "").strip()

    if not home:
        return "desktop-surface"

    digest = hashlib.sha1(os.path.abspath(home).encode("utf-8")).hexdigest()[:8]

    return f"desktop-surface-{digest}"


# Session used by every browser tool while the desktop panel is open. Shared by
# the agent and the visible panel by construction.
SURFACE_SESSION = _surface_session_name()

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
    "dialog": None,
    "auth": None,
    "permissions": {},
    "extensions": [],
    "webauthn_authenticator": "",
    "webauthn_credentials": [],
    "fetch_auth": False,
    "started_at": 0.0,
}

# ── CDP input client ──────────────────────────────────────────────────────
# One persistent browser-level socket per CDP URL, with a flattened page
# session attached. Reconnecting per event would add ~50 ms per keystroke.
_cdp_lock = threading.Lock()
_cdp_conn: Dict[str, Any] = {
    "url": "",
    "ws": None,
    "next_id": 0,
    "pending": [],
    "session_id": "",
    "responses": {},
    "cond": threading.Condition(),
    "send_lock": threading.Lock(),
    "reader": None,
    "generation": 0,
    "dead": False,
}
_fetch_auth_requests: set[str] = set()
# Last startup failure, cleared by a successful ensure_surface. browser_tool
# checks this so a broken visible surface does not silently fall back to an
# invisible headless browser and report success.
_surface_failure: str = ""


def _queue_cdp_command(method: str, params: Dict[str, Any], session_id: str = "") -> None:
    _cdp_conn.setdefault("pending", []).append(
        {"method": method, "params": params, "session_id": session_id}
    )


def _flush_cdp_pending(ws) -> None:
    """Send commands queued by events (e.g. continuing a paused request)."""
    pending = _cdp_conn.setdefault("pending", [])

    while True:
        with _cdp_conn["send_lock"]:
            if not pending:
                return
            command = pending.pop(0)
            _cdp_conn["next_id"] += 1
            ws.send(
                json.dumps(
                    {
                        "id": _cdp_conn["next_id"],
                        "method": command["method"],
                        "params": command.get("params") or {},
                        "sessionId": command.get("session_id")
                        or _cdp_conn.get("session_id")
                        or "",
                    }
                )
            )


def _cdp_reader(ws, generation: int) -> None:
    """Read CDP traffic continuously.

    Navigation can be initiated by the agent-browser daemon (``open``) or by
    the agent's own browser tools, with no ``_cdp_call`` in flight. Without a
    reader, ``Fetch.requestPaused`` events would pile up unread and the page
    would stay paused until the daemon's navigation timed out.
    """
    cond = _cdp_conn["cond"]

    while True:
        try:
            raw = ws.recv(timeout=1.0)
        except TimeoutError:
            if _cdp_conn.get("generation") != generation:
                break
            continue
        except Exception:
            break

        if _cdp_conn.get("generation") != generation:
            break

        try:
            data = json.loads(raw)
        except Exception:
            continue

        _remember_cdp_event(data, ws)
        try:
            _flush_cdp_pending(ws)
        except Exception:
            break

        msg_id = data.get("id")
        if msg_id is not None:
            with cond:
                _cdp_conn.setdefault("responses", {})[str(msg_id)] = data
                cond.notify_all()

    with cond:
        if _cdp_conn.get("generation") == generation:
            _cdp_conn["dead"] = True
            cond.notify_all()


def _cdp_send_raw_locked(
    ws, method: str, params: Dict[str, Any], use_session: str
) -> int:
    _cdp_conn["next_id"] += 1
    msg_id = _cdp_conn["next_id"]
    payload = json.dumps(
        {
            "id": msg_id,
            "method": method,
            "params": params,
            "sessionId": use_session,
        }
    )
    with _cdp_conn["send_lock"]:
        ws.send(payload)

    return msg_id


def _cdp_wait_locked(ws, method: str, msg_id: int) -> Dict[str, Any]:
    _cdp_ensure_state()
    deadline = time.time() + 10
    cond = _cdp_conn["cond"]

    # No background reader (tests, or a connection that failed to start one):
    # read the response inline so the call still completes.
    reader = _cdp_conn.get("reader")
    if ws is not None and (reader is None or not reader.is_alive()):
        while time.time() < deadline:
            raw = ws.recv(timeout=max(0.1, deadline - time.time()))
            try:
                data = json.loads(raw)
            except Exception:
                continue
            _remember_cdp_event(data, ws)
            _flush_cdp_pending(ws)
            if str(data.get("id")) != str(msg_id):
                continue
            if data.get("error"):
                raise RuntimeError(data["error"].get("message") or "CDP error")

            return data.get("result") or {}

        raise TimeoutError(f"CDP {method} timed out")

    with cond:
        while True:
            response = _cdp_conn.setdefault("responses", {}).pop(str(msg_id), None)
            if response is not None:
                if response.get("error"):
                    raise RuntimeError(response["error"].get("message") or "CDP error")

                return response.get("result") or {}
            if _cdp_conn.get("dead"):
                raise RuntimeError("CDP connection closed")
            remaining = deadline - time.time()
            if remaining <= 0:
                raise TimeoutError(f"CDP {method} timed out")
            cond.wait(remaining)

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


def surface_failure_reason() -> str:
    return _surface_failure


def prepare_surface_for_tool(name: str) -> bool:
    """Pre-activate the visible surface before a browser tool executes.

    The desktop shell opens the Workbench Browser tab from ``tool.start``, but
    that round trip races the Python tool: by the time the panel calls
    ``browser.surface`` the navigation may already have run headless. Activating
    here — synchronously, before the tool body — guarantees the agent's first
    ``browser_*`` call lands on the page the user is about to see.

    Only the desktop shell opts in (``ALICE_DESKTOP_SHELL``); the CLI, TUI and
    messaging platforms keep their headless browser.
    """
    if not str(name or "").startswith("browser_"):
        return False
    desktop_marker = (
        os.environ.get("ALICE_DESKTOP_SHELL", "")
        or os.environ.get("ALICE_DESKTOP", "")
    )
    if desktop_marker.strip().lower() not in _SURFACE_TRUE:
        return False
    if surface_mode_active() and _surface_is_healthy():
        return True

    try:
        return bool(ensure_surface().get("success"))
    except Exception:  # noqa: BLE001
        logger.debug("browser surface: pre-tool ensure failed", exc_info=True)
        return False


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


def _surface_socket_dir() -> str:
    try:
        from tools.browser_tool import _socket_safe_tmpdir

        base = _socket_safe_tmpdir()
    except Exception:  # noqa: BLE001
        base = tempfile.gettempdir()

    return os.path.join(base, f"agent-browser-{SURFACE_SESSION}")


def _reset_surface_daemon() -> None:
    """Best-effort reset between retries.

    Close the current surface session, then remove the socket dir only when its
    daemon is gone. A live daemon is never deleted under itself; the next
    ``open`` simply reuses it.
    """
    try:
        _run("close", [], timeout=15)
    except Exception:  # noqa: BLE001
        pass

    path = _surface_socket_dir()

    if not os.path.isdir(path):
        return

    pid_file = os.path.join(path, f"{SURFACE_SESSION}.pid")
    daemon_pid: Optional[int] = None

    try:
        daemon_pid = int(Path(pid_file).read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        daemon_pid = None

    if daemon_pid is not None:
        try:
            from gateway.status import _pid_exists

            if _pid_exists(daemon_pid):
                return
        except Exception:  # noqa: BLE001
            pass

    shutil.rmtree(path, ignore_errors=True)


def _set_viewport(width: int, height: int) -> bool:
    """Apply the pane's viewport.

    ``agent-browser set viewport`` takes two positional arguments. Passing a
    single ``455x1028`` token made the command fail with "Missing arguments",
    so the stream stayed at its 1280x577 window while the canvas stretched it.
    """
    if width <= 0 or height <= 0:
        return False

    result = _run("set", ["viewport", str(width), str(height)], timeout=20)

    if result.get("success"):
        _surface_state["viewport"] = {"width": width, "height": height}

    return bool(result.get("success"))


def _sync_cdp_url() -> str:
    """Re-read the session's live CDP endpoint and drop a stale connection.

    agent-browser can restart its browser (or start a new one for a new tab)
    while the Python process still holds the previous browser-level CDP URL.
    That old browser is often still alive on about:blank, so connecting to it
    succeeds and every eval/input silently targets the wrong page. Refresh the
    endpoint after navigation/tab changes; a changed URL invalidates the cached
    socket.
    """
    current = str(_surface_state.get("cdp_url") or "").strip()

    try:
        data = _parse_stream_status(_run("get", ["cdp-url"], timeout=15))
        fresh = str(data.get("cdpUrl") or "").strip()
    except Exception:  # noqa: BLE001
        fresh = ""

    if not fresh:
        return current

    if fresh != current:
        with _cdp_lock:
            _close_cdp_locked()
        _surface_state["cdp_url"] = fresh
        logger.info("browser surface: CDP endpoint refreshed (%s)", fresh)

    return fresh


def _surface_is_healthy() -> bool:
    """Check the live stream and refresh the cached endpoint.

    agent-browser can restart its screencast on its own (browser restart, idle
    cleanup). The cached port then points at a dead upstream and the panel's
    proxied WebSocket stays blank. Re-read the status here and update
    ``stream_port``/``stream_ws`` before reporting healthy.
    """
    try:
        status = _parse_stream_status(_run("stream", ["status"], timeout=10))
    except Exception:  # noqa: BLE001
        return False

    port = _stream_port(status)

    if not status.get("enabled") or not port:
        return False

    if _surface_state.get("stream_port") != port:
        logger.info("browser surface: stream port refreshed (%s)", port)

    _surface_state["stream_port"] = port
    _surface_state["stream_ws"] = f"ws://127.0.0.1:{port}"

    if not _surface_state.get("viewport", {}).get("width"):
        _surface_state["viewport"] = {
            "width": int(status.get("viewportWidth") or 0),
            "height": int(status.get("viewportHeight") or 0),
        }

    if not _surface_state.get("cdp_url"):
        _sync_cdp_url()

    return True


_RETRYABLE_OPEN_ERRORS = (
    "timed out",
    "cdp",
    "daemon",
    "socket",
    "failed to connect",
    "connection refused",
    "connection reset",
    "closed",
    "busy",
    "unresponsive",
)


def _open_with_retry(url: str, timeout: int = 90) -> Dict[str, Any]:
    """Open ``url``, retrying transient daemon/socket failures.

    The old retry only matched "timed out"/"CDP"; real failures such as
    "Daemon process exited during startup" or "Failed to connect" escaped to
    the user on the first attempt. Reset the surface between attempts so a
    stale socket dir cannot poison the next try.
    """
    opened: Dict[str, Any] = {}

    for attempt in range(4):
        opened = _run("open", [url], timeout=timeout)

        if opened.get("success"):
            # A daemon can report open success and exit immediately; probe the
            # same session before trusting it.
            probe = _run("get", ["url"], timeout=15)

            if probe.get("success"):
                return opened

            opened = {
                "success": False,
                "error": probe.get("error") or "browser daemon stopped after open",
            }

        error = str(opened.get("error") or "").lower()

        if not any(marker in error for marker in _RETRYABLE_OPEN_ERRORS):
            return opened

        if attempt < 3:
            logger.info(
                "browser surface: open attempt %d failed (%s); resetting and retrying",
                attempt + 1,
                error[:200],
            )
            _reset_surface_daemon()
            time.sleep(0.5 * (attempt + 1))

    return opened


def ensure_surface(viewport: Optional[Dict[str, int]] = None) -> Dict[str, Any]:
    """Ensure the visible surface exists and tell the caller where to look.

    Idempotent in the useful sense: a healthy surface is reused without
    navigating it (the old code ran ``open about:blank`` on every panel mount,
    which could wipe the page the agent was on). Surface mode is only published
    after the browser is actually ready, so a failed start cannot route later
    browser tools into a dead session.
    """
    global _surface_failure
    with _state_lock:
        os.environ["AGENT_BROWSER_NO_AUTO_DIALOG"] = "1"
        extensions = _surface_state.get("extensions") or []
        if extensions:
            os.environ["AGENT_BROWSER_EXTENSIONS"] = ",".join(extensions)
        _surface_state["session"] = SURFACE_SESSION

        if surface_mode_active() and _surface_is_healthy():
            _surface_failure = ""
            _sync_cdp_url()

            if viewport:
                try:
                    width = int(_clamp(viewport.get("width"), _MIN_VIEWPORT, _MAX_VIEWPORT))
                    height = int(_clamp(viewport.get("height"), _MIN_VIEWPORT, _MAX_VIEWPORT))
                    current = _surface_state.get("viewport") or {}
                    # Only when it changed: `set viewport` is a subprocess and
                    # re-encodes the whole screencast.
                    if width and height and (
                        current.get("width") != width or current.get("height") != height
                    ):
                        _set_viewport(width, height)
                except (TypeError, ValueError):
                    pass
            return surface_status()

        # Stale state from an earlier failed start: forget it before opening.
        _surface_state.update(
            {"stream_ws": "", "stream_port": 0, "cdp_url": "", "started_at": 0.0}
        )

        _surface_failure = ""
        opened = _open_with_retry("about:blank")
        if not opened.get("success"):
            _set_surface_mode(False)
            error = opened.get("error") or "failed to start the browser"
            _surface_failure = str(error)
            logger.warning("browser surface: open failed: %s", error)
            return {"success": False, "error": str(error)}

        status = _parse_stream_status(_run("stream", ["status"], timeout=30))
        port = _stream_port(status)
        if not status.get("enabled") or not port:
            enabled = _parse_stream_status(_run("stream", ["enable"], timeout=30))
            port = _stream_port(enabled)
            if not port:
                status = _parse_stream_status(_run("stream", ["status"], timeout=30))
                port = _stream_port(status)
        if not port:
            _set_surface_mode(False)
            _surface_failure = "browser stream did not report a port"
            return {
                "success": False,
                "error": _surface_failure,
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
        _set_surface_mode(True)
        _surface_failure = ""

        # Re-read the live endpoint (the daemon may have restarted during the
        # open retries) and apply the pane viewport to that final browser.
        _sync_cdp_url()

        if viewport:
            try:
                width = int(_clamp(viewport.get("width"), _MIN_VIEWPORT, _MAX_VIEWPORT))
                height = int(_clamp(viewport.get("height"), _MIN_VIEWPORT, _MAX_VIEWPORT))
                if width and height:
                    _set_viewport(width, height)
            except (TypeError, ValueError):
                pass

        if cdp_url:
            try:
                # Required for javascriptDialogOpening / dialogClosed events.
                _cdp_send("Page.enable", {})
            except Exception as exc:  # noqa: BLE001
                logger.debug("browser surface: Page.enable failed: %s", exc)
            try:
                _ensure_webauthn()
            except Exception as exc:  # noqa: BLE001
                logger.debug("browser surface: WebAuthn setup failed: %s", exc)
            try:
                # Auth challenges are surfaced to the panel. Other paused
                # requests are continued by the event loop automatically.
                _cdp_call(
                    "Fetch.enable",
                    {
                        "handleAuthRequests": True,
                        "patterns": [{"urlPattern": "*", "requestStage": "Request"}],
                    },
                )
                _surface_state["fetch_auth"] = True
            except Exception as exc:  # noqa: BLE001
                logger.debug("browser surface: Fetch auth setup failed: %s", exc)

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
            "dialog": _surface_state.get("dialog"),
            "auth": _surface_state.get("auth"),
            "permissions": dict(_surface_state.get("permissions") or {}),
            "extensions": list(_surface_state.get("extensions") or []),
            "webauthn": {
                "count": len(_surface_state.get("webauthn_credentials") or []),
                "authenticator": _surface_state.get("webauthn_authenticator") or "",
            },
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
            # Close only this profile's surface session. ``--all`` used to
            # kill every session in the daemon, including another window's.
            _run("close", [], timeout=20)
        except Exception:
            pass
        _set_surface_mode(False)
        _surface_failure = ""
        os.environ.pop("AGENT_BROWSER_NO_AUTO_DIALOG", None)
        os.environ.pop("AGENT_BROWSER_EXTENSIONS", None)
        _fetch_auth_requests.clear()
        _surface_state.update(
            {
                "stream_ws": "",
                "stream_port": 0,
                "cdp_url": "",
                "dialog": None,
                "auth": None,
                "fetch_auth": False,
                "webauthn_authenticator": "",
                "started_at": 0.0,
            }
        )
    with _cdp_lock:
        _close_cdp_locked()
    logger.info("browser surface detached")
    return {"success": True, "active": False}


# ── CDP input plumbing ────────────────────────────────────────────────────


def _cdp_ensure_state() -> None:
    """Fill connection fields that tests or older callers may omit."""
    _cdp_conn.setdefault("pending", [])
    _cdp_conn.setdefault("responses", {})
    _cdp_conn.setdefault("session_id", "")
    _cdp_conn.setdefault("next_id", 0)
    _cdp_conn.setdefault("reader", None)
    _cdp_conn.setdefault("generation", 0)
    _cdp_conn.setdefault("dead", False)
    if not isinstance(_cdp_conn.get("cond"), threading.Condition):
        _cdp_conn["cond"] = threading.Condition()
    if not hasattr(_cdp_conn.get("send_lock"), "acquire"):
        _cdp_conn["send_lock"] = threading.Lock()


def _close_cdp_locked() -> None:
    _cdp_ensure_state()
    ws = _cdp_conn.get("ws")
    _cdp_conn["generation"] = int(_cdp_conn.get("generation") or 0) + 1
    cond = _cdp_conn["cond"]
    with cond:
        _cdp_conn["dead"] = True
        cond.notify_all()
    if ws is not None:
        try:
            ws.close()
        except Exception:
            pass
    _cdp_conn.update(
        {
            "url": "",
            "ws": None,
            "next_id": 0,
            "pending": [],
            "session_id": "",
            "responses": {},
            "reader": None,
            "dead": False,
        }
    )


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
            _remember_cdp_event(data, ws)
            _flush_cdp_pending(ws)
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

    # A reconnect (navigation error, target swap) drops domain state. Re-enable
    # Fetch so a pending auth challenge can still be answered.
    if _surface_state.get("fetch_auth"):
        try:
            send(
                "Fetch.enable",
                {
                    "handleAuthRequests": True,
                    "patterns": [{"urlPattern": "*", "requestStage": "Request"}],
                },
            )
        except Exception:
            pass

    # Hand the socket over to the background reader so events (paused
    # requests, auth challenges, dialogs, WebAuthn) are handled even when no
    # command is in flight.
    generation = int(_cdp_conn.get("generation") or 0) + 1
    _cdp_conn["generation"] = generation
    _cdp_conn["dead"] = False
    reader = threading.Thread(
        target=_cdp_reader,
        args=(ws, generation),
        name="browser-surface-cdp",
        daemon=True,
    )
    _cdp_conn["reader"] = reader
    reader.start()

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


def _cdp_send(method: str, params: dict, requested_session: str = "") -> None:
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
                use_session = requested_session or session_id
                msg_id = _cdp_send_raw_locked(ws, method, params, use_session)
                _cdp_wait_locked(ws, method, msg_id)

                return
            except Exception as exc:
                _close_cdp_locked()
                if attempt == 1:
                    raise RuntimeError(f"CDP input failed: {exc}") from exc


def _cdp_call(method: str, params: Dict[str, Any], requested_session: str = "") -> Dict[str, Any]:
    """Like ``_cdp_send`` but returns the CDP ``result`` object."""
    cdp_url = _surface_state.get("cdp_url") or os.environ.get("BROWSER_CDP_URL", "")

    if not cdp_url:
        cdp_url = _refresh_cdp_url()

    if not cdp_url:
        raise RuntimeError("browser surface is not attached (no CDP URL)")

    with _cdp_lock:
        for attempt in range(2):
            try:
                if attempt:
                    cdp_url = _refresh_cdp_url() or cdp_url

                ws, session_id = _cdp_connect_locked(cdp_url)
                use_session = requested_session or session_id
                msg_id = _cdp_send_raw_locked(ws, method, params, use_session)

                return _cdp_wait_locked(ws, method, msg_id)
            except Exception as exc:
                _close_cdp_locked()
                if attempt == 1:
                    raise RuntimeError(f"CDP call failed: {exc}") from exc

    return {}


def _remember_cdp_event(data: Dict[str, Any], ws=None) -> None:
    """Keep the few page events the panel needs between CDP requests."""
    method = str(data.get("method") or "")
    params = data.get("params") if isinstance(data.get("params"), dict) else {}

    if method == "Page.javascriptDialogOpening":
        _surface_state["dialog"] = {
            "type": str(params.get("type") or "alert"),
            "message": str(params.get("message") or ""),
            "defaultPrompt": str(params.get("defaultPrompt") or ""),
            "url": str(params.get("url") or ""),
        }
    elif method == "Page.javascriptDialogClosed":
        _surface_state["dialog"] = None
    elif method == "Fetch.requestPaused":
        request_id = str(params.get("requestId") or "")
        # Auth challenges get their own event and must stay paused for the UI.
        if request_id and request_id not in _fetch_auth_requests:
            _queue_cdp_command(
                "Fetch.continueRequest",
                {"requestId": request_id},
                str(data.get("sessionId") or ""),
            )
    elif method == "Fetch.authRequired":
        request_id = str(params.get("requestId") or "")
        challenge = params.get("authChallenge") if isinstance(params.get("authChallenge"), dict) else {}
        if request_id:
            _fetch_auth_requests.add(request_id)
        request = params.get("request") if isinstance(params.get("request"), dict) else {}
        _surface_state["auth"] = {
            "origin": str(challenge.get("origin") or ""),
            "realm": str(challenge.get("realm") or ""),
            "requestId": request_id,
            "scheme": str(challenge.get("scheme") or "basic"),
            "sessionId": str(data.get("sessionId") or ""),
            "source": str(params.get("resourceType") or ""),
            "url": str(request.get("url") or ""),
        }
    elif method in {"WebAuthn.credentialAdded", "WebAuthn.credentialAsserted"}:
        credential = params.get("credential")
        if not isinstance(credential, dict) or not credential.get("credentialId"):
            return
        clean = _clean_credential(credential)
        if not clean.get("privateKey"):
            return
        current = [
            item
            for item in (_surface_state.get("webauthn_credentials") or [])
            if item.get("credentialId") != clean["credentialId"]
        ]
        current.append(clean)
        _surface_state["webauthn_credentials"] = current
        _save_webauthn_credentials(current)


def _pump_cdp_events() -> None:
    """Ensure the background reader is attached.

    Events (dialogs, auth challenges, paused requests) arrive continuously on
    the reader thread, so this only has to start a connection if none exists.
    """
    if _cdp_conn.get("ws") is None:
        try:
            _cdp_call("Page.getFrameTree", {})
        except Exception:
            pass


def _permissions_payload(origin: str, permissions: List[str]) -> Dict[str, Any]:
    return {
        "origin": str(origin or "").strip(),
        "permissions": [str(item) for item in permissions if str(item).strip()],
    }


def _cookies_for_url(url: str) -> List[Dict[str, Any]]:
    result = _cdp_call("Network.getCookies", {"urls": [str(url or "about:blank")]})
    cookies = result.get("cookies") if isinstance(result, dict) else None

    return cookies if isinstance(cookies, list) else []


def _clear_cookies_for_url(url: str) -> int:
    cookies = _cookies_for_url(url)
    removed = 0

    for cookie in cookies:
        name = cookie.get("name")
        if not name:
            continue
        params = {"name": str(name)}
        for field in ("domain", "path"):
            if cookie.get(field):
                params[field] = str(cookie[field])
        try:
            _cdp_call("Network.deleteCookies", params)
            removed += 1
        except Exception:
            pass

    return removed


def _set_cookies(cookies: List[Dict[str, Any]]) -> int:
    payload = []
    for cookie in cookies:
        if not isinstance(cookie, dict):
            continue
        name = str(cookie.get("name") or "").strip()
        value = cookie.get("value")

        if not name or value is None:
            continue
        entry: Dict[str, Any] = {"name": name, "value": str(value)}
        for field in ("domain", "path", "url", "sameSite"):
            if cookie.get(field):
                entry[field] = str(cookie[field])
        for field in ("httpOnly", "secure"):
            if isinstance(cookie.get(field), bool):
                entry[field] = cookie[field]
        if isinstance(cookie.get("expires"), (int, float)):
            entry["expires"] = float(cookie["expires"])
        payload.append(entry)

    if not payload:
        return 0
    _cdp_call("Network.setCookies", {"cookies": payload})

    return len(payload)


def import_cookies(cookies: List[Dict[str, Any]]) -> int:
    """Public wrapper for injecting cookies into the live browser context."""
    return _set_cookies(cookies)


# ── WebAuthn / passkeys ────────────────────────────────────────────────────
# CDP can back a virtual platform authenticator. Credentials are persisted so a
# site's passkey survives surface restarts. The private key lives only in this
# machine's Alice home; the file is created 0600 and never leaves the process.

_WEBAUTHN_FIELDS = (
    "credentialId",
    "isResidentCredential",
    "rpId",
    "privateKey",
    "userHandle",
    "signCount",
    "largeBlob",
)


def _webauthn_store_path() -> Path:
    try:
        from alice_constants import get_alice_home

        base = get_alice_home() / "browser"
    except Exception:
        base = Path.home() / ".alice" / "browser"

    base.mkdir(parents=True, exist_ok=True)

    return base / "webauthn.json"


def _clean_credential(credential: Dict[str, Any]) -> Dict[str, Any]:
    return {field: credential[field] for field in _WEBAUTHN_FIELDS if field in credential}


def _load_webauthn_credentials() -> List[Dict[str, Any]]:
    path = _webauthn_store_path()

    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return []

    credentials = payload.get("credentials") if isinstance(payload, dict) else None
    if not isinstance(credentials, list):
        return []

    return [
        _clean_credential(item)
        for item in credentials
        if isinstance(item, dict) and item.get("credentialId") and item.get("privateKey")
    ]


def _save_webauthn_credentials(credentials: List[Dict[str, Any]]) -> None:
    path = _webauthn_store_path()
    temp = path.with_suffix(".tmp")

    try:
        temp.write_text(json.dumps({"credentials": credentials}, indent=2), encoding="utf-8")
        os.chmod(temp, 0o600)
        temp.replace(path)
        os.chmod(path, 0o600)
    except Exception as exc:  # noqa: BLE001
        logger.debug("webauthn: could not persist credentials: %s", exc)
        try:
            temp.unlink()
        except OSError:
            pass


def _credential_summary(credential: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "credentialId": str(credential.get("credentialId") or ""),
        "isResidentCredential": bool(credential.get("isResidentCredential")),
        "rpId": str(credential.get("rpId") or ""),
        "signCount": int(credential.get("signCount") or 0)
        if str(credential.get("signCount") or "0").isdigit()
        else 0,
        "userHandle": str(credential.get("userHandle") or ""),
    }


def _ensure_webauthn() -> str:
    authenticator = str(_surface_state.get("webauthn_authenticator") or "")

    if authenticator:
        return authenticator

    try:
        # enableUI False keeps Chromium from opening a native dialog the panel
        # cannot see; the virtual authenticator answers create/get calls.
        _cdp_call("WebAuthn.enable", {"enableUI": False})
    except Exception:
        # Already enabled is fine.
        pass

    result = _cdp_call(
        "WebAuthn.addVirtualAuthenticator",
        {
            "options": {
                "protocol": "ctap2",
                "ctap2Version": "ctap2_1",
                "transport": "internal",
                "hasResidentKey": True,
                "hasUserVerification": True,
                "isUserVerified": True,
                "automaticPresenceSimulation": True,
            }
        },
    )
    authenticator = str((result or {}).get("authenticatorId") or "")

    if not authenticator:
        raise RuntimeError("CDP did not return a virtual authenticator id")

    _surface_state["webauthn_authenticator"] = authenticator
    credentials = _load_webauthn_credentials()

    for credential in credentials:
        try:
            _cdp_call(
                "WebAuthn.addCredential",
                {"authenticatorId": authenticator, "credential": credential},
            )
        except Exception as exc:  # noqa: BLE001
            logger.debug("webauthn: could not restore credential: %s", exc)

    _surface_state["webauthn_credentials"] = credentials

    return authenticator


def _webauthn_status() -> Dict[str, Any]:
    authenticator = _ensure_webauthn()
    try:
        result = _cdp_call("WebAuthn.getCredentials", {"authenticatorId": authenticator})
        credentials = result.get("credentials") if isinstance(result, dict) else None
    except Exception:
        credentials = None

    if isinstance(credentials, list):
        clean = [_clean_credential(item) for item in credentials if isinstance(item, dict)]
        _surface_state["webauthn_credentials"] = clean
        _save_webauthn_credentials(clean)

    saved = _surface_state.get("webauthn_credentials") or []

    return {
        "authenticatorId": authenticator,
        "count": len(saved),
        "credentials": [_credential_summary(item) for item in saved],
    }


def _webauthn_clear() -> None:
    authenticator = _ensure_webauthn()

    try:
        _cdp_call("WebAuthn.clearCredentials", {"authenticatorId": authenticator})
    except Exception:
        pass

    _surface_state["webauthn_credentials"] = []
    _save_webauthn_credentials([])


def _evaluate(expression: str) -> Dict[str, Any]:
    if _surface_state.get("cdp_url"):
        _sync_cdp_url()
    result = _cdp_call(
        "Runtime.evaluate",
        {"expression": expression, "returnByValue": True, "awaitPromise": True},
    )
    value = result.get("result") if isinstance(result, dict) else None

    if isinstance(value, dict) and value.get("subtype") == "error":
        raise RuntimeError(str(value.get("description") or "page evaluation failed"))

    return value if isinstance(value, dict) else {}


def _find_in_page(query: str, backwards: bool = False) -> Dict[str, Any]:
    text = str(query or "").strip()

    if not text:
        return {"found": False, "count": 0}

    payload = json.dumps(text)
    backwards_js = "true" if backwards else "false"
    value = _evaluate(
        "(() => {"
        f"const text = {payload};"
        "const body = (document.body && document.body.innerText) || '';"
        "const haystack = body.toLowerCase();"
        "const needle = text.toLowerCase();"
        "let count = 0; let at = haystack.indexOf(needle);"
        "while (at !== -1) { count += 1; at = haystack.indexOf(needle, at + needle.length); }"
        f"const found = window.find(text, false, {backwards_js}, true, false, false, false);"
        "return { found: !!found, count };"
        "})()"
    )

    return {
        "found": bool(value.get("found")),
        "count": int(value.get("count") or 0) if str(value.get("count", "")).lstrip("-").isdigit() else 0,
    }


def _inspect_at(x: float, y: float) -> Dict[str, Any]:
    value = _evaluate(
        "(() => {"
        f"const el = document.elementFromPoint({_clamp(x, 0, _MAX_COORD)}, {_clamp(y, 0, _MAX_COORD)});"
        "if (!el) return null;"
        "const text = (el.innerText || el.textContent || '').trim().slice(0, 500);"
        "const selector = el.id ? '#' + el.id : el.tagName.toLowerCase();"
        "return { selector, tag: el.tagName.toLowerCase(), text };"
        "})()"
    )

    return {
        "selector": str(value.get("selector") or ""),
        "tag": str(value.get("tag") or ""),
        "text": str(value.get("text") or ""),
    }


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
            _set_viewport(width, height)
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
        result = _open_with_retry(str(kwargs.get("url") or "").strip())
        if result.get("success"):
            _sync_cdp_url()
        return {"success": bool(result.get("success")), "data": result.get("data"), "error": result.get("error")}
    if action in {"back", "forward", "reload", "stop"}:
        result = _run(action, [], timeout=30)
        return {"success": bool(result.get("success")), "error": result.get("error")}
    if action == "zoom":
        result = _run("set", ["zoom", str(kwargs.get("level") or 1)], timeout=20)
        return {"success": bool(result.get("success")), "error": result.get("error")}
    if action == "dialogs":
        _pump_cdp_events()
        return {"success": True, "data": {"dialog": _surface_state.get("dialog")}}
    if action == "dialog":
        accept = bool(kwargs.get("accept", True))
        params: Dict[str, Any] = {"accept": accept}
        prompt = kwargs.get("prompt")
        if prompt is not None:
            params["promptText"] = str(prompt)
        try:
            _cdp_call("Page.handleJavaScriptDialog", params)
        except Exception as exc:  # noqa: BLE001
            return {"success": False, "error": str(exc)}
        _surface_state["dialog"] = None
        return {"success": True}
    if action == "permissions":
        origin = str(kwargs.get("origin") or "").strip()
        permissions = kwargs.get("permissions")
        if not origin or not isinstance(permissions, list):
            return {"success": False, "error": "permissions requires origin and a permissions list"}
        try:
            _cdp_call("Browser.grantPermissions", _permissions_payload(origin, permissions))
        except Exception as exc:  # noqa: BLE001
            return {"success": False, "error": str(exc)}
        grants = dict(_surface_state.get("permissions") or {})
        grants[origin] = [str(item) for item in permissions]
        _surface_state["permissions"] = grants
        return {"success": True, "data": {"origin": origin, "permissions": grants[origin]}}
    if action == "permissions_reset":
        try:
            _cdp_call("Browser.resetPermissions", {})
        except Exception as exc:  # noqa: BLE001
            return {"success": False, "error": str(exc)}
        _surface_state["permissions"] = {}
        return {"success": True}
    if action == "cookies":
        try:
            cookies = _cookies_for_url(str(kwargs.get("url") or "about:blank"))
        except Exception as exc:  # noqa: BLE001
            return {"success": False, "error": str(exc)}
        return {"success": True, "data": {"cookies": cookies}}
    if action == "cookies_clear":
        try:
            removed = _clear_cookies_for_url(str(kwargs.get("url") or "about:blank"))
        except Exception as exc:  # noqa: BLE001
            return {"success": False, "error": str(exc)}
        return {"success": True, "data": {"removed": removed}}
    if action == "cookies_import":
        cookies = kwargs.get("cookies")
        if not isinstance(cookies, list):
            return {"success": False, "error": "cookies_import requires a cookies list"}
        try:
            imported = _set_cookies(cookies)
        except Exception as exc:  # noqa: BLE001
            return {"success": False, "error": str(exc)}
        return {"success": True, "data": {"imported": imported}}
    if action == "credentials":
        username = str(kwargs.get("username") or "")
        password = str(kwargs.get("password") or "")
        if not username:
            return {"success": False, "error": "credentials requires a username"}
        result = _run("set", ["credentials", username, password], timeout=20)
        return {"success": bool(result.get("success")), "error": result.get("error")}
    if action == "extensions":
        return {"success": True, "data": {"extensions": list(_surface_state.get("extensions") or [])}}
    if action == "extensions_set":
        paths = kwargs.get("paths")
        if not isinstance(paths, list):
            return {"success": False, "error": "extensions_set requires a paths list"}
        _surface_state["extensions"] = [str(item) for item in paths if str(item).strip()]
        return {"success": True, "data": {"extensions": list(_surface_state["extensions"])}}
    if action == "extensions_restart":
        paths = _surface_state.get("extensions") or []
        try:
            close_surface()
            if paths:
                os.environ["AGENT_BROWSER_EXTENSIONS"] = ",".join(paths)
            else:
                os.environ.pop("AGENT_BROWSER_EXTENSIONS", None)
            status = ensure_surface()
        except Exception as exc:  # noqa: BLE001
            return {"success": False, "error": str(exc)}
        return status
    if action == "auth":
        # Once a challenge is pending, do not pump: a navigation error can make
        # the old page target unreachable and reattaching would drop the request
        # id the challenge belongs to.
        if not _surface_state.get("auth"):
            _pump_cdp_events()
        current = _surface_state.get("auth")
        public = (
            {key: value for key, value in current.items() if key not in {"requestId", "sessionId"}}
            if isinstance(current, dict)
            else None
        )
        return {"success": True, "data": {"auth": public}}
    if action == "auth_respond":
        current = _surface_state.get("auth")
        request_id = str((current or {}).get("requestId") or "")
        if not request_id:
            return {"success": False, "error": "no pending HTTP authentication challenge"}
        choice = str(kwargs.get("choice") or "provide").lower()
        response: Dict[str, Any] = {
            "response": "CancelAuth" if choice == "cancel" else "ProvideCredentials"
        }
        if response["response"] == "ProvideCredentials":
            response["username"] = str(kwargs.get("username") or "")
            response["password"] = str(kwargs.get("password") or "")
        challenge_session = str((current or {}).get("sessionId") or "")
        params = {"requestId": request_id, "authChallengeResponse": response}
        try:
            _cdp_call("Fetch.continueWithAuth", params, challenge_session)
        except Exception:
            # The original challenge connection is gone. Re-enable on the
            # current target and retry once before reporting failure.
            try:
                _cdp_call(
                    "Fetch.enable",
                    {
                        "handleAuthRequests": True,
                        "patterns": [{"urlPattern": "*", "requestStage": "Request"}],
                    },
                    challenge_session,
                )
                _surface_state["fetch_auth"] = True
                _cdp_call("Fetch.continueWithAuth", params, challenge_session)
            except Exception as exc:  # noqa: BLE001
                _fetch_auth_requests.discard(request_id)
                _surface_state["auth"] = None

                return {"success": False, "error": str(exc)}
        _fetch_auth_requests.discard(request_id)
        _surface_state["auth"] = None
        return {"success": True}
    if action == "webauthn_status":
        try:
            status = _webauthn_status()
        except Exception as exc:  # noqa: BLE001
            return {"success": False, "error": str(exc)}
        return {"success": True, "data": status}
    if action == "webauthn_clear":
        try:
            _webauthn_clear()
        except Exception as exc:  # noqa: BLE001
            return {"success": False, "error": str(exc)}
        return {"success": True}
    if action == "find":
        try:
            found = _find_in_page(str(kwargs.get("query") or ""), bool(kwargs.get("backwards")))
        except Exception as exc:  # noqa: BLE001
            return {"success": False, "error": str(exc)}
        return {"success": True, "data": found}
    if action == "inspect":
        try:
            inspected = _inspect_at(kwargs.get("x"), kwargs.get("y"))
        except Exception as exc:  # noqa: BLE001
            return {"success": False, "error": str(exc)}
        return {"success": True, "data": inspected}
    if action == "hard_reload":
        try:
            _cdp_send("Page.reload", {"ignoreCache": True})
        except Exception as exc:  # noqa: BLE001
            return {"success": False, "error": str(exc)}
        return {"success": True}
    if action == "viewport":
        width = int(_clamp(kwargs.get("width"), _MIN_VIEWPORT, _MAX_VIEWPORT))
        height = int(_clamp(kwargs.get("height"), _MIN_VIEWPORT, _MAX_VIEWPORT))
        if not width or not height:
            return {"success": False, "error": "viewport requires width and height"}
        ok = _set_viewport(width, height)
        return {"success": ok, "error": None if ok else "could not set the browser viewport"}
    if action == "tabs":
        result = _run("tab", ["list"], timeout=20)
        return {"success": bool(result.get("success")), "data": result.get("data"), "error": result.get("error")}
    if action == "tab_new":
        result = _run("tab", ["new", str(kwargs.get("url") or "about:blank")], timeout=60)
        if result.get("success"):
            _sync_cdp_url()
        return {"success": bool(result.get("success")), "data": result.get("data"), "error": result.get("error")}
    if action == "tab_select":
        result = _run("tab", [str(kwargs.get("target") or "")], timeout=30)
        if result.get("success"):
            _sync_cdp_url()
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
    "prepare_surface_for_tool",
    "surface_act",
    "surface_input",
    "surface_failure_reason",
    "surface_mode_active",
    "surface_status",
]
