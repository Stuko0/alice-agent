"""``alice tasks`` — unified view of background processes and subagents.

Reads the live ``ProcessRegistry`` and its durable checkpoint
(``~/.alice/processes.json``), plus ``tools.async_delegation``'s registry, so
tasks remain inspectable across gateway restarts without introducing a second
persistence layer or new model tools.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Dict, List

from alice_constants import get_alice_home


def _checkpoint_entries() -> List[Dict[str, Any]]:
    path = get_alice_home() / "processes.json"
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except (OSError, ValueError):
        return []


def _collect() -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    try:
        from tools.process_registry import process_registry

        for s in process_registry.list_sessions():
            rows.append({
                "kind": "process",
                "id": s["session_id"],
                "status": s["status"],
                "command": s.get("command", ""),
                "pid": s.get("pid"),
                "started_at": s.get("started_at", ""),
                "details": s.get("cwd", ""),
            })
    except Exception:
        pass

    live_ids = {r["id"] for r in rows}
    for entry in _checkpoint_entries():
        sid = entry.get("session_id")
        if sid and sid not in live_ids:
            rows.append({
                "kind": "process",
                "id": sid,
                "status": "recoverable",
                "command": str(entry.get("command", ""))[:200],
                "pid": entry.get("pid"),
                "started_at": str(entry.get("started_at", "")),
                "details": "from checkpoint (restart gateway to re-attach)",
            })

    try:
        from tools.async_delegation import list_async_delegations

        for d in list_async_delegations():
            if d.get("status") == "completed":
                continue
            rows.append({
                "kind": "delegation",
                "id": d.get("delegation_id", ""),
                "status": d.get("status", "unknown"),
                "command": (d.get("goal") or "")[:160],
                "pid": None,
                "started_at": str(d.get("created_at", "")),
                "details": d.get("session_key", ""),
            })
    except Exception:
        pass

    return rows


def cmd_tasks(args: Any) -> int:
    sub = getattr(args, "tasks_command", None) or "list"
    rows = _collect()

    if sub == "list":
        if not rows:
            print("No background tasks.")
            return 0
        print(f"{'ID':<16} {'KIND':<12} {'STATUS':<12} {'PID':<8} COMMAND")
        for r in rows:
            pid = str(r["pid"] or "-")
            print(f"{r['id']:<16} {r['kind']:<12} {r['status']:<12} {pid:<8} {r['command']}")
        return 0

    task_id = getattr(args, "task_id", "")
    if not task_id:
        print("A task ID is required.", file=sys.stderr)
        return 2
    match = next((r for r in rows if r["id"] == task_id), None)

    if sub == "logs":
        if not match or match["kind"] != "process":
            print(f"Unknown process task: {task_id}", file=sys.stderr)
            return 1
        from tools.process_registry import process_registry

        result = process_registry.read_log(task_id, offset=0, limit=500)
        print(result.get("output", ""))
        return 0

    if sub == "kill":
        if not match:
            print(f"Unknown task: {task_id}", file=sys.stderr)
            return 1
        if match["kind"] == "delegation":
            from tools.delegate_tool import interrupt_subagent

            ok = interrupt_subagent(task_id)
            print("✓ Interrupted" if ok else "✗ Could not interrupt")
            return 0 if ok else 1
        from tools.process_registry import process_registry

        result = process_registry.kill_process(task_id)
        ok = result.get("success", False)
        print("✓ Killed" if ok else f"✗ {result.get('error', 'kill failed')}")
        return 0 if ok else 1

    if sub == "clear":
        path = get_alice_home() / "processes.json"
        if path.exists():
            path.unlink()
        print("✓ Cleared stale process checkpoint")
        return 0

    print(f"unknown tasks subcommand: {sub}", file=sys.stderr)
    return 2
