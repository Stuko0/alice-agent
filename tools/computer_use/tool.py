"""Entry point for the `computer_use` tool.

Universal (any-model) desktop control across macOS, Windows, and Linux via
cua-driver's background computer-use primitive. Replaces #4562's
Anthropic-native `computer_20251124` approach — the schema here is standard
OpenAI function-calling so every tool-capable model can drive it.

Linux is the most recent runtime (X11 + Wayland, via cua-driver-rs's
AT-SPI tree path); it is enabled here alongside macOS and Windows. When a
host's display server or accessibility stack isn't reachable, cua-driver's
`health_report` (surfaced by `alice computer-use doctor`) reports the
exact blocked check rather than the toolset silently failing.

Return contract
---------------
For text-only results (wait, key, list_apps, focus_app, failures, etc.):
  JSON string.

For captures / actions with `capture_after=True`:
  A dict wrapped as the OpenAI-style multi-part tool-message content:

      {
        "_multimodal": True,
        "content": [
            {"type": "text", "text": "<human-readable summary + SOM index>"},
            {"type": "image_url",
             "image_url": {"url": "data:image/png;base64,<b64>"}},
        ],
        "text_summary": "<text used for fallback string content>",
      }

  run_agent.py's tool-message builder inspects `_multimodal` and emits a
  list-shaped `content` for OpenAI-compatible providers. The Anthropic
  adapter splices the base64 image into a `tool_result` block (see
  `agent/anthropic_adapter.py`). Every provider that supports multi-part
  tool content gets the image; text-only providers see the summary only.
"""

from __future__ import annotations

import base64
import json
import logging
from collections import deque
import os
from pathlib import Path
import re
import struct
import sys
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

from tools.computer_use.backend import (
    ActionResult,
    CaptureResult,
    ComputerUseBackend,
    UIElement,
)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Approval & safety
# ---------------------------------------------------------------------------

_approval_callback = None
_loop_history: "deque[tuple[float, tuple]]" = deque(maxlen=64)
_loop_lock = threading.Lock()
_LOOP_WINDOW_S = 20.0
_LOOP_LIMIT = 3

# Per-strategy budget: repeating the same *approach* after the screen did not
# change is the classic CUA failure loop. Distinct strategies get their own
# budget so "click by index failed, try coordinates" is still allowed.
_strategy_history: "deque[tuple[float, tuple]]" = deque(maxlen=128)
_STRATEGY_WINDOW_S = 30.0
_STRATEGY_LIMIT = 2


def _strategy_key(action: str, args: Dict[str, Any]) -> tuple:
    if args.get("element") is not None:
        approach = "element"
    elif args.get("coordinate") or (args.get("x") is not None and args.get("y") is not None):
        approach = "coordinates"
    elif args.get("target"):
        approach = "grounded"
    elif args.get("keys"):
        approach = "key"
    elif args.get("text") is not None or args.get("value") is not None:
        approach = "text"
    else:
        approach = "default"
    return (action, approach, str(args.get("app") or ""))


def _strategy_budget_reason(action: str, args: Dict[str, Any]) -> Optional[str]:
    if action not in _VERIFY_ACTIONS:
        return None
    key = _strategy_key(action, args)
    now = time.time()
    with _loop_lock:
        recent = [t for t, k in _strategy_history if k == key and now - t < _STRATEGY_WINDOW_S]
        if len(recent) >= _STRATEGY_LIMIT:
            return (
                f"{action} via {key[1]} produced no change {len(recent)} times in "
                f"{int(_STRATEGY_WINDOW_S)}s. Switch strategy: re-capture with app=<name>, "
                "use find/wait_for, action='ground', or explicit coordinates."
            )
    return None


def _record_no_change(action: str, args: Dict[str, Any]) -> None:
    with _loop_lock:
        _strategy_history.append((time.time(), _strategy_key(action, args)))


def _reset_loop_guard_for_tests() -> None:
    with _loop_lock:
        _loop_history.clear()


def _loop_guard_reason(action: str, args: Dict[str, Any]) -> Optional[str]:
    """Return an error if the same destructive action is repeating blindly."""
    if action in _SAFE_ACTIONS:
        with _loop_lock:
            _loop_history.clear()
        return None
    try:
        from alice_cli.config import load_config

        cu = (load_config() or {}).get("computer_use") or {}
        if not cu.get("loop_guard", True):
            return None
    except Exception:
        pass
    coordinate = args.get("coordinate")
    key = (
        action,
        args.get("app"),
        args.get("element"),
        tuple(coordinate) if isinstance(coordinate, (list, tuple)) else None,
        str(args.get("text") or "")[:80],
        str(args.get("keys") or ""),
    )
    now = time.monotonic()
    with _loop_lock:
        while _loop_history and now - _loop_history[0][0] > _LOOP_WINDOW_S:
            _loop_history.popleft()
        repeats = sum(1 for _ts, item in _loop_history if item == key)
        if repeats >= _LOOP_LIMIT - 1:
            return (
                f"loop guard: {action} {key[2] or key[3] or key[1] or ''} repeated "
                f"{repeats} times without a capture; re-capture and verify the "
                "screen before retrying"
            )
        _loop_history.append((now, key))
    return None


def set_approval_callback(cb) -> None:
    """Register a callback for computer_use approval prompts (used by CLI).

    Matches the terminal_tool._approval_callback pattern. The callback
    receives (action, args, summary) and returns one of:
      "approve_once" | "approve_session" | "always_approve" | "deny".
    """
    global _approval_callback
    _approval_callback = cb


# Actions that read, not mutate. Always allowed.
_SAFE_ACTIONS = frozenset({"capture", "wait", "list_apps", "capabilities"})

# Actions that mutate user-visible state. Go through approval.
_DESTRUCTIVE_ACTIONS = frozenset({
    "click", "double_click", "right_click", "middle_click",
    "drag", "scroll", "type", "key", "set_value", "focus_app",
})

# Hard-blocked key combinations. Mirrored from #4562 — these are destructive
# regardless of approval level (e.g. logout kills the session Alice runs in).
_BLOCKED_KEY_COMBOS = {
    frozenset({"cmd", "shift", "backspace"}),   # empty trash
    frozenset({"cmd", "option", "backspace"}),   # force delete
    frozenset({"cmd", "ctrl", "q"}),             # lock screen
    frozenset({"cmd", "shift", "q"}),            # log out
    frozenset({"cmd", "option", "shift", "q"}),  # force log out
    # Windows secure/session shortcuts. The Windows driver accepts Win-key
    # combos, and Alt is canonicalized to option below, so block the
    # destructive variants before any backend sees them.
    frozenset({"win", "l"}),
    frozenset({"ctrl", "option", "delete"}),
    frozenset({"ctrl", "option", "del"}),
    frozenset({"option", "f4"}),
    # Linux session/VT shortcuts.
    frozenset({"ctrl", "option", "backspace"}),
    frozenset({"option", "sysrq"}),
}
for _n in range(1, 13):
    _BLOCKED_KEY_COMBOS.add(frozenset({"ctrl", "option", f"f{_n}"}))

_KEY_ALIASES = {
    "command": "cmd", "control": "ctrl", "alt": "option", "⌘": "cmd", "⌥": "option",
    "windows": "win", "super": "win", "meta": "win",
}


def _canon_key_combo(keys: str) -> frozenset:
    parts = [p.strip().lower() for p in re.split(r"\s*\+\s*", keys) if p.strip()]
    parts = [_KEY_ALIASES.get(p, p) for p in parts]
    return frozenset(parts)


