"""``alice review`` — review agent-created skills before accepting or rejecting.

Wraps the curator's existing ``skill_usage`` / archive plumbing; no new
persistence or model tools.
"""

from __future__ import annotations

import sys
from typing import Any


def cmd_review(args: Any) -> int:
    sub = getattr(args, "review_command", None) or "list"
    from tools import skill_usage

    if sub == "list":
        records = skill_usage.load_usage()
        rows = [
            (name, rec) for name, rec in (records or {}).items()
            if skill_usage.is_agent_created(name)
        ]
        if not rows:
            print("No agent-created skills to review.")
            return 0
        for name, rec in sorted(rows):
            state = rec.get("state", "active")
            pinned = "pinned" if rec.get("pinned") else ""
            print(f"{name:<40} {state:<10} {pinned}")
        return 0

    skill = getattr(args, "skill", "")
    if not skill:
        print("A skill name is required.", file=sys.stderr)
        return 2
    if not skill_usage.is_agent_created(skill):
        print(f"'{skill}' is not agent-created; curator does not manage it.", file=sys.stderr)
        return 1

    if sub == "accept":
        skill_usage.set_pinned(skill, True)
        print(f"✓ Accepted '{skill}' (pinned; exempt from auto-archive)")
        return 0
    if sub == "reject":
        ok, msg = skill_usage.archive_skill(skill)
        print(("✓ " if ok else "✗ ") + msg)
        return 0 if ok else 1

    print(f"unknown review subcommand: {sub}", file=sys.stderr)
    return 2
