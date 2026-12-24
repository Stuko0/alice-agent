"""Extra browser tools: screenshot, network, tabs, generic actions, batch.

These wrap the commands ``agent-browser`` already ships but the tool layer did
not expose, closing the gap with a full browser harness:

  * ``browser_screenshot`` — capture the page without needing a vision backend.
  * ``browser_network``    — captured requests, HAR recording and routing.
  * ``browser_tabs``       — list/new/select/close browser tabs.
  * ``browser_act``        — one tool for hover/select/check/drag/wait/find/
                             upload/download/pdf/dblclick/focus.
  * ``browser_batch``      — N commands in one call (fewer round-trips).

Everything lives in the ``browser`` toolset, which is deferrable: the schemas
cost nothing on a session that never opens a browser.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)


def _check() -> bool:
    """Availability gate shared by every tool here (agent-browser installed)."""
    from tools.browser_tool import check_browser_requirements

    return check_browser_requirements()


def _deps():
    """Lazy import to avoid a cycle with browser_tool at module load."""
    from tools.browser_tool import _last_session_key, _run_browser_command

    return _last_session_key, _run_browser_command


def _json(payload: Any) -> str:
    return json.dumps(payload, ensure_ascii=False)


def _run(task_id: Optional[str], command: str, args: Optional[List[str]] = None, timeout: int = 60) -> Dict[str, Any]:
    last_key, run = _deps()
    return run(last_key(task_id), command, args or [], timeout=timeout)


def _fail(error: str) -> str:
    return _json({"success": False, "error": error})


# ── browser_screenshot ───────────────────────────────────────────────────


def browser_screenshot(
    path: Optional[str] = None,
    full_page: bool = False,
    annotate: bool = False,
    task_id: Optional[str] = None,
) -> str:
    """Capture the current page to a PNG and return its path.

    Deliberately independent of the vision stack: the file is always written,
    so the agent can attach it (MEDIA:<path>) or inspect it later even when no
    vision provider is configured. ``annotate`` overlays the @eN labels used by
    ``browser_click``, which makes it a useful debugging aid.
    """
    if path:
        target = str(Path(path).expanduser())
        Path(target).parent.mkdir(parents=True, exist_ok=True)
    else:
        target = ""

    args: List[str] = []
    if full_page:
        args.append("--full")
    if annotate:
        args.append("--annotate")
    if target:
        args.append(target)

    result = _run(task_id, "screenshot", args)
    data = result.get("data") if isinstance(result, dict) else None
    saved = ""
    if isinstance(data, dict):
        saved = str(data.get("path") or "")
    if not result.get("success"):
        return _fail(str(result.get("error") or "screenshot failed"))

    payload: Dict[str, Any] = {"success": True, "path": saved or target}
    try:
        if saved and Path(saved).exists():
            payload["bytes"] = Path(saved).stat().st_size
    except OSError:
        pass
    if isinstance(data, dict) and data.get("annotations"):
        payload["annotations"] = data["annotations"]
    return _json(payload)


# ── browser_network ──────────────────────────────────────────────────────

_NETWORK_ACTIONS = {"requests", "har_start", "har_stop", "route", "unroute"}


def browser_network(
    action: str = "requests",
    url: Optional[str] = None,
    path: Optional[str] = None,
    filter: Optional[str] = None,
    clear: bool = False,
    abort: bool = False,
    body: Optional[Any] = None,
    task_id: Optional[str] = None,
) -> str:
    """Inspect or steer the browser's network layer.

    ``requests`` returns the captured request log (method/url/status/type);
    ``har_start``/``har_stop`` record a HAR file; ``route``/``unroute``
    intercept a URL pattern (optionally aborting it or serving a canned body).
    """
    action = (action or "").strip().lower()
    if action not in _NETWORK_ACTIONS:
        return _fail(f"unknown network action: {action!r} (expected {sorted(_NETWORK_ACTIONS)})")

    if action == "requests":
        args: List[str] = []
        if clear:
            args.append("--clear")
        if filter:
            args += ["--filter", filter]
        result = _run(task_id, "network", ["requests", *args])
        if not result.get("success"):
            return _fail(str(result.get("error") or "network requests failed"))
        requests = ((result.get("data") or {}).get("requests")) or []
        trimmed = [
            {
                "url": r.get("url"),
                "method": r.get("method"),
                "status": r.get("status"),
                "type": r.get("resourceType"),
                "mime": r.get("mimeType"),
            }
            for r in requests
            if isinstance(r, dict)
        ]
        return _json({"success": True, "count": len(trimmed), "requests": trimmed})

    if action in {"har_start", "har_stop"}:
        if not path:
            return _fail("har_start/har_stop require 'path'")
        result = _run(task_id, "network", ["har", action.split("_")[1], str(path)])
        if not result.get("success"):
            return _fail(str(result.get("error") or f"{action} failed"))
        return _json({"success": True, "action": action, "data": result.get("data")})

    if action == "route":
        if not url:
            return _fail("route requires a URL pattern")
        args = ["route", url]
        if abort:
            args.append("--abort")
        elif body is not None:
            args += ["--body", body if isinstance(body, str) else _json(body)]
        result = _run(task_id, "network", args)
        if not result.get("success"):
            return _fail(str(result.get("error") or "route failed"))
        return _json({"success": True, "routed": url})

    # unroute
    result = _run(task_id, "network", ["unroute"] + ([url] if url else []))
    if not result.get("success"):
        return _fail(str(result.get("error") or "unroute failed"))
    return _json({"success": True, "unrouted": url or "all"})


# ── browser_tabs ─────────────────────────────────────────────────────────

_TAB_ACTIONS = {"list", "new", "select", "close"}


def browser_tabs(
    action: str = "list",
    url: Optional[str] = None,
    target: Optional[str] = None,
    task_id: Optional[str] = None,
) -> str:
    """Manage browser tabs: ``list``, ``new [url]``, ``select <n|id>``, ``close [n|id]``."""
    action = (action or "").strip().lower()
    if action not in _TAB_ACTIONS:
        return _fail(f"unknown tabs action: {action!r} (expected {sorted(_TAB_ACTIONS)})")

    if action == "list":
        result = _run(task_id, "tab", ["list"])
    elif action == "new":
        result = _run(task_id, "tab", ["new", url] if url else ["new"])
    elif action == "select":
        if not target:
            return _fail("select requires 'target' (tab id or index)")
        result = _run(task_id, "tab", [str(target)])
    else:  # close
        result = _run(task_id, "tab", ["close", str(target)] if target else ["close"])

    if not result.get("success"):
        return _fail(str(result.get("error") or f"tab {action} failed"))
    data = result.get("data")
    payload: Dict[str, Any] = {"success": True, "action": action}
    if isinstance(data, dict) and data.get("tabs") is not None:
        payload["tabs"] = data["tabs"]
    return _json(payload)


# ── browser_act ──────────────────────────────────────────────────────────

_SELECTOR_ACTIONS = {"hover", "check", "uncheck", "dblclick", "focus", "scrollintoview", "highlight"}
_SIMPLE_ACTIONS = {"check", "uncheck", "dblclick", "focus"}


def browser_act(
    action: str,
    selector: Optional[str] = None,
    value: Optional[str] = None,
    key: Optional[str] = None,
    path: Optional[str] = None,
    files: Optional[List[str]] = None,
    locator: Optional[str] = None,
    text: Optional[str] = None,
    timeout_ms: Optional[int] = None,
    source: Optional[str] = None,
    destination: Optional[str] = None,
    task_id: Optional[str] = None,
) -> str:
    """One generic interaction tool for the browser actions without a dedicated tool.

    Supported ``action`` values and their required fields:

    ==============  ==========================================
    hover           selector
    check/uncheck   selector
    dblclick        selector
    focus           selector
    scrollintoview  selector
    highlight       selector
    select          selector, value
    drag            source, destination
    wait            selector | timeout_ms | value (url pattern)
    find            locator, value, [text]  (text = action e.g. click)
    upload          selector, files
    download        selector, path
    pdf             path
    ==============  ==========================================
    """
    action = (action or "").strip().lower()

    if action in _SELECTOR_ACTIONS:
        if not selector:
            return _fail(f"{action} requires 'selector'")
        result = _run(task_id, action, [selector])
        return _ok_or_fail(result, action, task_id)

    if action == "select":
        if not selector or value is None:
            return _fail("select requires 'selector' and 'value'")
        return _ok_or_fail(_run(task_id, "select", [selector, str(value)]), action, task_id)

    if action == "drag":
        if not source or not destination:
            return _fail("drag requires 'source' and 'destination'")
        return _ok_or_fail(_run(task_id, "drag", [source, destination]), action, task_id)

    if action == "wait":
        if timeout_ms is not None:
            return _ok_or_fail(_run(task_id, "wait", [str(int(timeout_ms))]), action, task_id)
        if selector:
            return _ok_or_fail(_run(task_id, "wait", [selector]), action, task_id)
        if value:
            return _ok_or_fail(_run(task_id, "wait", ["--url", value]), action, task_id)
        return _fail("wait requires 'selector', 'timeout_ms' or 'value' (url pattern)")

    if action == "find":
        if not locator or value is None:
            return _fail("find requires 'locator' and 'value'")
        # `_run` already supplies the command name; including it again made the
        # CLI read "find" as the locator.
        args = [str(locator), str(value)]
        if text:
            args.append(str(text))
        return _ok_or_fail(_run(task_id, "find", args), action, task_id)

    if action == "upload":
        if not selector or not files:
            return _fail("upload requires 'selector' and 'files'")
        return _ok_or_fail(_run(task_id, "upload", [selector, *map(str, files)]), action, task_id)

    if action == "download":
        if not selector or not path:
            return _fail("download requires 'selector' and 'path'")
        return _ok_or_fail(_run(task_id, "download", [selector, path], timeout=120), action, task_id)

    if action == "pdf":
        if not path:
            return _fail("pdf requires 'path'")
        result = _run(task_id, "pdf", [path])
        if not result.get("success"):
            return _fail(str(result.get("error") or "pdf failed"))
        return _json({"success": True, "action": action, "path": path})

    return _fail(f"unknown action: {action!r}")


def _ok_or_fail(
    result: Dict[str, Any], action: str, task_id: Optional[str] = None
) -> str:
    if not result.get("success"):
        return _fail(str(result.get("error") or f"{action} failed"))
    data = result.get("data")
    payload: Dict[str, Any] = {"success": True, "action": action}
    if isinstance(data, dict):
        # Keep snapshots/refs when the CLI returns them; they are what the model
        # needs after a click that navigated.
        for key in ("url", "title", "snapshot", "refs", "element", "matches"):
            if data.get(key) is not None:
                payload[key] = data[key]
        from tools.browser_perception import (
            get_page_state,
            remember_page_state,
            verification_result,
        )

        before = get_page_state(task_id)
        if before is not None:
            after = remember_page_state(task_id, data)
            payload["verified"] = verification_result(
                before.get("snapshot", ""), after.get("snapshot", ""),
                before_url=before.get("url", ""), after_url=after.get("url", ""),
                before_title=before.get("title", ""), after_title=after.get("title", ""),
            )
            if payload["verified"]["changed"] is False:
                payload["reflection"] = (
                    "The observed page state did not change. Re-snapshot, check "
                    "for a dialog/login wall, and try a different element or "
                    "strategy instead of repeating the same action."
                )
        elif isinstance(data, dict) and any(
            data.get(key) is not None for key in ("url", "title", "snapshot")
        ):
            remember_page_state(task_id, data)
    return _json(payload)


# ── browser_batch ────────────────────────────────────────────────────────


def browser_batch(commands: List[str], bail: bool = True, task_id: Optional[str] = None) -> str:
    """Run several agent-browser commands in one process.

    Each entry is a shell-like command string without the binary name, e.g.
    ``"click @e3"`` or ``"type @e2 hello"``. Returns one result per command.
    Use it for multi-step flows (fill a form, then snapshot) to save round-trips.
    """
    if not commands or not isinstance(commands, list):
        return _fail("batch requires a non-empty 'commands' list")
    normalized = [str(c).strip() for c in commands if str(c).strip()]
    if not normalized:
        return _fail("batch requires at least one command")

    args = ["--bail"] if bail else []
    args += normalized
    result = _run(task_id, "batch", args, timeout=180)

    # `agent-browser batch --json` prints a bare array of per-command results,
    # while every other command returns {success, data, error}. Accept both.
    if isinstance(result, list):
        results = result
        failed = [
            r for r in results if isinstance(r, dict) and r.get("success") is False
        ]
        if failed:
            return _json(
                {
                    "success": False,
                    "error": str(failed[0].get("error") or "a batch command failed"),
                    "count": len(normalized),
                    "results": results,
                }
            )
        return _json({"success": True, "count": len(normalized), "results": results})

    if not result.get("success"):
        return _fail(str(result.get("error") or "batch failed"))

    data = result.get("data")
    results = data.get("results") if isinstance(data, dict) else data
    if results is None:
        results = data
    return _json({"success": True, "count": len(normalized), "results": results})


# ── registry ─────────────────────────────────────────────────────────────

from tools.registry import registry  # noqa: E402

_SCREENSHOT_SCHEMA = {
    "name": "browser_screenshot",
    "description": (
        "Take a screenshot of the current page. Saves a PNG and returns its path "
        "(share it with the user as MEDIA:<path>). Works without a vision "
        "provider — unlike browser_vision, which also analyzes the image. "
        "Requires browser_navigate first. Use annotate=true to overlay the @eN "
        "labels so you can see which ref belongs to which element."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "Destination PNG path. Omit for a temp file."},
            "full_page": {"type": "boolean", "default": False, "description": "Capture the full scrollable page."},
            "annotate": {
                "type": "boolean",
                "default": False,
                "description": "Overlay numbered [N] labels matching the snapshot's @eN refs.",
            },
        },
        "required": [],
    },
}

_NETWORK_SCHEMA = {
    "name": "browser_network",
    "description": (
        "Inspect or steer the page's network traffic. action='requests' returns "
        "the captured requests (method, url, status, type). action='har_start'/"
        "'har_stop' record a HAR file at 'path'. action='route' intercepts a URL "
        "pattern (abort=true blocks it, body serves a canned response); "
        "action='unroute' clears it. Requires browser_navigate first."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "action": {
                "type": "string",
                "enum": ["requests", "har_start", "har_stop", "route", "unroute"],
                "default": "requests",
            },
            "url": {"type": "string", "description": "URL pattern for route/unroute."},
            "path": {"type": "string", "description": "HAR file path for har_start/har_stop."},
            "filter": {"type": "string", "description": "Only return requests whose URL matches this substring."},
            "clear": {"type": "boolean", "default": False, "description": "Clear the captured log after reading."},
            "abort": {"type": "boolean", "default": False, "description": "Abort matching requests (route)."},
            "body": {"description": "Response body to serve for routed requests (string or JSON)."},
        },
        "required": [],
    },
}

_TABS_SCHEMA = {
    "name": "browser_tabs",
    "description": (
        "List and manage browser tabs in the current session: action='list', "
        "'new' (optional url), 'select' (target = tab id or index) or 'close' "
        "(optional target; omit to close the active tab)."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": ["list", "new", "select", "close"], "default": "list"},
            "url": {"type": "string", "description": "URL for action='new'."},
            "target": {"type": "string", "description": "Tab id (e.g. 't1') or index for select/close."},
        },
        "required": [],
    },
}

_ACT_SCHEMA = {
    "name": "browser_act",
    "description": (
        "Generic browser interaction for actions without a dedicated tool: "
        "hover, check, uncheck, dblclick, focus, scrollintoview, highlight "
        "(selector); select (selector+value); drag (source+destination); wait "
        "(selector, timeout_ms, or value=url pattern); find (locator+value, "
        "optional text as the action, e.g. 'click'); upload (selector+files); "
        "download (selector+path); pdf (path)."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "action": {"type": "string", "description": "The interaction to perform."},
            "selector": {"type": "string", "description": "Element ref (@eN) or CSS selector."},
            "value": {"type": "string", "description": "Option value (select) or URL pattern (wait)."},
            "source": {"type": "string", "description": "Drag source ref/selector."},
            "destination": {"type": "string", "description": "Drag destination ref/selector."},
            "files": {"type": "array", "items": {"type": "string"}, "description": "Absolute paths for upload."},
            "path": {"type": "string", "description": "Destination for download/pdf."},
            "locator": {
                "type": "string",
                "enum": ["role", "text", "label", "placeholder", "alt", "title", "testid", "first", "last", "nth"],
                "description": "Find locator kind.",
            },
            "text": {"type": "string", "description": "For find: optional action ('click', 'fill', …)."},
            "timeout_ms": {"type": "integer", "description": "For wait: milliseconds."},
            "key": {"type": "string", "description": "Reserved; use browser_press for keys."},
        },
        "required": ["action"],
    },
}

_BATCH_SCHEMA = {
    "name": "browser_batch",
    "description": (
        "Run several browser commands in ONE call, in order. Each entry is a "
        "command string without the binary name, e.g. [\"type @e2 alice@example.com\", "
        "\"click @e3\", \"snapshot\"]. bail=true stops at the first failure. Use "
        "this instead of 3+ separate browser calls; the result carries each "
        "command's output."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "commands": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Command strings, e.g. 'click @e3'.",
            },
            "bail": {"type": "boolean", "default": True, "description": "Stop at the first failing command."},
        },
        "required": ["commands"],
    },
}

registry.register(
    name="browser_screenshot",
    toolset="browser",
    schema=_SCREENSHOT_SCHEMA,
    handler=lambda args, **kw: browser_screenshot(
        path=args.get("path"),
        full_page=args.get("full_page", False),
        annotate=args.get("annotate", False),
        task_id=kw.get("task_id"),
    ),
    check_fn=_check,
    emoji="📸",
)

registry.register(
    name="browser_network",
    toolset="browser",
    schema=_NETWORK_SCHEMA,
    handler=lambda args, **kw: browser_network(
        action=args.get("action", "requests"),
        url=args.get("url"),
        path=args.get("path"),
        filter=args.get("filter"),
        clear=args.get("clear", False),
        abort=args.get("abort", False),
        body=args.get("body"),
        task_id=kw.get("task_id"),
    ),
    check_fn=_check,
    emoji="🌐",
)

registry.register(
    name="browser_tabs",
    toolset="browser",
    schema=_TABS_SCHEMA,
    handler=lambda args, **kw: browser_tabs(
        action=args.get("action", "list"),
        url=args.get("url"),
        target=args.get("target"),
        task_id=kw.get("task_id"),
    ),
    check_fn=_check,
    emoji="🗂️",
)

registry.register(
    name="browser_act",
    toolset="browser",
    schema=_ACT_SCHEMA,
    handler=lambda args, **kw: browser_act(
        action=args.get("action", ""),
        selector=args.get("selector"),
        value=args.get("value"),
        key=args.get("key"),
        path=args.get("path"),
        files=args.get("files"),
        locator=args.get("locator"),
        text=args.get("text"),
        timeout_ms=args.get("timeout_ms"),
        source=args.get("source"),
        destination=args.get("destination"),
        task_id=kw.get("task_id"),
    ),
    check_fn=_check,
    emoji="🖱️",
)

registry.register(
    name="browser_batch",
    toolset="browser",
    schema=_BATCH_SCHEMA,
    handler=lambda args, **kw: browser_batch(
        commands=args.get("commands"),
        bail=args.get("bail", True),
        task_id=kw.get("task_id"),
    ),
    check_fn=_check,
    emoji="⚡",
)

__all__ = [
    "browser_act",
    "browser_batch",
    "browser_network",
    "browser_screenshot",
    "browser_tabs",
]