# Dangerous text patterns for the `type` action. Same list as #4562.
_BLOCKED_TYPE_PATTERNS = [
    re.compile(r"curl\s+[^|]*\|\s*bash", re.IGNORECASE),
    re.compile(r"curl\s+[^|]*\|\s*sh", re.IGNORECASE),
    re.compile(r"wget\s+[^|]*\|\s*bash", re.IGNORECASE),
    re.compile(r"\bsudo\s+rm\s+-[rf]", re.IGNORECASE),
    re.compile(r"\brm\s+-rf\s+/\s*$", re.IGNORECASE),
    re.compile(r":\s*\(\)\s*\{\s*:\|:\s*&\s*\}", re.IGNORECASE),  # fork bomb
]


def _is_blocked_type(text: str) -> Optional[str]:
    for pat in _BLOCKED_TYPE_PATTERNS:
        if pat.search(text):
            return pat.pattern
    return None


# ---------------------------------------------------------------------------
# Backend selection — env-swappable for tests
# ---------------------------------------------------------------------------

# Per-process cached backend; lazily instantiated on first call.
_backend_lock = threading.Lock()
_backend: Optional[ComputerUseBackend] = None
# Session-scoped approval state.
_session_auto_approve = False
_always_allow: set = set()  # action names the user unlocked for the session


def _configured_backend_name() -> str:
    """Resolve the backend from config.yaml, then the legacy env override."""
    env = os.environ.get("ALICE_COMPUTER_USE_BACKEND", "").strip().lower()
    if env:
        return env
    try:
        from alice_cli.config import load_config

        cu = (load_config() or {}).get("computer_use") or {}
        if isinstance(cu, dict):
            return str(cu.get("backend") or "auto").strip().lower()
    except Exception:
        pass
    return "auto"


def _get_backend() -> ComputerUseBackend:
    global _backend
    with _backend_lock:
        if _backend is None:
            backend_name = _configured_backend_name()
            if backend_name in {"portal", "xdg-portal"}:
                from tools.computer_use.portal_backend import XDGPortalBackend
                _backend = XDGPortalBackend()
            elif backend_name == "terminator":
                from tools.computer_use.terminator_backend import TerminatorBackend
                _backend = TerminatorBackend()
            elif backend_name in {"cua", "cua-driver"}:
                from tools.computer_use.cua_backend import CuaDriverBackend
                _backend = CuaDriverBackend()
            elif backend_name == "wayland":
                from tools.computer_use.wayland_backend import WaylandBackend
                _backend = WaylandBackend()
            elif backend_name == "atspi":
                from tools.computer_use.atspi_backend import ATSPIBackend
                _backend = ATSPIBackend()
            elif backend_name in {"windows-native", "windows"}:
                from tools.computer_use.windows_backend import WindowsBackend
                _backend = WindowsBackend()
            elif backend_name == "noop":  # pragma: no cover
                _backend = _NoopBackend()
            elif backend_name in {"auto", ""}:
                # Linux: prefer the accessibility tree (widgets, native
                # actions) over the window-only compositor path. cua-driver's
                # Linux path is X11-only, so on Wayland it is the fallback.
                if sys.platform == "linux":
                    from tools.computer_use.portal_backend import (
                        XDGPortalBackend,
                        portal_available,
                    )
                    if portal_available():
                        _backend = XDGPortalBackend()
                    from tools.computer_use.atspi_backend import (
                        ATSPIBackend,
                        atspi_available,
                    )
                    from tools.computer_use.gnome_backend import (
                        GNOMBackend,
                        gnome_available,
                    )
                    from tools.computer_use.kwin_backend import (
                        KWinBackend,
                        kwin_available,
                    )
                    from tools.computer_use.wayland_backend import (
                        WaylandBackend,
                        wayland_backend_available,
                    )
                    from tools.computer_use.wlroots_backend import (
                        WlrootsBackend,
                        wlroots_available,
                    )

                    _has_screen = (
                        gnome_available()
                        or kwin_available()
                        or wlroots_available()
                        or wayland_backend_available()
                    )
                    if atspi_available() and _has_screen:
                        _backend = ATSPIBackend()
                    elif gnome_available():
                        _backend = GNOMBackend()
                    elif kwin_available():
                        _backend = KWinBackend()
                    elif wlroots_available():
                        _backend = WlrootsBackend()
                    elif wayland_backend_available():
                        _backend = WaylandBackend()
                    else:
                        from tools.computer_use.cua_backend import CuaDriverBackend
                        _backend = CuaDriverBackend()
                elif sys.platform == "win32":
                    # Terminator MCP first (UIA tree over MCP), then cua-driver
                    # and the native Windows fallback.
                    from tools.computer_use.terminator_backend import (
                        TerminatorBackend,
                        terminator_available,
                    )
                    if terminator_available():
                        _backend = TerminatorBackend()
                    # cua-driver first (UIA + SendInput); the native Windows
                    # backend is the fallback when the binary is absent.
                    from tools.computer_use.cua_backend import (
                        CuaDriverBackend,
                        cua_driver_binary_available,
                    )
                    from tools.computer_use.windows_backend import (
                        WindowsBackend,
                        windows_backend_available,
                    )

                    if cua_driver_binary_available():
                        _backend = CuaDriverBackend()
                    elif windows_backend_available():
                        _backend = WindowsBackend()
                    else:
                        raise RuntimeError(
                            "No Windows computer-use backend available: "
                            "install cua-driver or `pip install uiautomation mss`."
                        )
                else:
                    from tools.computer_use.cua_backend import CuaDriverBackend
                    _backend = CuaDriverBackend()
            else:
                raise RuntimeError(f"Unknown computer_use.backend={backend_name!r}")
            try:
                _backend.start()
            except Exception:
                # Don't cache a backend whose start() failed (e.g. a lazy
                # dependency install was declined / failed). The next call
                # retries cleanly instead of returning a half-initialised
                # backend.
                _backend = None
                raise
        return _backend


def reset_backend_for_tests() -> None:  # pragma: no cover
    """Test helper — tear down the cached backend."""
    global _backend, _session_auto_approve, _always_allow
    with _backend_lock:
        if _backend is not None:
            try:
                _backend.stop()
            except Exception:
                pass
        _backend = None
    _session_auto_approve = False
    _always_allow = set()


class _NoopBackend(ComputerUseBackend):  # pragma: no cover
    """Test/CI stub. Records calls; returns trivial results."""

    def __init__(self) -> None:
        self.calls: List[Tuple[str, Dict[str, Any]]] = []
        self._started = False

    def start(self) -> None: self._started = True
    def stop(self) -> None: self._started = False
    def is_available(self) -> bool: return True

    def capture(
        self,
        mode: str = "som",
        app: Optional[str] = None,
        monitor: Optional[str] = None,
    ) -> CaptureResult:
        self.calls.append(("capture", {"mode": mode, "app": app, "monitor": monitor}))
        return CaptureResult(mode=mode, width=1024, height=768, png_b64=None,
                             elements=[], app=app or "", window_title="",
                             capabilities=self.capabilities())

    def click(self, **kw) -> ActionResult:
        self.calls.append(("click", kw))
        return ActionResult(ok=True, action="click")

    def drag(self, **kw) -> ActionResult:
        self.calls.append(("drag", kw))
        return ActionResult(ok=True, action="drag")

    def scroll(self, **kw) -> ActionResult:
        self.calls.append(("scroll", kw))
        return ActionResult(ok=True, action="scroll")

    def type_text(self, text: str, element: Optional[int] = None) -> ActionResult:
        self.calls.append(("type", {"text": text}))
        return ActionResult(ok=True, action="type")

    def key(self, keys: str) -> ActionResult:
        self.calls.append(("key", {"keys": keys}))
        return ActionResult(ok=True, action="key")

    def list_apps(self) -> List[Dict[str, Any]]:
        self.calls.append(("list_apps", {}))
        return []

    def focus_app(self, app: str, raise_window: bool = False) -> ActionResult:
        self.calls.append(("focus_app", {"app": app, "raise": raise_window}))
        return ActionResult(ok=True, action="focus_app")

    def set_value(self, value: str, element: Optional[int] = None) -> ActionResult:
        self.calls.append(("set_value", {"value": value, "element": element}))
        return ActionResult(ok=True, action="set_value")


