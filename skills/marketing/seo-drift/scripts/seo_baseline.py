#!/usr/bin/env python3
"""SEO drift/baseline monitor (stdlib only).

Usage:
  python3 skills/marketing/seo-drift/scripts/seo_baseline.py snapshot <site_key> <url> [...]
  python3 skills/marketing/seo-drift/scripts/seo_baseline.py diff <site_key>

Stores per-URL snapshots under $ALICE_HOME/seo/baselines/<site_key>.json and
reports accidental noindex, canonical swaps, title/meta/schema changes.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any, Dict, List

# Reuse the audit page parser without duplicating HTML logic.
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "seo-audit" / "scripts"))
from seo_audit import audit_page  # noqa: E402

WATCHED = ("status", "title", "description", "robots", "canonical", "json_ld_blocks")


def _baseline_path(site_key: str) -> Path:
    if not site_key.replace("-", "").replace("_", "").isalnum():
        raise ValueError("Invalid site key")
    home = Path(os.getenv("ALICE_HOME") or (Path.home() / ".alice"))
    path = home / "seo" / "baselines" / f"{site_key}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def snapshot(site_key: str, urls: List[str]) -> Dict[str, Any]:
    path = _baseline_path(site_key)
    old = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    current: Dict[str, Any] = {}
    changes: Dict[str, Dict[str, Any]] = {}
    for url in urls:
        page = audit_page(url)
        current[url] = {k: page.get(k) for k in WATCHED}
        if url in old:
            diff = {
                k: {"before": old[url].get(k), "after": current[url].get(k)}
                for k in WATCHED if old[url].get(k) != current[url].get(k)
            }
            if diff:
                changes[url] = diff
        else:
            changes[url] = {"new": True}
    path.write_text(json.dumps(current, indent=2, ensure_ascii=False), encoding="utf-8")
    return {"site": site_key, "path": str(path), "urls": len(current), "changes": changes}


def diff(site_key: str, urls: List[str]) -> Dict[str, Any]:
    path = _baseline_path(site_key)
    if not path.is_file():
        return {"error": f"No baseline for {site_key}; run snapshot first"}
    old = json.loads(path.read_text(encoding="utf-8"))
    return {
        "site": site_key,
        "changes": {
            url: {k: {"before": old[url].get(k), "after": live.get(k)}
                  for k in WATCHED if old[url].get(k) != live.get(k)}
            for url in urls if url in old
            for live in [audit_page(url)]
        },
    }


def main(argv: List[str]) -> int:
    if len(argv) < 3:
        print(__doc__)
        return 2
    cmd, site_key, *urls = argv
    if cmd == "snapshot":
        print(json.dumps(snapshot(site_key, urls), indent=2, ensure_ascii=False))
        return 0
    if cmd == "diff":
        print(json.dumps(diff(site_key, urls), indent=2, ensure_ascii=False))
        return 0
    print(f"Unknown command: {cmd}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
