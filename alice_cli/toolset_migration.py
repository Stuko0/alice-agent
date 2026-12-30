"""Deterministic, read-only toolset migration planner for `alice doctor --dry-run`.

Compares a user's configured toolsets against the current `TOOLSETS` registry,
configurable checklist and `_DEFAULT_OFF_TOOLSETS`. Reports what a migration
would add/remove without writing config or swapping the live toolset (which
would break per-conversation prompt caching).
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from toolsets import TOOLSETS
from alice_cli.tools_config import CONFIGURABLE_TOOLSETS, _DEFAULT_OFF_TOOLSETS


def plan_toolset_migration(config: Optional[Dict[str, Any]] = None,
                           platform: str = "cli") -> Dict[str, Any]:
    """Return a read-only migration plan for ``platform``."""
    if config is None:
        try:
            from alice_cli.config import load_config
            config = load_config() or {}
        except Exception:
            config = {}
    if not isinstance(config, dict):
        config = {}

    registered = set(TOOLSETS)
    configurable = {key for key, _, _ in CONFIGURABLE_TOOLSETS}
    default_off = set(_DEFAULT_OFF_TOOLSETS)
    pts = config.get("platform_toolsets") or {}
    current = pts.get(platform) if isinstance(pts, dict) else None
    if not isinstance(current, list):
        current = []

    unknown = sorted({str(t) for t in current} - registered)
    explicit_opt_in = sorted({str(t) for t in current} & default_off)
    keep = sorted({str(t) for t in current} & registered)
    # Newly registered configurable toolsets that are safe to offer as opt-in
    # (never silently enabled mid-conversation).
    candidates = sorted(configurable - default_off - set(keep))
    recommended = [c for c in candidates if c in {"browser", "vision", "marketing", "mobile"}]

    return {
        "platform": platform,
        "mode": "dry-run (read-only)",
        "mutated": False,
        "current": sorted({str(t) for t in current}),
        "keep": keep,
        "remove_unknown": unknown,
        "explicit_opt_in": explicit_opt_in,
        "opt_in_candidates": candidates,
        "recommended_opt_in": recommended,
        "prompt_caching": "deferred (no live toolset swap)",
    }


def format_plan(plan: Dict[str, Any]) -> List[str]:
    """Human-readable doctor output lines."""
    lines = [
        f"Toolset migration dry-run ({plan['platform']}, read-only):",
        f"  Keep ({len(plan['keep'])}): {', '.join(plan['keep']) or 'none'}",
        f"  Remove unknown ({len(plan['remove_unknown'])}): {', '.join(plan['remove_unknown']) or 'none'}",
        f"  Explicit opt-in from default-off ({len(plan['explicit_opt_in'])}): {', '.join(plan['explicit_opt_in']) or 'none'}",
        f"  Opt-in candidates ({len(plan['opt_in_candidates'])}): {', '.join(plan['opt_in_candidates']) or 'none'}",
    ]
    if plan["recommended_opt_in"]:
        lines.append("  Apply deliberately, e.g. via `alice native` or `alice setup purpose`.")
    lines.append("  No config written; live toolsets unchanged (prompt caching preserved).")
    return lines