# ---------------------------------------------------------------------------
# Dispatch
# ---------------------------------------------------------------------------

def handle_computer_use(args: Dict[str, Any], **kwargs) -> Any:
    """Main entry point — dispatched by tools.registry.

    Returns either a JSON string (text-only) or a dict marked `_multimodal`
    (image + summary) which run_agent.py wraps into the tool message.
    """
    action = (args.get("action") or "").strip().lower()
    if not action:
        return json.dumps({"error": "missing `action`"})

    # Safety: validate actions before approval prompt.
    if action == "type":
        text = args.get("text", "")
        pat = _is_blocked_type(text)
        if pat:
            return json.dumps({
                "error": f"blocked pattern in type text: {pat!r}",
                "hint": "Dangerous shell patterns cannot be typed via computer_use.",
            })

    if action == "key":
        keys = args.get("keys", "")
        combo = _canon_key_combo(keys)
        for blocked in _BLOCKED_KEY_COMBOS:
            if blocked.issubset(combo) and len(blocked) <= len(combo):
                return json.dumps({
                    "error": f"blocked key combo: {sorted(blocked)}",
                    "hint": "Destructive system shortcuts are hard-blocked.",
                })

    loop_error = _loop_guard_reason(action, args)
    if loop_error:
        return json.dumps({"error": loop_error, "action": action})
    strategy_error = _strategy_budget_reason(action, args)
    if strategy_error:
        return json.dumps({"error": strategy_error, "action": action})

    # Approval gate (destructive actions only).
    if action in _DESTRUCTIVE_ACTIONS:
        err = _request_approval(action, args)
        if err is not None:
            return err

    # Dispatch to backend.
    try:
        backend = _get_backend()
    except Exception as e:
        return json.dumps({
            "error": f"computer_use backend unavailable: {e}",
            "hint": "If the cua-driver binary is missing, run `alice computer-use install`. "
                    "If a Python dependency is missing, the error above shows the exact install command.",
        })

    try:
        result = _dispatch(backend, action, args)
    except Exception as e:
        logger.exception("computer_use %s failed", action)
        # TimeoutError and several subprocess exceptions have an empty str();
        # `"capture failed: "` told the model nothing. Always include the type
        # so the failure is diagnosable and the loop warning can be acted on.
        detail = str(e).strip()
        if not detail:
            detail = type(e).__name__
        result = json.dumps({"error": f"{action} failed: {type(e).__name__}: {detail}"})
    _audit_action(action, args, result)
    return result


def _audit_action(action: str, args: Dict[str, Any], result: Any) -> None:
    """Append a one-line action audit when ``computer_use.audit`` is enabled."""
    try:
        from alice_cli.config import load_config

        cu = (load_config() or {}).get("computer_use") or {}
        if not cu.get("audit", False):
            return
        import json as _json
        import time as _time
        from alice_constants import get_alice_home

        path = get_alice_home() / "logs" / "computer_use_audit.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        ok = None
        if isinstance(result, str):
            try:
                ok = _json.loads(result).get("ok")
            except Exception:
                pass
        record = {
            "ts": _time.strftime("%Y-%m-%dT%H:%M:%SZ", _time.gmtime()),
            "action": action,
            "app": args.get("app"),
            "element": args.get("element"),
            "coordinate": args.get("coordinate"),
            "ok": ok,
        }
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(_json.dumps(record, ensure_ascii=False) + "\n")
    except Exception:
        pass


def _request_approval(action: str, args: Dict[str, Any]) -> Optional[str]:
    """Return None if approved, or a JSON error string if denied."""
    global _session_auto_approve, _always_allow
    if _session_auto_approve:
        return None
    if action in _always_allow:
        return None
    cb = _approval_callback
    if cb is None:
        # No approval UI wired. Fail open only when the user has not asked
        # for approvals; otherwise deny with an actionable error.
        try:
            from alice_cli.config import load_config

            cu = (load_config() or {}).get("computer_use") or {}
            if bool(cu.get("require_approval", False)):
                return json.dumps({
                    "error": "approval required: wire an approval callback or "
                             "set computer_use.require_approval: false",
                    "action": action,
                })
        except Exception:
            pass
        return None
    summary = _summarize_action(action, args)
    try:
        verdict = cb(action, args, summary)
    except Exception as e:
        logger.warning("approval callback failed: %s", e)
        verdict = "deny"
    if verdict == "approve_once":
        return None
    if verdict == "approve_session" or verdict == "always_approve":
        _always_allow.add(action)
        if verdict == "always_approve":
            _session_auto_approve = True
        return None
    return json.dumps({"error": "denied by user", "action": action})


def _summarize_action(action: str, args: Dict[str, Any]) -> str:
    if action in {"click", "double_click", "right_click", "middle_click"}:
        if args.get("element") is not None:
            return f"{action} element #{args['element']}"
        coord = args.get("coordinate")
        if coord:
            return f"{action} at {tuple(coord)}"
        return action
    if action == "drag":
        src = args.get("from_element") or args.get("from_coordinate")
        dst = args.get("to_element") or args.get("to_coordinate")
        return f"drag {src} → {dst}"
    if action == "scroll":
        return f"scroll {args.get('direction', '?')} x{args.get('amount', 3)}"
    if action == "type":
        text = args.get("text", "")
        return f"type {text[:60]!r}" + ("..." if len(text) > 60 else "")
    if action == "key":
        return f"key {args.get('keys', '')!r}"
    if action == "focus_app":
        return f"focus {args.get('app', '')!r}" + (" (raise)" if args.get("raise_window") else "")
    return action


def _capture_after_default() -> bool:
    try:
        from alice_cli.config import load_config

        cu = (load_config() or {}).get("computer_use") or {}
        return bool(cu.get("capture_after", False))
    except Exception:
        return False


