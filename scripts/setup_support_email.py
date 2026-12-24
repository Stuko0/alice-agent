#!/usr/bin/env python3
"""Configure Stuko support email aliases via Cloudflare Email Routing.

Creates/updates forwarding rules so ``support@``, ``privacy@`` and ``hello@``
on the configured zone forward to a single personal inbox (default:
avplaying@gmail.com). Uses the Cloudflare API token already stored in
``~/.alice/.env`` (``CLOUDFLARE_API_TOKEN`` / ``CLOUDFLARE_ZONE_ID``) or the
process environment.

Usage:
    python scripts/setup_support_email.py --dry-run
    python scripts/setup_support_email.py --apply

The script is idempotent: existing rules for the same address are updated, and
an existing catch-all rule is left untouched.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

ZONE_NAME = "stuko.dev"
DOMAIN = "stuko.dev"
DEFAULT_TARGET = "avplaying@gmail.com"
ALIASES = ("support", "privacy", "hello", "security")

API = "https://api.cloudflare.com/client/v4"


def _load_env() -> dict:
    """Read KEY=VALUE pairs from the process env then ~/.alice/.env."""
    values: dict[str, str] = {}
    env_path = Path(os.environ.get("ALICE_HOME", Path.home() / ".alice")) / ".env"
    if env_path.is_file():
        for line in env_path.read_text(encoding="utf-8", errors="ignore").splitlines():
            m = re.match(r"^\s*([A-Z0-9_]+)\s*=\s*(.*)$", line)
            if not m:
                continue
            key, val = m.group(1), m.group(2).strip()
            if len(val) >= 2 and val[0] == val[-1] and val[0] in "\"'":
                val = val[1:-1]
            values[key] = val
    values.update({k: v for k, v in os.environ.items() if v})
    return values


def _request(method: str, path: str, token: str, body: dict | None = None):
    url = f"{API}/{path}"
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(
        url,
        data=data,
        method=method,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            return json.load(resp)
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode(errors="ignore")
        raise RuntimeError(f"{method} {path} failed: {exc.code} {detail}") from exc


def _resolve_zone(token: str, explicit: str | None) -> str:
    if explicit:
        return explicit
    data = _request("GET", f"zones?name={ZONE_NAME}", token)
    results = data.get("result") or []
    if not results:
        raise RuntimeError(f"Zone {ZONE_NAME} not found for this token")
    return results[0]["id"]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="Create/update the rules")
    parser.add_argument("--dry-run", action="store_true", help="Show planned changes only")
    parser.add_argument("--target", default=DEFAULT_TARGET, help="Forwarding destination inbox")
    parser.add_argument("--aliases", default=",".join(ALIASES), help="Comma-separated aliases")
    args = parser.parse_args()
    apply_changes = args.apply and not args.dry_run

    env = _load_env()
    token = env.get("CLOUDFLARE_API_TOKEN")
    if not token:
        print("CLOUDFLARE_API_TOKEN not found in environment or ~/.alice/.env", file=sys.stderr)
        return 2

    zone_id = _resolve_zone(token, env.get("CLOUDFLARE_ZONE_ID"))
    aliases = [a.strip().lower() for a in args.aliases.split(",") if a.strip()]

    routing = _request("GET", f"zones/{zone_id}/email/routing", token)
    if not (routing.get("result") or {}).get("enabled"):
        print("Cloudflare Email Routing is not enabled on the zone yet.", file=sys.stderr)
        print("Enable it once in the dashboard (Email → Email Routing → Enable).", file=sys.stderr)
        return 2

    rules = (_request("GET", f"zones/{zone_id}/email/routing/rules", token).get("result") or [])
    by_address = {}
    for rule in rules:
        for matcher in rule.get("matchers") or []:
            if matcher.get("type") == "literal" and matcher.get("field") == "to":
                by_address[matcher.get("value", "").lower()] = rule

    changed = 0
    for alias in aliases:
        address = f"{alias}@{DOMAIN}"
        existing = by_address.get(address)
        body = {
            "name": f"{alias}@{DOMAIN}",
            "enabled": True,
            "matchers": [{"type": "literal", "field": "to", "value": address}],
            "actions": [{"type": "forward", "value": [args.target]}],
        }
        if existing:
            current_targets = []
            for action in existing.get("actions") or []:
                current_targets.extend(action.get("value") or [])
            if current_targets == [args.target] and existing.get("enabled"):
                print(f"  = {address} -> {args.target} (already configured)")
                continue
            print(f"  ~ {address} -> {args.target} (updating rule)")
            if apply_changes:
                _request(
                    "PUT",
                    f"zones/{zone_id}/email/routing/rules/{existing['id']}",
                    token,
                    body,
                )
                changed += 1
        else:
            print(f"  + {address} -> {args.target} (create rule)")
            if apply_changes:
                _request("POST", f"zones/{zone_id}/email/routing/rules", token, body)
                changed += 1

    if apply_changes:
        print(f"Done — {changed} rule(s) changed.")
    else:
        print("Dry run only. Re-run with --apply to make these changes.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
