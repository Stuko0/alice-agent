#!/usr/bin/env python3
"""Present artifacts in the Alice desktop Workbench.

The Workbench (Review / Files / Terminal / Browser tabs, preview rail) lives in
the desktop renderer, so this tool is a thin dispatcher over a platform-injected
callback: tui_gateway emits ``workbench.show`` / ``workbench.close`` events and,
for ``list``, a ``workbench.state.request`` the renderer answers with
``workbench.state.respond`` (same blocking-prompt bridge as ``clarify``).

The agent declares presentation intent; it never drives the layout directly.
"""

import json
import os
from typing import Any, Callable, Dict, Optional

from tools.registry import registry, tool_error

VALID_ACTIONS = ("show", "close", "list")
VALID_MODES = ("preview", "keep")


def workbench_tool(
    action: str,
    target: Optional[str] = None,
    mode: str = "keep",
    activate: bool = True,
    callback: Optional[Callable] = None,
) -> str:
    """Dispatch one Workbench action and return the renderer's reply as JSON."""
    if callback is None:
        return tool_error("workbench is only available in the Alice desktop app.")

    action = (action or "").strip().lower()

    if action not in VALID_ACTIONS:
        return tool_error(f"action must be one of {', '.join(VALID_ACTIONS)}.")

    target = (target or "").strip() or None

    if action in ("show", "close") and not target:
        return tool_error(f"action '{action}' requires a target.")

    mode = (mode or "keep").strip().lower()

    if mode not in VALID_MODES:
        mode = "keep"

    try:
        raw = callback(
            action=action,
            target=target,
            mode=mode,
            activate=bool(activate),
        )
    except Exception as exc:  # noqa: BLE001
        return tool_error(f"Workbench request failed: {exc}")

    if not raw:
        return tool_error("The Workbench did not answer (timed out).")

    # The renderer answers with a JSON object; pass it through, else wrap text.
    try:
        return json.dumps(json.loads(raw), ensure_ascii=False)
    except (TypeError, ValueError):
        return json.dumps({"result": str(raw)}, ensure_ascii=False)


def check_workbench_requirements() -> bool:
    """Desktop GUI only — ALICE_DESKTOP is set on the gateway the app spawns."""
    return (os.getenv("ALICE_DESKTOP") or "").strip().lower() in ("1", "true", "yes")


WORKBENCH_SCHEMA: Dict[str, Any] = {
    "name": "workbench",
    "description": (
        "Present work in the user's Workbench panel (the side panel with Review, "
        "Files, Terminal and Browser tabs plus a preview rail) in the Alice desktop "
        "app. Use it for deliverables the user should SEE: an approved plan, a "
        "walkthrough, a report, a dev-server URL, a rendered page. "
        "Actions: 'show' opens (or focuses) a target; 'close' closes a tab you "
        "opened; 'list' returns the panel's current state as JSON "
        "{open, active, pane, tabs:[{key, kind, title, pinned, agent}]}. "
        "Targets: an absolute or cwd-relative file path, an http(s) URL, or a "
        "builtin tab (review, files, terminal, context). "
        "mode='preview' reuses the single preview slot (good for iterations), "
        "mode='keep' keeps a tab (good for deliverables). "
        "Do not use this for every file you touch, and never to drive the user's "
        "own browser. browser_navigate already presents pages it visits."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "action": {
                "type": "string",
                "enum": list(VALID_ACTIONS),
                "description": "show = open/focus, close = close your tab, list = read state.",
            },
            "target": {
                "type": "string",
                "description": (
                    "File path, http(s) URL, or builtin tab name (review, files, "
                    "terminal, context). Required for show/close."
                ),
            },
            "mode": {
                "type": "string",
                "enum": list(VALID_MODES),
                "description": "preview = single reusable slot; keep = persistent tab (default).",
            },
            "activate": {
                "type": "boolean",
                "description": (
                    "Bring the tab to front (default true). The desktop may refuse "
                    "to steal focus while the user is working elsewhere."
                ),
            },
        },
        "required": ["action"],
    },
}


registry.register(
    name="workbench",
    toolset="workbench",
    schema=WORKBENCH_SCHEMA,
    handler=lambda args, **kw: workbench_tool(
        action=args.get("action", ""),
        target=args.get("target"),
        mode=args.get("mode", "keep"),
        activate=args.get("activate", True),
        callback=kw.get("callback"),
    ),
    check_fn=check_workbench_requirements,
    emoji="🗂️",
)