def _dispatch(backend: ComputerUseBackend, action: str, args: Dict[str, Any]) -> Any:
    backend._last_action_args = args
    if "capture_after" in args and args.get("capture_after") is not None:
        capture_after = bool(args.get("capture_after"))
    else:
        capture_after = _capture_after_default()

    if action == "capture":
        mode = str(args.get("mode", "som"))
        if mode not in {"som", "vision", "ax"}:
            return json.dumps({"error": f"bad mode {mode!r}; use som|vision|ax"})
        capture_kwargs = {
            "mode": mode,
            "app": args.get("app"),
            "monitor": args.get("monitor"),
        }
        if args.get("all_apps") is not None:
            capture_kwargs["all_apps"] = bool(args["all_apps"])
        if args.get("region") is not None:
            capture_kwargs["region"] = args["region"]
        try:
            cap = backend.capture(**capture_kwargs)
        except TypeError as exc:
            if "all_apps" not in str(exc) and "region" not in str(exc):
                raise
            # Backends without the opt-in still work with the default scope.
            capture_kwargs.pop("all_apps", None)
            capture_kwargs.pop("region", None)
            cap = backend.capture(**capture_kwargs)
        # Remember the frame and scope for post-action verification and for
        # capture_after (which must re-capture the same app, not the current
        # frontmost window after a focus change).
        backend._last_capture_png = cap.png_b64
        backend._last_capture_args = capture_kwargs
        backend._last_app = capture_kwargs.get("app")
        return _capture_response(cap, max_elements=_coerce_max_elements(args.get("max_elements")))

    if action == "capabilities":
        try:
            caps = backend.capabilities()
        except Exception as exc:  # pragma: no cover - defensive
            return json.dumps({"error": f"capabilities failed: {exc}"})
        return json.dumps({"capabilities": caps})

    if action in {"find", "wait_for", "assert_visible"}:
        query = str(args.get("query") or "").strip().lower()
        role = str(args.get("role") or "").strip().lower()
        app = args.get("app")
        if not query and not role:
            return json.dumps({"error": f"{action} requires `query` and/or `role`"})
        deadline = time.time() + (
            min(float(args.get("timeout", 10) or 10), 60.0)
            if action == "wait_for" else 0.0
        )
        while True:
            cap = backend.capture(mode="ax", app=app)
            matches = [
                el for el in cap.elements
                if (not role or role in str(el.role).lower())
                and (
                    not query
                    or query in str(el.label).lower()
                    or query in str(el.role).lower()
                )
            ]
            if matches:
                return json.dumps({
                    "found": True,
                    "count": len(matches),
                    "elements": [_element_to_dict(el) for el in matches[:20]],
                    "capabilities": cap.capabilities,
                })
            if action != "wait_for" or time.time() >= deadline:
                # The accessibility tree did not resolve it: try vision
                # grounding (OpenCUA/UI-TARS plugin) before giving up.
                point = None
                if query and _auto_grounding_enabled() and matches is not None:
                    point = _ground_point(backend, query)
                if point is not None:
                    return json.dumps({
                        "found": True, "count": 1, "source": "grounding",
                        "elements": [{
                            "role": "grounded point", "label": point.get("label") or query,
                            "bounds": [point["x"], point["y"], 1, 1],
                            "point": point,
                        }],
                        "capabilities": cap.capabilities,
                    })
                if action == "assert_visible":
                    return json.dumps({
                        "found": False,
                        "error": f"no visible element matched query={query!r} role={role!r}",
                    })
                return json.dumps({
                    "found": False,
                    "count": 0,
                    "elements": [],
                    "capabilities": cap.capabilities,
                })
            time.sleep(0.4)

    if action == "scroll_into_view":
        app = args.get("app")
        cap = backend.capture(mode="ax", app=app)
        target = None
        if args.get("element") is not None:
            target = next(
                (el for el in cap.elements if el.index == args["element"]),
                None,
            )
        else:
            query = str(args.get("query") or "").strip().lower()
            role = str(args.get("role") or "").strip().lower()
            target = next(
                (
                    el for el in cap.elements
                    if (not role or role in str(el.role).lower())
                    and (not query or query in str(el.label).lower())
                ),
                None,
            )
        if target is None:
            return json.dumps({
                "error": "scroll_into_view could not find the target element",
                "found": False,
            })
        x, y, w, h = target.bounds
        view_w = cap.width or 0
        view_h = cap.height or 0
        in_view = (
            view_w <= 0 or view_h <= 0
            or (x + w > 0 and y + h > 0 and x < view_w and y < view_h)
        )
        if in_view:
            return json.dumps({
                "scrolled": False,
                "in_view": True,
                "element": _element_to_dict(target),
            })
        direction = "up" if y < 0 else "down"
        res = backend.scroll(
            direction=direction,
            amount=5,
            element=target.index,
        )
        return json.dumps({
            "scrolled": bool(getattr(res, "ok", False)),
            "in_view": False,
            "direction": direction,
            "element": _element_to_dict(target),
            "message": getattr(res, "message", ""),
        })

    if action == "wait":
        seconds = float(args.get("seconds", 1.0))
        res = backend.wait(seconds)
        return _text_response(res)

    if action == "wait_until_stable":
        seconds = min(max(float(args.get("timeout", 3.0)), 0.1), 15.0)
        started = time.time()
        frames = 0
        last = None
        while time.time() - started < seconds:
            cap = _capture_frame(backend)
            if cap is None or not cap.png_b64:
                time.sleep(0.15)
                continue
            frames += 1
            fp = _frame_fingerprint(cap.png_b64)
            if fp == last:
                return json.dumps({
                    "stable": True, "frames": frames,
                    "waited_ms": int((time.time() - started) * 1000),
                    "capabilities": cap.capabilities,
                })
            last = fp
            time.sleep(0.15)
        return json.dumps({
            "stable": False, "frames": frames,
            "waited_ms": int((time.time() - started) * 1000),
            "error": "screen did not settle before timeout",
        })

    if action == "launch_app":
        name = str(args.get("app") or args.get("name") or "").strip()
        if not name:
            return json.dumps({"error": "launch_app requires `app`"})
        ok, detail = _launch_app(name)
        if not ok:
            return json.dumps({"error": detail, "app": name})
        # Wait for a window to appear (best-effort, bounded).
        deadline = time.time() + min(max(float(args.get("timeout", 8.0)), 0.5), 30.0)
        found = False
        while time.time() < deadline:
            try:
                apps = backend.list_apps()
            except Exception:
                apps = []
            needle = name.lower()
            if any(
                needle in str(a.get("name") or "").lower()
                or needle in str(a.get("bundle_id") or "").lower()
                for a in apps
            ):
                found = True
                break
            time.sleep(0.25)
        res = ActionResult(
            ok=found, action="launch_app",
            message=f"launched {name}: {detail}" + ("" if found else " (window not confirmed)"),
            meta={"app": name, "window_found": found},
        )
        return _maybe_follow_capture(backend, res, capture_after, action=action)

    if action == "list_apps":
        apps = backend.list_apps()
        return json.dumps({"apps": apps, "count": len(apps)})

    if action == "focus_app":
        app = args.get("app")
        if not app:
            return json.dumps({"error": "focus_app requires `app`"})
        res = backend.focus_app(app, raise_window=bool(args.get("raise_window")))
        return _maybe_follow_capture(backend, res, capture_after, action=action)

    if action in {"click", "double_click", "right_click", "middle_click"}:
        button = args.get("button")
        click_count = 1
        if action == "double_click":
            click_count = 2
        elif action == "right_click":
            button = "right"
        elif action == "middle_click":
            button = "middle"
        else:
            button = button or "left"
        element = args.get("element")
        coord = args.get("coordinate") or (None, None)
        x, y = (coord[0], coord[1]) if coord and coord[0] is not None else (None, None)
        if x is None and y is None:
            target_text = str(args.get("target") or "").strip()
            if target_text and _auto_grounding_enabled():
                point = _ground_point(backend, target_text)
                if point is not None:
                    x, y = point["x"], point["y"]
                    logger.info("grounded click %r -> (%s,%s)", target_text, x, y)
        res = backend.click(
            element=element if element is not None else None,
            x=x, y=y, button=button or "left", click_count=click_count,
            modifiers=args.get("modifiers"),
        )
        return _maybe_follow_capture(backend, res, capture_after, action=action)

    if action == "drag":
        has_elements = args.get("from_element") is not None and args.get("to_element") is not None
        has_coords = args.get("from_coordinate") and args.get("to_coordinate")
        if not has_elements and not has_coords:
            return json.dumps({
                "error": "drag requires from_coordinate/to_coordinate or from_element/to_element",
            })
        res = backend.drag(
            from_element=args.get("from_element"),
            to_element=args.get("to_element"),
            from_xy=tuple(args["from_coordinate"]) if args.get("from_coordinate") else None,
            to_xy=tuple(args["to_coordinate"]) if args.get("to_coordinate") else None,
            button=args.get("button", "left"),
            modifiers=args.get("modifiers"),
        )
        return _maybe_follow_capture(backend, res, capture_after, action=action)

    if action == "scroll":
        coord = args.get("coordinate") or (None, None)
        res = backend.scroll(
            direction=args.get("direction", "down"),
            amount=int(args.get("amount", 3)),
            element=args.get("element"),
            x=coord[0] if coord and coord[0] is not None else None,
            y=coord[1] if coord and coord[1] is not None else None,
            modifiers=args.get("modifiers"),
        )
        return _maybe_follow_capture(backend, res, capture_after, action=action)

    if action == "type":
        res = backend.type_text(
            args.get("text", ""),
            element=args.get("element"),
        )
        return _maybe_follow_capture(backend, res, capture_after, action=action)

    if action == "key":
        res = backend.key(args.get("keys", ""))
        return _maybe_follow_capture(backend, res, capture_after, action=action)

    if action == "set_value":
        value = args.get("value")
        if value is None:
            return json.dumps({"error": "set_value requires `value`"})
        res = backend.set_value(value=str(value), element=args.get("element"))
        return _maybe_follow_capture(backend, res, capture_after, action=action)

    if action == "ground":
        target = str(args.get("target") or args.get("query") or "").strip()
        if not target:
            return json.dumps({"error": "ground requires `target`"})
        frame = _capture_frame(backend)
        if frame is None or not frame.png_b64:
            return json.dumps({"error": "ground requires a screenshot (capture first)"})
        from tools.computer_use.grounding import available, ground

        if not available():
            return json.dumps({
                "error": "no grounding model configured",
                "hint": "set computer_use.grounding.model and base_url in config.yaml",
            })
        point = ground(
            target, frame.png_b64, width=frame.width or 1920, height=frame.height or 1080
        )
        if point is None:
            return json.dumps({"error": "grounding model returned no coordinates"})
        if bool(args.get("click")):
            res = backend.click(x=point["x"], y=point["y"])
            return _maybe_follow_capture(backend, res, capture_after, action="click")
        return json.dumps({"found": True, "point": point})

    if action == "list_windows":
        return json.dumps({"windows": backend.list_windows()})

    if action == "wait_for_window":
        needle = str(args.get("app") or args.get("query") or "").strip().lower()
        if not needle:
            return json.dumps({"error": "wait_for_window requires `app`"})
        deadline = time.time() + min(max(float(args.get("timeout", 8.0)), 0.1), 30.0)
        while time.time() < deadline:
            windows = backend.list_windows()
            hit = next(
                (w for w in windows
                 if needle in str(w.get("class") or "").lower()
                 or needle in str(w.get("title") or "").lower()),
                None,
            )
            if hit:
                return json.dumps({"found": True, "window": hit})
            time.sleep(0.2)
        return json.dumps({"found": False, "error": f"no window matching {needle!r}"})

    if action in {"close_window", "move_window", "resize_window"}:
        window = str(args.get("window") or "")
        if not window:
            return json.dumps({"error": f"{action} requires `window` address"})
        try:
            if action == "close_window":
                res = backend.close_window(window)
            elif action == "move_window":
                res = backend.move_window(
                    window, int(args.get("x") or 0), int(args.get("y") or 0)
                )
            else:
                res = backend.resize_window(
                    window, int(args.get("width") or 0), int(args.get("height") or 0)
                )
        except AttributeError as exc:
            return json.dumps({"error": f"{action} not supported by backend: {exc}"})
        return _maybe_follow_capture(backend, res, capture_after, action=action)

    return json.dumps({"error": f"unknown action {action!r}"})


