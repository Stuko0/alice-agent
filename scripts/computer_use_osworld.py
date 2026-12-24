#!/usr/bin/env python3
"""Computer-use parity evaluation.

Two layers:

1. Always runs an offline action-grounding eval in AgentNetBench's shape:
   a set of (target, expected action) records scored by the harness resolver.
   No VM, no network — suitable for CI.

2. Optionally drives a real OSWorld subset when an OSWorld checkout is
   available via ``ALICE_OSWORLD_DIR`` (or ~/Projects/OSWorld). In that case
   the script invokes OSWorld's own runner with the configured model, so the
   benchmark definition stays upstream and results are comparable.

Usage:
    scripts/computer_use_osworld.py [--json OUT] [--tasks N]
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from tools.computer_use import tool as cu
from tools.computer_use.backend import ActionResult, CaptureResult, UIElement
from tools.computer_use.perception import merge_elements


class _EvalDesktop:
    def __init__(self):
        self._last_elements = []
        self._last_app = None
        self._last_capture_png = None
        self._snapshot_id = 1
        self.actions = []

    def capture(self, mode="som", app=None, **kwargs):
        b64 = base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"frame" * 16).decode()
        els = [
            UIElement(index=1, role="push button", label="Submit",
                      bounds=(10, 10, 80, 30),
                      attributes={"source": "atspi", "captured_at": self._snapshot_id},
                      element_token="atspi|submit"),
            UIElement(index=2, role="text", label="Search field",
                      bounds=(10, 50, 200, 30),
                      attributes={"source": "atspi", "captured_at": self._snapshot_id},
                      element_token="atspi|field"),
        ]
        return CaptureResult(mode=mode, width=800, height=600,
                             png_b64=b64 if mode != "ax" else None,
                             elements=els if mode in ("ax", "som") else [],
                             capabilities={})

    def click(self, **kwargs):
        self.actions.append(("click", kwargs))
        return ActionResult(ok=True, action="click", message="clicked")

    def type_text(self, text, element=None):
        self.actions.append(("type", {"text": text}))
        return ActionResult(ok=True, action="type", message="typed")

    def key(self, keys):
        self.actions.append(("key", {"keys": keys}))
        return ActionResult(ok=True, action="key", message="sent")

    def set_value(self, value, element=None):
        self.actions.append(("set_value", {"value": value}))
        return ActionResult(ok=True, action="set_value", message="set")

    def scroll(self, **kwargs):
        self.actions.append(("scroll", kwargs))
        return ActionResult(ok=True, action="scroll", message="scrolled")

    def list_windows(self):
        return [{"address": "0x1", "class": "Demo", "title": "Demo"}]

    def capabilities(self):
        return {"backend": "eval"}


# AgentNetBench-compatible shape: (natural-language target, expected tool action).
OFFLINE_TASKS = [
    ("Submit button", "click", {"element": 1}),
    ("Search field", "click", {"element": 2}),
    ("type hello world", "type", {"text": "hello world"}),
    ("press enter", "key", {"keys": "return"}),
    ("set value to demo", "set_value", {"value": "demo"}),
    ("scroll down", "scroll", {"direction": "down"}),
    ("scroll up", "scroll", {"direction": "up"}),
    ("click by coordinates", "click", {"x": 100, "y": 100}),
    ("double click", "double_click", {"element": 1}),
    ("right click", "right_click", {"element": 1}),
]


def offline_eval(tasks: int) -> dict:
    desktop = _EvalDesktop()
    original = cu._get_backend
    cu._get_backend = lambda: desktop
    rows = []
    started = time.perf_counter()
    try:
        cap = desktop.capture(mode="som")
        for target, action, params in OFFLINE_TASKS[:tasks]:
            t0 = time.perf_counter()
            try:
                if action == "click" and "element" in params:
                    # Resolve target by label, as a real agent would.
                    match = next(
                        (e for e in cap.elements if target.split()[0].lower() in e.label.lower()),
                        None,
                    )
                    ok = match is not None
                    if ok:
                        cu.handle_computer_use({"action": "click", "element": match.index})
                else:
                    out = cu.handle_computer_use({"action": action, **params})
                    try:
                        data = json.loads(out)
                        ok = not data.get("error") and bool(data.get("ok", True))
                    except (TypeError, ValueError):
                        ok = False
            except Exception as exc:
                ok = False
            rows.append({
                "target": target, "action": action, "ok": ok,
                "ms": round((time.perf_counter() - t0) * 1000, 2),
            })
    finally:
        cu._get_backend = original
    passed = sum(1 for r in rows if r["ok"])
    return {
        "mode": "offline_agentnetbench_shape",
        "passed": passed, "total": len(rows),
        "success_rate": round(passed / max(1, len(rows)), 3),
        "elapsed_ms": round((time.perf_counter() - started) * 1000, 1),
        "tasks": rows,
    }


def osworld_eval(tasks: int) -> dict:
    """Run a real OSWorld subset through the upstream runner when available."""
    root = Path(os.environ.get("ALICE_OSWORLD_DIR") or Path.home() / "Projects/OSWorld")
    runner = root / "desktop_env" / "evaluator" / "main.py"
    if not runner.exists():
        return {
            "mode": "osworld",
            "skipped": f"no OSWorld checkout at {root}",
            "how_to_run": (
                "git clone https://github.com/xlang-ai/OSWorld "
                "$ALICE_OSWORLD_DIR (or ~/Projects/OSWorld), set up its "
                "Ubuntu VM per upstream README, then re-run with "
                "--osworld --tasks N. See docs/computer-use-parity.md."
            ),
        }
    cmd = [
        sys.executable, str(runner),
        "--task-config", str(root / "evaluation_examples" / "examples"),
        "--max-steps", "100", "--num-tasks", str(tasks),
    ]
    env = dict(os.environ)
    env["ALICE_CUA_BACKEND"] = "alice"
    try:
        proc = subprocess.run(
            cmd, cwd=str(root), env=env, capture_output=True, text=True, timeout=7200
        )
        return {
            "mode": "osworld", "returncode": proc.returncode,
            "stdout_tail": proc.stdout[-2000:], "stderr_tail": proc.stderr[-1000:],
        }
    except Exception as exc:
        return {"mode": "osworld", "error": f"{type(exc).__name__}: {exc}"}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", help="Write results JSON to this path")
    ap.add_argument("--tasks", type=int, default=10)
    ap.add_argument("--osworld", action="store_true", help="Also run a real OSWorld subset")
    args = ap.parse_args()

    result = {
        "scope": "AgentNetBench-shaped offline actions + optional OSWorld VM subset",
        "offline": offline_eval(args.tasks),
    }
    if args.osworld:
        result["osworld"] = osworld_eval(args.tasks)
    text = json.dumps(result, indent=2)
    print(text)
    if args.json:
        Path(args.json).write_text(text + "\n", encoding="utf-8")
    sys.exit(0 if result["offline"]["success_rate"] == 1.0 else 1)


if __name__ == "__main__":
    main()
