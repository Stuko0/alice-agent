"""``alice batch`` — run multiple prompts in isolated git worktrees.

Each task gets its own worktree (via ``cli._setup_worktree``) and its own
``alice -z`` subprocess, bounded by a concurrency cap. Worktrees are left in
place for review (``alice worktree list`` / ``alice worktree finish``).
"""

from __future__ import annotations

import concurrent.futures
import json
import os
import subprocess
import sys
from typing import Any, Dict, List

from alice_constants import get_alice_home


def _run_one(index: int, prompt: str, dry_run: bool, model: str = "") -> Dict[str, Any]:
    from cli import _setup_worktree

    info = _setup_worktree()
    if not info:
        return {"index": index, "prompt": prompt, "ok": False, "error": "worktree creation failed"}
    path = info["path"]
    if dry_run:
        return {"index": index, "prompt": prompt, "ok": True, "worktree": path, "output": "(dry run)"}
    exe = sys.executable
    cmd = [exe, "-m", "alice_cli.main", "-z", prompt]
    if model:
        cmd.extend(["-m", model])
    try:
        res = subprocess.run(
            cmd, cwd=path, capture_output=True, text=True, timeout=600,
            stdin=subprocess.DEVNULL,
        )
        return {
            "index": index, "prompt": prompt, "ok": res.returncode == 0,
            "worktree": path, "branch": info.get("branch", ""),
            "output": (res.stdout or res.stderr).strip()[-4000:],
        }
    except Exception as exc:
        return {"index": index, "prompt": prompt, "ok": False, "worktree": path, "error": str(exc)}


def cmd_batch(args: Any) -> int:
    prompts: List[str] = list(getattr(args, "prompts", None) or [])
    if not prompts:
        print("usage: alice batch <prompt> [prompt ...]", file=sys.stderr)
        return 2
    dry_run = bool(getattr(args, "dry_run", False))
    workers = max(1, min(int(getattr(args, "workers", 2) or 2), 4))
    model = getattr(args, "model", "") or ""

    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(_run_one, i, p, dry_run, model) for i, p in enumerate(prompts)]
        results = [f.result() for f in futures]

    if getattr(args, "json", False):
        print(json.dumps(results, indent=2, ensure_ascii=False))
    else:
        for r in results:
            status = "✓" if r["ok"] else "✗"
            print(f"{status} [{r['index']}] {r['prompt'][:70]}")
            print(f"    worktree: {r.get('worktree', '-')}")
            if r.get("output"):
                for line in r["output"].splitlines()[:10]:
                    print(f"    {line}")
            if r.get("error"):
                print(f"    error: {r['error']}")
        print(f"Review with `alice worktree list`; clean up with `alice worktree finish`.")
    return 0 if all(r["ok"] for r in results) else 1