# ---------------------------------------------------------------------------
# Response shaping
# ---------------------------------------------------------------------------

def _text_response(res: ActionResult) -> str:
    payload: Dict[str, Any] = {"ok": res.ok, "action": res.action}
    if res.message:
        payload["message"] = res.message
    if res.meta:
        payload["meta"] = res.meta
    return json.dumps(payload)


# Default cap for the AX `elements` array returned by capture. Dense UIs
# (Electron apps, Obsidian, JetBrains IDEs) can publish 500+ AX nodes, which
# can exhaust session context after a single capture. The model-facing
# `max_elements` argument lets callers raise this when they need the full tree.
_DEFAULT_MAX_ELEMENTS = 100
# Hard upper bound on caller-supplied `max_elements`. Without this, a tool
# call passing a very large integer would silently disable the safeguard and
# reintroduce the original unbounded behavior.
_MAX_ALLOWED_MAX_ELEMENTS = 1000
_MIN_PROVIDER_IMAGE_DIMENSION = 8


def _image_dimensions_from_b64(image_b64: str) -> Optional[Tuple[int, int]]:
    """Return (width, height) for common inline screenshot formats.

    Some providers reject images below 8x8 before the model sees the tool
    result. Inspecting the encoded bytes here lets computer_use fall back to
    its AX/SOM text payload instead of sending an unusable placeholder.
    """
    if not image_b64:
        return None
    try:
        raw = base64.b64decode(image_b64, validate=False)
    except Exception:
        return None

    # PNG: signature + IHDR width/height.
    if raw.startswith(b"\x89PNG\r\n\x1a\n") and len(raw) >= 24:
        try:
            width, height = struct.unpack(">II", raw[16:24])
            return int(width), int(height)
        except Exception:
            return None

    # JPEG: scan for SOF markers that carry dimensions.
    if raw.startswith(b"\xff\xd8") and len(raw) > 4:
        i = 2
        while i + 9 < len(raw):
            if raw[i] != 0xFF:
                i += 1
                continue
            marker = raw[i + 1]
            i += 2
            while marker == 0xFF and i < len(raw):
                marker = raw[i]
                i += 1
            if marker in {0xD8, 0xD9}:
                continue
            if marker == 0xDA:
                break
            if i + 2 > len(raw):
                break
            segment_len = int.from_bytes(raw[i:i + 2], "big")
            if segment_len < 2 or i + segment_len > len(raw):
                break
            if marker in {
                0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7,
                0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF,
            } and segment_len >= 7:
                height = int.from_bytes(raw[i + 3:i + 5], "big")
                width = int.from_bytes(raw[i + 5:i + 7], "big")
                return int(width), int(height)
            i += segment_len
    return None


def _coerce_max_elements(value: Any) -> int:
    """Validate the caller-supplied ``max_elements``.

    Falls back to :data:`_DEFAULT_MAX_ELEMENTS` for missing / non-integer /
    sub-1 inputs so the cap can never be silently disabled by a malformed
    tool-call argument. Clamps oversized values to
    :data:`_MAX_ALLOWED_MAX_ELEMENTS` so a caller cannot bypass the
    safeguard by passing a very large integer.
    """
    if value is None:
        return _DEFAULT_MAX_ELEMENTS
    try:
        n = int(value)
    except (TypeError, ValueError):
        return _DEFAULT_MAX_ELEMENTS
    if n < 1:
        return _DEFAULT_MAX_ELEMENTS
    if n > _MAX_ALLOWED_MAX_ELEMENTS:
        return _MAX_ALLOWED_MAX_ELEMENTS
    return n


