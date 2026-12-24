#!/usr/bin/env python3
"""Reproducible harness-level computer-use evaluation.

Drives the real `computer_use` dispatch through a deterministic fake desktop
(no display server required) and reports success per task.  This measures the
*harness contract* (commands, verification, error messages, element handling),
not visual grounding — a live GUI eval needs a desktop session and is run
separately with `alice computer-use doctor --native`.

Usage:
    scripts/computer_use_eval.py [--json OUT]
"""

from __future__ import annotations

import argparse
import base64
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from tools.computer_use import tool as cu
from tools.computer_use.backend import ActionResult, CaptureResult, UIElement


class FakeDesktop:
    """Small deterministic desktop: 3 windows, a text field and a button."""

    def __init__(self):
        self._app = "Demo"
        self._last_app = None
        self._last_capture_png = None
        self._last_capture_args = {}
        self._last_elements = []
        self._snapshot_id = 1
        self._text = ""
        self._clicked = []
        self._frames = [b"\x89PNG\r\n\x1a\n" + bytes([i]) * 16 for i in range(6)]
        self._frame_i = 0

    def capture(self, mode="som", app=None, monitor=None, **kwargs):
        self._last_app = app
        self._last_capture_args = {"mode": mode, "app": app, "monitor": monitor}
        payload = self._frames[self._frame_i % len(self._frames)]
        self._frame_i += 1
        self._snapshot_id += 1
        b64 = base64.b64encode(payload).decode("ascii")
        elements = [
            UIElement(
                index=1, role="push button", label="Submit", bounds=(10, 10, 80, 30),
                attributes={"captured_at": self._snapshot_id},
                element_token="fake|button",
            ),
            UIElement(
                index=2, role="text", label=self._text or "Query", bounds=(10, 50, 200, 30),
                attributes={"captured_at": self._snapshot_id},
                element_token="fake|field",
            ),
        ]
        return CaptureResult(
            mode=mode, width=800, height=600,
            png_b64=b64 if mode != "ax" else None,
            elements=elements if mode in ("ax", "som") else [],
            app=app or "", capabilities={"backend": "fake", "element_source": "fake"},
        )

    def list_apps(self):
        return [{"name": "Demo", "bundle_id": "demo", "pid": 4242}]

    def click(self, **kwargs):
        self._clicked.append(kwargs)
        return ActionResult(ok=True, action="click", message="clicked", meta={})

    def type_text(self, text, element=None):
        self._text += text
        return ActionResult(ok=True, action="type", message="typed", meta={})

    def key(self, keys):
        return ActionResult(ok=True, action="key", message=f"sent {keys}", meta={})

    def set_value(self, value, element=None):
        self._text = value
        return ActionResult(ok=True, action="set_value", message="set", meta={})

    def scroll(self, **kwargs):
        return ActionResult(ok=True, action="scroll", message="scrolled", meta={})

    def drag(self, **kwargs):
        return ActionResult(ok=True, action="drag", message="dragged", meta={})

    def focus_app(self, app, raise_window=False):
        return ActionResult(ok=True, action="focus_app", message=f"focused {app}", meta={})

    def wait(self, seconds):
        return ActionResult(ok=True, action="wait", message="waited", meta={})

    def list_windows(self):
        return [{"address": "0x1", "class": "Demo", "title": "Demo Window"}]

    def close_window(self, window):
        return ActionResult(ok=True, action="close_window", message="closed")

    def move_window(self, window, x, y):
        return ActionResult(ok=True, action="move_window", message="moved")

    def resize_window(self, window, width, height):
        return ActionResult(ok=True, action="resize_window", message="resized")

    def capabilities(self):
        return {"backend": "fake", "element_source": "fake"}


from tools.computer_use.schema import COMPUTER_USE_SCHEMA as SCHEMA

