"""Read-only unified drift audit for Alice core, skills, MCPs and toolsets.

Complements ``alice update --check`` (new upstream commits) with a single
offline report covering Python lockfile, bundled skill modifications, MCP
catalog/tool pinning, toolset registration and config.yaml schema drift.

Nothing in this module mutates the install, config or skills.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional

from alice_constants import get_alice_home

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _lock_status() -> Dict[str, Any]:
    lock = PROJECT_ROOT / "uv.lock"
    if not lock.is_file():
        return {"status": "no-lockfile"}
    uv = shutil.which("uv")
    if not uv:
        return {"status": "uv-unavailable", "lockfile": str(lock)}
    try:
        res = subprocess.run([uv, "lock", "--check"], cwd=PROJECT_ROOT,
                             capture_output=True, text=True, timeout=45, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"status": "check-failed", "detail": str(exc)[:200]}
    return {"status": "ok" if res.returncode == 0 else "stale",
            "lockfile": str(lock), "detail": (res.stderr or "").strip()[:300]}


def _version() -> str:
    try:
        import tomllib
        return str(tomllib.loads((PROJECT_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
                   .get("project", {}).get("version", ""))
    except Exception:
        try:
            from alice_cli import __version__
            return str(__version__)
        except Exception:
            return ""


def collect_update_audit(config: Optional[Dict[str, Any]] = None,
                         *, home: Optional[Path] = None,
                         include_hub: bool = False) -> Dict[str, Any]:
    """Build a read-only drift report; never mutates state."""
    root = Path(home) if home else get_alice_home()
    if config is None:
        try:
            from alice_cli.config import load_config
            config = load_config() or {}
        except Exception:
            config = {}
    if not isinstance(config, dict):
        config = {}

    # Bundled skill drift (user edits preserved by `alice update`).
    try:
        from tools.skills_sync import list_user_modified_bundled_skills
        modified_skills = [m.get("name") for m in list_user_modified_bundled_skills()]
    except Exception:
        modified_skills = []

    # Optional network-backed hub check, off by default.
    hub_updates: List[str] = []
    hub_status = "skipped (use --hub-updates)"
    if include_hub:
        try:
            from tools.skills_hub import check_for_skill_updates
            hub_updates = [e.get("name") for e in check_for_skill_updates()
                           if e.get("status") == "update_available"]
            hub_status = "ok"
        except Exception as exc:
            hub_status = f"failed: {type(exc).__name__}"

    # MCP catalog + proxy pinning posture.
    try:
        from alice_cli import mcp_catalog
        entries = mcp_catalog.list_catalog()
        catalog = [{"name": e.name, "transport": e.transport.type} for e in entries]
        diagnostics = mcp_catalog.catalog_diagnostics()
    except Exception:
        catalog, diagnostics = [], []
    mcp_cfg = config.get("mcp") or {}
    proxy_cfg = mcp_cfg.get("proxy") or {} if isinstance(mcp_cfg, dict) else {}
    pinned = proxy_cfg.get("pinned_tools") or {} if isinstance(proxy_cfg, dict) else {}

    # Toolsets registered vs configurable vs user-enabled.
    from toolsets import TOOLSETS
    from alice_cli.tools_config import CONFIGURABLE_TOOLSETS, _DEFAULT_OFF_TOOLSETS
    configurable = {k for k, _, _ in CONFIGURABLE_TOOLSETS}
    pts = config.get("platform_toolsets") or {}
    enabled_by_platform = {
        str(platform): sorted(set(tools) & set(TOOLSETS))
        for platform, tools in pts.items() if isinstance(tools, list)
    } if isinstance(pts, dict) else {}

    # Config schema drift (top-level keys only).
    from alice_cli.config import DEFAULT_CONFIG
    missing_keys = sorted(set(DEFAULT_CONFIG) - set(config) - {"_config_version"})

    findings: List[Dict[str, str]] = []
    lock = _lock_status()
    if lock.get("status") == "stale":
        findings.append({"severity": "high", "area": "dependencies",
                         "detail": "uv.lock is stale; run `uv lock`"})
    for diag in diagnostics:
        findings.append({"severity": "high", "area": "mcp-catalog",
                         "detail": f"{diag[0]}: {diag[1]}"})
    for name in catalog:
        if name["transport"] == "http" and not any(
            str(k).startswith(f"{name['name']}.") for k in pinned
        ):
            findings.append({"severity": "low", "area": "mcp-pinning",
                             "detail": f"no pinned_tools entry for remote MCP {name['name']}"})

    return {
        "version": _version(),
        "home": str(root),
        "mode": "read-only",
        "dependencies": {"uv_lock": lock},
        "skills": {"user_modified_bundled": sorted(modified_skills),
                   "hub_updates": hub_updates, "hub_status": hub_status},
        "mcp": {"catalog": catalog, "configured": sorted((config.get("mcp_servers") or {}).keys()),
                "pinned_tools": len(pinned)},
        "toolsets": {"registered": len(TOOLSETS), "configurable": sorted(configurable),
                     "default_off": sorted(_DEFAULT_OFF_TOOLSETS),
                     "enabled_by_platform": enabled_by_platform},
        "config": {"missing_top_level_keys": missing_keys},
        "findings": findings,
    }


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description="Read-only unified drift audit")
    ap.add_argument("--hub-updates", action="store_true", help="Also check hub skills online")
    args = ap.parse_args()
    print(json.dumps(collect_update_audit(include_hub=args.hub_updates), indent=2, ensure_ascii=False))
