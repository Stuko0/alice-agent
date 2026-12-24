"""``alice worktree`` — manage isolated git worktrees per Alice task.

Reuses the existing worktree helpers in ``cli.py`` and ``alice_cli/web_git.py``
rather than duplicating git plumbing. The active worktree pointer lives under
``get_alice_home()/worktrees/active.json`` so profiles stay isolated and
``alice worktree finish`` works from any directory.
"""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path
from typing import Any, Dict, Optional

from alice_constants import display_alice_home, get_alice_home


def _state_path() -> Path:
    path = get_alice_home() / "worktrees" / "active.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def _load_active() -> Optional[Dict[str, str]]:
    path = _state_path()
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) and data.get("path") else None
    except (OSError, ValueError):
        return None


def _save_active(info: Optional[Dict[str, str]]) -> None:
    path = _state_path()
    if info is None:
        path.unlink(missing_ok=True)
        return
    path.write_text(json.dumps(info, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def _repo_root() -> Optional[str]:
    from cli import _git_repo_root

    return _git_repo_root()


def cmd_worktree(args: Any) -> int:
    sub = getattr(args, "worktree_command", None) or "list"

    if sub == "start":
        from cli import _prune_stale_worktrees, _setup_worktree

        repo = _repo_root()
        if not repo:
            print("✗ Run `alice worktree start` inside a git repository.", file=sys.stderr)
            return 1
        _prune_stale_worktrees(repo)
        info = _setup_worktree(repo)
        if not info:
            return 1
        _save_active(info)
        print(f"✓ Worktree ready: {info['path']}")
        print(f"  Branch:         {info['branch']}")
        print(f"  cd {info['path']} && alice")
        return 0

    if sub == "list":
        from alice_cli.web_git import worktree_list

        repo = _repo_root()
        if not repo:
            print("Not inside a git repository.", file=sys.stderr)
            return 1
        active = _load_active()
        rows = worktree_list(repo)
        for row in rows:
            marker = " *" if active and row.get("path") == active.get("path") else ""
            print(f"{marker} {row.get('path')}  {row.get('branch', '')}")
        if active and not any(r.get("path") == active.get("path") for r in rows):
            print(f"  (active pointer {active['path']} no longer exists)")
        return 0

    if sub == "finish":
        from cli import _cleanup_worktree
        from alice_cli.web_git import _git_out

        active = _load_active()
        if not active:
            print("No active Alice worktree for this profile.", file=sys.stderr)
            return 1
        path = active["path"]
        if not Path(path).is_dir():
            _save_active(None)
            print(f"Worktree already removed: {path}")
            return 0
        repo = active.get("repo_root") or _repo_root()
        if repo:
            status = _git_out(path, ["status", "--porcelain"])
            if status.strip():
                if not getattr(args, "force", False):
                    print("Worktree has uncommitted changes. Commit them, or pass --force to discard.")
                    return 1
        _cleanup_worktree(active)
        _save_active(None)
        print(f"✓ Removed worktree {path} (branch {active.get('branch', '')} kept)")
        return 0

    if sub == "prune":
        from cli import _prune_stale_worktrees

        repo = _repo_root()
        if not repo:
            print("✗ Run `alice worktree prune` inside a git repository.", file=sys.stderr)
            return 1
        _prune_stale_worktrees(repo)
        print(f"✓ Pruned stale worktrees (state in {display_alice_home()}/worktrees/)")
        return 0

    print(f"unknown worktree subcommand: {sub}", file=sys.stderr)
    return 2
