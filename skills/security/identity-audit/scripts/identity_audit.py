#!/usr/bin/env python3
"""Non-human identity & posture audit (stdlib only, never prints secret values).

Inventories credential NAMES/scopes from ~/.alice/.env, OAuth token files,
gateway allowlists and installed MCP servers; flags allow-all flags,
unknown env keys (ALICE_* non-secret drift) and broad permissions.

Usage:
  python3 skills/security/identity-audit/scripts/identity_audit.py [--out path]
"""

from __future__ import annotations

import argparse
import json
import os
import re
from pathlib import Path
from typing import Any, Dict, List

ALLOW_ALL_RE = re.compile(r"(?i)(allow_all_users|allow_private_urls|disable_approval|yolo)")
KNOWN_SECRET_HINTS = ("KEY", "TOKEN", "SECRET", "PASSWORD", "CREDENTIAL", "AUTH")
ALICE_NON_SECRET_OK = {"ALICE_HOME", "ALICE_ENVIRONMENT_HINT", "ALICE_TUI", "ALICE_PLAN_MODE"}


def _env_keys(env_path: Path) -> List[Dict[str, Any]]:
    if not env_path.is_file():
        return []
    keys: List[Dict[str, Any]] = []
    for lineno, line in enumerate(env_path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
        raw = line.strip()
        if not raw or raw.startswith("#") or "=" not in raw:
            continue
        name = raw.split("=", 1)[0].strip()
        if not re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", name):
            continue
        looks_secret = any(h in name.upper() for h in KNOWN_SECRET_HINTS)
        keys.append({"name": name, "line": lineno, "looks_secret": looks_secret, "value": "<redacted>"})
    return keys


def audit(home: Path) -> Dict[str, Any]:
    home = Path(home)
    findings: List[Dict[str, Any]] = []
    env_keys = _env_keys(home / ".env")
    for item in env_keys:
        name = item["name"]
        if ALLOW_ALL_RE.search(name):
            findings.append({"severity": "high", "type": "allow-all-flag", "name": name,
                             "detail": "Broad access flag set; verify least privilege"})
        if name.startswith("ALICE_") and name not in ALICE_NON_SECRET_OK and not item["looks_secret"]:
            findings.append({"severity": "medium", "type": "non-secret-alice-env", "name": name,
                             "detail": "Non-secret ALICE_* env var; prefer config.yaml"})

    cfg: Dict[str, Any] = {}
    cfg_path = home / "config.yaml"
    if cfg_path.is_file():
        try:
            import yaml
            cfg = yaml.safe_load(cfg_path.read_text(encoding="utf-8", errors="replace")) or {}
        except Exception:
            cfg = {}
    if not isinstance(cfg, dict):
        cfg = {}

    # Gateway allowlist posture (names/counts only, never user IDs or secrets).
    gateway = cfg.get("gateway") or {}
    allowlists = {
        k: len(v) if isinstance(v, (list, tuple, dict)) else (1 if v else 0)
        for k, v in gateway.items()
        if "allow" in k.lower() or "allowed" in k.lower()
    }

    # OAuth token files (existence + mtime only, never contents).
    oauth_files = []
    for p in sorted(home.glob("*token*.json")) + sorted(home.glob("oauth*.json")):
        oauth_files.append({"name": p.name, "mode": oct(p.stat().st_mode & 0o777)})

    # Installed MCP servers (names/transports only).
    mcp_servers = []
    mcp_cfg = cfg.get("mcp_servers") or cfg.get("mcp") or {}
    if isinstance(mcp_cfg, dict):
        for name, entry in mcp_cfg.items():
            if isinstance(entry, dict):
                mcp_servers.append({
                    "name": str(name),
                    "transport": str(entry.get("transport") or ("stdio" if "command" in entry else "http")),
                    "has_oauth": bool(entry.get("auth") == "oauth"),
                })

    return {
        "home": str(home),
        "env_keys": env_keys,
        "oauth_files": oauth_files,
        "gateway_allowlist_sizes": allowlists,
        "mcp_servers": mcp_servers,
        "findings": findings,
        "secret_values_included": False,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Audit non-human identities (names/scopes only)")
    ap.add_argument("--out", help="Optional output JSON path under ALICE_HOME")
    args = ap.parse_args()
    home = Path(os.getenv("ALICE_HOME") or (Path.home() / ".alice"))
    report = audit(home)
    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(report, indent=2, ensure_ascii=False)[:40000])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