def _capture_response(cap: CaptureResult, max_elements: int = _DEFAULT_MAX_ELEMENTS) -> Any:
    total_elements = len(cap.elements)
    visible_elements = cap.elements[:max_elements]
    truncated_elements = max(0, total_elements - len(visible_elements))
    image_dimensions = _image_dimensions_from_b64(cap.png_b64 or "") if cap.png_b64 else None
    response_width = image_dimensions[0] if image_dimensions else cap.width
    response_height = image_dimensions[1] if image_dimensions else cap.height
    image_too_small = bool(
        image_dimensions
        and (
            image_dimensions[0] < _MIN_PROVIDER_IMAGE_DIMENSION
            or image_dimensions[1] < _MIN_PROVIDER_IMAGE_DIMENSION
        )
    )

    # Index only what's actually surfaced in the response — otherwise the
    # human-readable summary references element indices the model cannot
    # find in the JSON `elements` array (e.g. max_elements=10 vs the default
    # 40-line index window).
    element_index = _format_elements(visible_elements)
    summary_lines = [
        f"capture mode={cap.mode} {response_width}x{response_height}"
        + (f" app={cap.app}" if cap.app else "")
        + (f" window={cap.window_title!r}" if cap.window_title else ""),
        f"{total_elements} interactable element(s):",
    ]
    if element_index:
        summary_lines.extend(element_index)
    # Multimodal and AX paths both reference `summary`; build it once up-front
    # so the aux-vision routing branch (which fires before either path is
    # selected) has a valid value to hand to _route_capture_through_aux_vision.
    # The AX path appends the "truncated to N of M" note to summary_lines
    # below and rebuilds; the multimodal path keeps this version untouched.
    if image_too_small:
        summary_lines.append(
            f"  (screenshot omitted: {image_dimensions[0]}x{image_dimensions[1]} "
            f"is below the {_MIN_PROVIDER_IMAGE_DIMENSION}x{_MIN_PROVIDER_IMAGE_DIMENSION} "
            "provider minimum)"
        )
    summary = "\n".join(summary_lines)

    if cap.png_b64 and cap.mode != "ax" and not image_too_small:
        # Decide whether to hand the screenshot to the auxiliary.vision
        # pipeline (text-only result) or keep the multimodal envelope (main
        # model handles vision natively). Issue #24015: previously the
        # multimodal envelope was returned unconditionally, so non-vision
        # main models tripped HTTP 404 / 400 at the provider boundary even
        # when auxiliary.vision was explicitly configured to handle this.
        if _should_route_through_aux_vision():
            routed = _route_capture_through_aux_vision(cap, summary)
            if routed is not None:
                return routed
            # Aux routing was requested but failed (vision node down, aux call
            # raised, empty analysis, etc.). Routing being requested means the
            # main model may not be able to consume images; falling through to
            # the multimodal envelope can break the capture with a provider
            # error. Degrade to the AX/SOM text payload instead so element
            # indices remain usable while vision is unavailable.
            summary_lines.append(
                "  (vision unavailable: the auxiliary vision model could not "
                "be reached; screenshot omitted. Element-index actions still "
                "work — drive via the element list above.)"
            )
            if truncated_elements:
                summary_lines.append(
                    f"  (response truncated to {len(visible_elements)} of "
                    f"{total_elements} elements; raise max_elements or pass "
                    "app= to narrow)"
                )
            payload = {
                "mode": cap.mode,
                "width": response_width,
                "height": response_height,
                "app": cap.app,
                "window_title": cap.window_title,
                "elements": [_element_to_dict(e) for e in visible_elements],
                "total_elements": total_elements,
                "summary": "\n".join(summary_lines),
                "vision_unavailable": True,
                "capabilities": cap.capabilities,
            }
            if truncated_elements:
                payload["truncated_elements"] = truncated_elements
            return json.dumps(payload)

        # Prefer the explicit MIME type cua-driver attaches to its image
        # parts (Surface 7 of arquant-admin/NewAlice#47072 — trycua/cua#1961
        # made `mimeType` part of every MCP image-part response). Fall back
        # to base64-prefix sniffing for older cua-driver builds that didn't
        # carry the field. JPEG base64 starts with /9j/; PNG with iVBOR.
        _mime = cap.image_mime_type
        if not _mime:
            _b64_prefix = cap.png_b64[:8]
            _mime = "image/jpeg" if _b64_prefix.startswith("/9j/") else "image/png"
        # The multimodal response carries the screenshot, not the AX
        # elements array, so a "response truncated to N of M elements"
        # note would be inaccurate — skip it on this branch.
        return {
            "_multimodal": True,
            "content": [
                {"type": "text", "text": summary},
                {"type": "image_url",
                 "image_url": {"url": f"data:{_mime};base64,{cap.png_b64}"}},
            ],
            "text_summary": summary,
            "meta": {"mode": cap.mode, "width": response_width, "height": response_height,
                     "elements": total_elements, "png_bytes": cap.png_bytes_len,
                     "capabilities": cap.capabilities},
        }
    # AX-only (or image-missing fallback): text path actually carries the
    # `elements` array, so the truncation note applies here.
    if truncated_elements:
        summary_lines.append(
            f"  (response truncated to {len(visible_elements)} of {total_elements} elements; "
            f"raise max_elements or pass app= to narrow)"
        )
    summary = "\n".join(summary_lines)
    payload: Dict[str, Any] = {
        "mode": cap.mode,
        "width": response_width,
        "height": response_height,
        "app": cap.app,
        "window_title": cap.window_title,
        "elements": [_element_to_dict(e) for e in visible_elements],
        "total_elements": total_elements,
        "summary": summary,
        "capabilities": cap.capabilities,
    }
    if truncated_elements:
        payload["truncated_elements"] = truncated_elements
    return json.dumps(payload)


# ---------------------------------------------------------------------------
# auxiliary.vision routing for captured screenshots (#24015)
# ---------------------------------------------------------------------------

# Longest image side handed to the aux vision model. Full-resolution desktop
# captures tokenize heavily and can overflow small local-model context windows;
# ~1456px keeps SOM badges legible while cutting per-capture vision latency.
_MAX_VISION_DIM = 1456


def _shrink_capture_for_vision(raw: bytes, ext: str,
                               max_dim: int = _MAX_VISION_DIM) -> bytes:
    """Downscale encoded image bytes so the longest side is <= max_dim.

    Returns the original bytes unchanged when the image already fits or when
    Pillow is unavailable/fails — no worse than the pre-shrink behavior.
    """
    try:
        from io import BytesIO
        from PIL import Image
        img = Image.open(BytesIO(raw))
        if max(img.size) <= max_dim:
            return raw
        img.thumbnail((max_dim, max_dim))
        out = BytesIO()
        img.save(out, format="JPEG" if ext == ".jpg" else "PNG")
        return out.getvalue()
    except Exception as exc:
        logger.debug("computer_use: vision downscale skipped: %s", exc)
        return raw

def _should_route_through_aux_vision() -> bool:
    """Return True when ``_capture_response`` should hand the PNG to aux vision.

    Reads the active main provider/model and the loaded config and asks the
    routing helper. Any failure (config import, runtime override missing,
    etc.) returns False so the existing multimodal envelope continues to be
    returned — fail open on the routing decision so a broken config can
    never silently drop the screenshot for vision-capable main models.
    """
    try:
        from agent.auxiliary_client import _read_main_model, _read_main_provider
        from alice_cli.config import load_config
        from tools.computer_use.vision_routing import (
            should_route_capture_to_aux_vision,
        )
    except Exception as exc:  # pragma: no cover - defensive
        logger.debug("computer_use: aux-vision routing import failed: %s", exc)
        return False
    try:
        provider = _read_main_provider()
        model = _read_main_model()
        cfg = load_config()
    except Exception as exc:  # pragma: no cover - defensive
        logger.debug("computer_use: aux-vision routing config read failed: %s", exc)
        return False
    try:
        return bool(should_route_capture_to_aux_vision(provider, model, cfg))
    except Exception as exc:  # pragma: no cover - defensive
        logger.debug("computer_use: aux-vision routing decision failed: %s", exc)
        return False