TASKS = [
    ("capture_vision", lambda d: _ok(cu.handle_computer_use({"action": "capture", "mode": "vision"}))),
    ("capture_som", lambda d: _ok(cu.handle_computer_use({"action": "capture", "mode": "som"}))),
    ("capture_ax", lambda d: _ok(cu.handle_computer_use({"action": "capture", "mode": "ax"}))),
    ("capture_region_api", lambda d: "region" in str(SCHEMA["parameters"]["properties"].get("region", {}))),
    ("click_element", lambda d: _ok(cu.handle_computer_use({"action": "click", "element": 1}))),
    ("click_coordinates", lambda d: _ok(cu.handle_computer_use({"action": "click", "x": 42, "y": 9}))),
    ("type_text", lambda d: _ok(cu.handle_computer_use({"action": "type", "text": "hello"})) and d._text.endswith("hello")),
    ("set_value", lambda d: _ok(cu.handle_computer_use({"action": "set_value", "value": "abc"})) and d._text == "abc"),
    ("key_combo", lambda d: _ok(cu.handle_computer_use({"action": "key", "keys": "ctrl+v"}))),
    ("scroll", lambda d: _ok(cu.handle_computer_use({"action": "scroll", "direction": "down", "amount": 2}))),
    ("drag", lambda d: _ok(cu.handle_computer_use({"action": "drag", "from_coordinate": [1, 2], "to_coordinate": [3, 4]}))),
    ("list_apps", lambda d: '"pid": 4242' in cu.handle_computer_use({"action": "list_apps"})),
    ("focus_app", lambda d: _ok(cu.handle_computer_use({"action": "focus_app", "app": "Demo"}))),
    ("find_element", lambda d: '"found": true' in cu.handle_computer_use({"action": "find", "query": "submit"})),
    ("assert_visible", lambda d: '"found": true' in cu.handle_computer_use({"action": "assert_visible", "query": "submit"})),
    ("wait_until_stable", lambda d: '"stable"' in cu.handle_computer_use({"action": "wait_until_stable", "timeout": 1})),
    ("verify_meta", lambda d: _verify_meta(d)),
    ("list_windows", lambda d: '"0x1"' in cu.handle_computer_use({"action": "list_windows"})),
    ("wait_for_window", lambda d: '"found": true' in cu.handle_computer_use({"action": "wait_for_window", "app": "demo"})),
    ("close_window", lambda d: _ok(cu.handle_computer_use({"action": "close_window", "window": "0x1"}))),
    ("move_window", lambda d: _ok(cu.handle_computer_use({"action": "move_window", "window": "0x1", "x": 1, "y": 2}))),
    ("resize_window", lambda d: _ok(cu.handle_computer_use({"action": "resize_window", "window": "0x1", "width": 100, "height": 80}))),
    ("launch_app_schema", lambda d: "launch_app" in SCHEMA["parameters"]["properties"]["action"]["enum"]),
    ("grounding_plugin", lambda d: "openai_compatible" in [
        n for n, _, _ in __import__("plugins.grounding", fromlist=["x"]).discover_grounding_providers()
    ]),
    ("ground_schema", lambda d: "ground" in SCHEMA["parameters"]["properties"]["action"]["enum"]),
]


def _ok(result) -> bool:
    if isinstance(result, dict):
        if result.get("error"):
            return False
        if "_multimodal" in result:
            return True
        return bool(result.get("ok", True))
    try:
        data = json.loads(result)
    except (TypeError, ValueError):
        return False
    return not data.get("error") and bool(data.get("ok", data.get("success", True)))


def _verify_meta(d) -> bool:
    res = ActionResult(ok=True, action="click", message="ok")
    before = d._last_capture_png
    d._last_capture_png = base64.b64encode(b"X" * 32).decode("ascii")
    cap = cu._verify_action(d, res)
    d._last_capture_png = before
    return cap is not None and "verified" in (res.meta or {})


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", help="Write results JSON to this path")
    args = ap.parse_args()

    desktop = FakeDesktop()
    original = cu._get_backend
    cu._get_backend = lambda: desktop
    results = []
    started = time.perf_counter()
    try:
        for name, check in TASKS:
            t0 = time.perf_counter()
            try:
                ok = bool(check(desktop))
                error = ""
            except Exception as exc:
                ok, error = False, f"{type(exc).__name__}: {exc}"
            results.append({
                "task": name, "ok": ok, "ms": round((time.perf_counter() - t0) * 1000, 2),
                "error": error,
            })
    finally:
        cu._get_backend = original

    passed = sum(1 for r in results if r["ok"])
    summary = {
        "scope": "harness contract (fake desktop; not visual grounding)",
        "passed": passed, "total": len(results),
        "success_rate": round(passed / len(results), 3),
        "elapsed_ms": round((time.perf_counter() - started) * 1000, 1),
        "tasks": results,
    }
    text = json.dumps(summary, indent=2)
    print(text)
    if args.json:
        Path(args.json).write_text(text + "\n", encoding="utf-8")
    sys.exit(0 if passed == len(results) else 1)


if __name__ == "__main__":
    main()
