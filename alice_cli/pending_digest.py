"""Pending-write digest for the CLI startup line (RSI atom A9.3).

The self-improvement review stages its writes for approval. Without a digest
they sit silently under ``/skills pending`` until the user remembers to look.
"""

from __future__ import annotations

from typing import Any, Dict, Optional


def _plural(count: int, singular: str) -> str:
    return f"{count} {singular}" if count == 1 else f"{count} {singular}s"


def format_pending_digest(digest: Optional[Dict[str, Any]], *, limit: int = 2) -> Optional[str]:
    """One-line digest (plus a few items) or None when nothing is pending."""
    if not isinstance(digest, dict):
        return None

    total = int(digest.get("total") or 0)

    if total <= 0:
        return None

    by_subsystem = digest.get("by_subsystem") or {}
    detail = ", ".join(
        part
        for part in (
            _plural(int(by_subsystem.get("skills") or 0), "skill write"),
            _plural(int(by_subsystem.get("memory") or 0), "memory write"),
        )
        if not part.startswith("0 ")
    )

    lines = [f"⏳ {total} write(s) await approval ({detail})"]

    for item in (digest.get("items") or [])[: max(0, int(limit))]:
        where = "/skills pending" if item.get("subsystem") == "skills" else "/memory pending"
        label = str(item.get("summary") or item.get("id") or "").strip()
        lines.append(f"   • {label}  [{where}]")

    return "\n".join(lines)