def _route_capture_through_aux_vision(
    cap: CaptureResult,
    summary: str,
) -> Optional[str]:
    """Pre-analyse the captured PNG via ``vision_analyze`` and return a text result.

    The captured base64 PNG is materialised to ``$ALICE_HOME/cache/vision/``
    and handed to ``vision_analyze_tool`` with a generic describe prompt.
    The resulting text description is merged into the existing AX/SOM
    summary so the main model receives a single text payload that mentions
    every interactable element AND a description of what the screenshot
    looked like.

    Returns:
      A JSON-encoded text response on success.
      ``None`` on failure (caller falls back to the multimodal envelope).
    """
    if not cap.png_b64:
        return None
    try:
        import base64 as _base64
        import os as _os
        import uuid as _uuid

        from alice_constants import get_alice_dir
        from model_tools import _run_async
        from tools.vision_tools import vision_analyze_tool
    except Exception as exc:  # pragma: no cover - defensive
        logger.debug("computer_use: aux-vision import failed: %s", exc)
        return None

    temp_image_path = None
    try:
        try:
            raw = _base64.b64decode(cap.png_b64, validate=False)
        except Exception as exc:
            logger.debug("computer_use: failed to decode capture base64: %s", exc)
            return None

        # Pick an extension that matches the on-disk bytes so vision_analyze's
        # MIME sniffing returns the right content-type.
        # Surface 7: prefer the explicit MIME type cua-driver supplied.
        _mime_for_ext = cap.image_mime_type or ""
        if _mime_for_ext == "image/jpeg" or (not _mime_for_ext and cap.png_b64[:8].startswith("/9j/")):
            ext = ".jpg"
        else:
            ext = ".png"
        cache_dir = get_alice_dir("cache/vision", "temp_vision_images")
        cache_dir.mkdir(parents=True, exist_ok=True)
        temp_image_path = cache_dir / f"computer_use_{_uuid.uuid4().hex}{ext}"
        raw = _shrink_capture_for_vision(raw, ext)
        temp_image_path.write_bytes(raw)

        prompt = (
            "Describe what is visible in this desktop application screenshot in "
            "concise but specific terms. Mention the app name and window "
            "title if visible, the overall layout, any labelled buttons, "
            "menus or text fields, and any prominent text content the user "
            "would need to know about. Do not invent details that are not "
            "actually visible.\n\n"
            f"AX/SOM index for cross-reference:\n{summary}"
        )

        result_json = _run_async(
            vision_analyze_tool(str(temp_image_path), prompt)
        )
    except Exception as exc:
        logger.warning(
            "computer_use: auxiliary.vision pre-analysis failed (%s); "
            "returning to caller without aux analysis",
            exc,
        )
        return None
    finally:
        if temp_image_path is not None:
            try:
                _os.unlink(str(temp_image_path))
            except Exception:
                pass

    analysis_text = ""
    if isinstance(result_json, str):
        try:
            parsed = json.loads(result_json)
            if isinstance(parsed, dict):
                analysis_text = str(parsed.get("analysis") or "").strip()
        except (TypeError, json.JSONDecodeError):
            analysis_text = result_json.strip()

    if not analysis_text:
        return None

    return json.dumps({
        "mode": cap.mode,
        "width": cap.width,
        "height": cap.height,
        "app": cap.app,
        "window_title": cap.window_title,
        "elements": [_element_to_dict(e) for e in cap.elements],
        "summary": summary,
        "vision_analysis": analysis_text,
        "vision_analysis_routed_via": "auxiliary.vision",
        "capabilities": cap.capabilities,
    })


# Actions whose on-screen effect is worth verifying.
_VERIFY_ACTIONS = frozenset({
    "click", "double_click", "right_click", "middle_click", "drag",
    "scroll", "type", "key", "set_value", "focus_app", "launch_app",
})


def _launch_app(name: str) -> Tuple[bool, str]:
    """Launch a desktop app by name/id on the current host."""
    import shutil
    import subprocess

    needle = name.strip().lower()
    try:
        if sys.platform == "darwin":
            proc = subprocess.run(["open", "-a", name], capture_output=True, text=True, timeout=10)
            return proc.returncode == 0, (proc.stderr or f"open -a {name}").strip()[:200]
        if sys.platform == "win32":
            proc = subprocess.run([name], shell=True, capture_output=True, text=True, timeout=10)
            return proc.returncode == 0, f"started {name}"
        # Linux: explicit binary, .desktop entry, then flatpak id.
        binary = shutil.which(name)
        if binary:
            # Electron/Chromium and Firefox disable their accessibility tree
            # until requested; without this, captures return zero elements.
            env = dict(os.environ)
            argv = [binary]
            lowered = name.lower()
            if any(k in lowered for k in ("code", "electron", "obsidian", "discord", "slack")):
                argv.append("--force-renderer-accessibility")
                env["ELECTRON_ENABLE_ACCESSIBILITY"] = "1"
            if any(k in lowered for k in ("firefox", "zen")):
                env["MOZ_A11Y"] = "1"
            subprocess.Popen(
                argv, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
            )
            return True, binary
        desktop_dirs = [
            Path.home() / ".local/share/applications",
            Path("/usr/share/applications"),
            Path("/var/lib/snapd/desktop/applications"),
        ]
        for directory in desktop_dirs:
            if not directory.is_dir():
                continue
            for entry in directory.glob("*.desktop"):
                text = entry.read_text(encoding="utf-8", errors="ignore")
                if needle in entry.stem.lower() or f"name={needle}" in text.lower():
                    subprocess.Popen(
                        ["gtk-launch", entry.stem],
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    )
                    return True, str(entry)
        proc = subprocess.run(
            ["flatpak", "list", "--app"], capture_output=True, text=True, timeout=10
        )
        for line in (proc.stdout or "").splitlines():
            if needle in line.lower():
                app_id = line.split("\t")[0].strip()
                subprocess.Popen(
                    ["flatpak", "run", app_id],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                )
                return True, f"flatpak run {app_id}"
    except Exception as exc:
        return False, f"{type(exc).__name__}: {exc}"
    return False, f"no launcher found for {name!r}"


def _ground_point(backend: ComputerUseBackend, target: str) -> Optional[Dict[str, Any]]:
    """Resolve a natural-language target with the configured grounding plugin."""
    from plugins.grounding import get_grounding_provider

    worker = None
    try:
        from alice_cli.config import load_config_readonly

        cu = (load_config_readonly() or {}).get("computer_use") or {}
        split = cu.get("planner_worker") or {}
        if split.get("enabled"):
            worker = get_grounding_provider(str(split.get("worker") or ""))
    except Exception:
        pass
    provider = worker or get_grounding_provider()
    if provider is None or not provider.is_available() or not target:
        return None
    cap = _capture_frame(backend, mode="vision")
    if cap is None or not cap.png_b64:
        return None
    point = provider.ground(
        target, cap.png_b64, width=cap.width or 1920, height=cap.height or 1080
    )
    if point is not None:
        point["worker"] = provider.name
    return point


def _auto_grounding_enabled() -> bool:
    try:
        from alice_cli.config import load_config_readonly

        cu = (load_config_readonly() or {}).get("computer_use") or {}
        return bool(cu.get("grounding", {}).get("auto", True))
    except Exception:
        return True


def _verify_enabled() -> bool:
    try:
        from alice_cli.config import load_config_readonly

        cu = (load_config_readonly() or {}).get("computer_use") or {}
        return bool(cu.get("verify_actions", True))
    except Exception:
        return True


def _frame_fingerprint(png_b64: Optional[str]) -> Optional[str]:
    if not png_b64:
        return None
    try:
        import hashlib

        return hashlib.sha1(base64.b64decode(png_b64)).hexdigest()
    except Exception:
        return None


