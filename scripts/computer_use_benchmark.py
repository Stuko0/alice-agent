#!/usr/bin/env python3
"""Read-only computer_use benchmark.

Runs a fixed sequence of observation tasks and reports latency + element
counts. No clicks, typing or focus changes.

Usage:
    python scripts/computer_use_benchmark.py [app] [--json]
"""

from __future__ import annotations

import json
import sys
import time


def _run(action_args: dict) -> tuple[dict, float]:
    from tools.computer_use.tool import handle_computer_use

    t0 = time.perf_counter()
    raw = handle_computer_use(action_args)
    elapsed = time.perf_counter() - t0
    if isinstance(raw, dict):
        payload = raw
    else:
        try:
            payload = json.loads(raw)
        except Exception:
            payload = {"raw": str(raw)[:200]}
    return payload, elapsed


def main() -> int:
    app = None
    as_json = "--json" in sys.argv
    for arg in sys.argv[1:]:
        if not arg.startswith("-"):
            app = arg
            break

    rows = []

    def task(name: str, args: dict) -> dict:
        payload, elapsed = _run(args)
        rows.append(
            {
                "task": name,
                "seconds": round(elapsed, 3),
                "elements": payload.get("total_elements", len(payload.get("elements", []) or [])),
                "ok": not bool(payload.get("error")),
                "detail": payload.get("error")
                or payload.get("summary", "")[:80]
                or payload.get("message", ""),
            }
        )
        return payload

    caps = task("capabilities", {"action": "capabilities"})
    cap = task("capture_ax", {"action": "capture", "mode": "ax", **({"app": app} if app else {})})
    task("capture_screen", {"action": "capture", "mode": "vision", "app": "screen"})

    elements = cap.get("elements") or []
    if elements:
        first = elements[0]
        query = str(first.get("label") or "")[:20]
        role = str(first.get("role") or "")
        task("find", {"action": "find", "query": query, "role": role, **({"app": app} if app else {})})
        task(
            "wait_for",
            {"action": "wait_for", "query": query, "role": role, "timeout": 2,
             **({"app": app} if app else {})},
        )
        task("scroll_into_view", {"action": "scroll_into_view", "element": first.get("index", 1),
                                  **({"app": app} if app else {})})
    else:
        rows.append({"task": "find", "seconds": 0, "elements": 0, "ok": False,
                     "detail": "no elements in AX capture"})

    if as_json:
        print(json.dumps({"app": app, "capabilities": caps.get("capabilities"), "tasks": rows},
                         ensure_ascii=False, indent=2))
    else:
        print(f"computer_use benchmark (app={app or 'focused'})")
        for row in rows:
            status = "ok" if row["ok"] else "FAIL"
            print(f"  {row['task']:<18} {row['seconds']:>7.3f}s  "
                  f"elements={row['elements']:<4} {status}  {row['detail']}")
    return 0 if all(row["ok"] for row in rows[:2]) else 1


if __name__ == "__main__":
    raise SystemExit(main())