def _image_changed_ratio(before_b64: Optional[str], after_b64: str) -> Optional[float]:
    """Fraction of (downscaled) pixels that changed between two PNGs."""
    if not before_b64:
        return None
    try:
        import io as _io

        from PIL import Image, ImageChops
    except Exception:
        return 0.0 if before_b64 == after_b64 else 1.0
    try:
        def _load(data: str):
            img = Image.open(_io.BytesIO(base64.b64decode(data))).convert("L")
            return img.resize((64, 64))

        diff = ImageChops.difference(_load(before_b64), _load(after_b64))
        values = list(diff.getdata())
        return sum(1 for px in values if px > 16) / len(values)
    except Exception:
        return 0.0 if before_b64 == after_b64 else 1.0


def _capture_frame(
    backend: ComputerUseBackend, *, mode: str = "vision", region=None
) -> Optional[CaptureResult]:
    args = getattr(backend, "_last_capture_args", None) or {}
    app = args.get("app")
    if app is None:
        app = getattr(backend, "_last_app", None)
    kwargs: Dict[str, Any] = {
        "mode": mode, "app": app, "monitor": args.get("monitor")
    }
    if region is not None:
        kwargs["region"] = region
    try:
        return backend.capture(**kwargs)
    except Exception as exc:
        logger.debug("verification capture failed: %s", exc)
        return None


def _verify_action(
    backend: ComputerUseBackend, res: ActionResult, *, mode: str = "vision"
) -> Optional[CaptureResult]:
    """Capture the post-action screen and report whether it changed.

    Verification is cheap (one screenshot + a 64x64 diff) and model-
    independent; it catches the most common CUA failure — an action that
    silently did nothing. The image itself is only returned when the caller
    asked for ``capture_after``.
    """
    if not res.ok or not _verify_enabled():
        return None
    before = getattr(backend, "_last_capture_png", None)
    started = time.time()
    after = _capture_frame(backend, mode=mode)
    if after is None:
        return None
    fp = _frame_fingerprint(after.png_b64)
    # Without a prior frame there is nothing to compare, and the stability
    # probe would just add screenshots/cost for no extra information.
    stable = True
    for _ in range(3) if before is not None else range(0):
        if time.time() - started > 1.2:
            break
        time.sleep(0.12)
        nxt = _capture_frame(backend, mode=mode)
        if nxt is None or not nxt.png_b64:
            break
        after = nxt
        nxt_fp = _frame_fingerprint(nxt.png_b64)
        if nxt_fp == fp:
            break
        stable = False
        fp = nxt_fp
    ratio = _image_changed_ratio(before, after.png_b64)
    verified = {
        "changed": (None if ratio is None else ratio > 0.002),
        "changed_ratio": (None if ratio is None else round(ratio, 4)),
        "stable": stable,
        "waited_ms": int((time.time() - started) * 1000),
    }
    if before is None:
        verified["note"] = "no prior capture; only the post-action frame is known"
    elif verified["changed"] is False:
        # Agent-S style reflection: do not let the model repeat the same
        # blind action. Give it a concrete alternative strategy.
        verified["reflection"] = (
            "The screen did not change. The target may be hidden, disabled, "
            "or the focus may be on another window. Re-capture with app=<name>, "
            "try find/wait_for by role or label, use action='ground' if a "
            "grounding model is configured, or pass explicit x/y. Do not "
            "retry the identical action."
        )
    backend._last_capture_png = after.png_b64
    backend._last_capture_fp = fp
    res.meta = {**(res.meta or {}), "verified": verified}
    return after


def _maybe_follow_capture(
    backend: ComputerUseBackend, res: ActionResult, do_capture: bool,
    action: str = "",
) -> Any:
    follow_mode = "ax" if _should_route_through_aux_vision() else "som"
    if action in _VERIFY_ACTIONS:
        # A state-changing action invalidates element indices; stale tokens
        # would let the next click hit a different widget.
        backend._last_elements = []
    # When the caller wants the follow-up image, take the verification frame
    # in that same mode and reuse it — no second screenshot.
    verify_mode = follow_mode if do_capture and res.ok else "vision"
    verified_cap = (
        _verify_action(backend, res, mode=verify_mode)
        if action in _VERIFY_ACTIONS else None
    )
    if (
        action in _VERIFY_ACTIONS
        and (res.meta or {}).get("verified", {}).get("changed") is False
    ):
        _record_no_change(action, getattr(backend, "_last_action_args", {}) or {})
    if not do_capture:
        return _text_response(res)
    # Skip the follow-up capture when the action itself failed: showing a
    # normal-looking screenshot after a failure misleads the model into thinking
    # the action succeeded. Return the error text instead.
    if not res.ok:
        return _text_response(res)
    cap = verified_cap
    if cap is None:
        try:
            # Preserve the app context established by the preceding capture so
            # the follow-up re-captures the same app after a focus shift.
            last_app = getattr(backend, "_last_app", None)
            cap = backend.capture(mode=follow_mode, app=last_app)
        except Exception as e:
            logger.warning("follow-up capture failed: %s", e)
            return _text_response(res)
    # Combine action summary with the capture.
    resp = _capture_response(cap)
    if isinstance(resp, dict) and resp.get("_multimodal"):
        prefix = f"[{res.action}] ok={res.ok}" + (f" — {res.message}" if res.message else "")
        resp["content"][0]["text"] = prefix + "\n\n" + resp["content"][0]["text"]
        resp["text_summary"] = prefix + "\n\n" + resp["text_summary"]
        return resp
    # Fallback: action + text capture merged.
    try:
        data = json.loads(resp)
    except (TypeError, json.JSONDecodeError):
        data = {"capture": resp}
    data["action"] = res.action
    data["ok"] = res.ok
    if res.message:
        data["message"] = res.message
    return json.dumps(data)


def _format_elements(elements: List[UIElement], max_lines: int = 40) -> List[str]:
    out: List[str] = []
    for e in elements[:max_lines]:
        label = e.label.replace("\n", " ")[:60]
        out.append(f"  #{e.index} {e.role} {label!r} @ {e.bounds}"
                   + (f" [{e.app}]" if e.app else ""))
    if len(elements) > max_lines:
        out.append(f"  ... +{len(elements) - max_lines} more (call capture with app= to narrow)")
    return out


def _element_to_dict(e: UIElement) -> Dict[str, Any]:
    return {
        "index": e.index,
        "role": e.role,
        "label": e.label,
        "bounds": list(e.bounds),
        "app": e.app,
    }


# ---------------------------------------------------------------------------
# Availability check (used by the tool registry check_fn)
# ---------------------------------------------------------------------------

def check_computer_use_requirements() -> bool:
    """Return True iff computer_use can run on this host.

    Conditions: macOS, Windows, or Linux + cua-driver binary installed (or
    override via env). cua-driver runs on all three; the Linux path is
    headed/X11 today (Wayland via XWayland), pure-Wayland progress tracked
    upstream. Linux users see specific blocked checks via
    `alice computer-use doctor` if their session is incomplete (e.g. no
    DISPLAY set).
    """
    if sys.platform not in ("darwin", "win32", "linux"):
        return False
    try:
        if sys.platform == "linux":
            from tools.computer_use.gnome_backend import gnome_available
            from tools.computer_use.kwin_backend import kwin_available
            from tools.computer_use.wayland_backend import wayland_backend_available
            from tools.computer_use.wlroots_backend import wlroots_available

            if (
                gnome_available()
                or kwin_available()
                or wlroots_available()
                or wayland_backend_available()
            ):
                return True
        if sys.platform == "win32":
            from tools.computer_use.windows_backend import windows_backend_available

            if windows_backend_available():
                return True
    except Exception:
        pass
    from tools.computer_use.cua_backend import cua_driver_binary_available
    return cua_driver_binary_available()


def get_computer_use_schema() -> Dict[str, Any]:
    from tools.computer_use.schema import COMPUTER_USE_SCHEMA
    return COMPUTER_USE_SCHEMA
