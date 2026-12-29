#!/usr/bin/env python3
"""Generate Sigma-style detection rules and scan JSONL logs offline (stdlib).

Usage:
  python3 skills/security/detection-engineering/scripts/detection_rules.py sigma [--out rules.json]
  python3 skills/security/detection-engineering/scripts/detection_rules.py scan <events.jsonl> [--rules rules.json]
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any, Dict, List

RULES: List[Dict[str, Any]] = [
    {
        "id": "auth-bruteforce", "title": "Repeated authentication failures",
        "severity": "high", "field": "event", "pattern": r"auth_fail",
        "threshold": 5, "group_by": "actor",
    },
    {
        "id": "privilege-escalation", "title": "Privilege or role change",
        "severity": "high", "field": "event", "pattern": r"(role_change|grant_admin|sudo)",
        "threshold": 1, "group_by": "actor",
    },
    {
        "id": "anomalous-tool-invocation", "title": "Sensitive tool invocation",
        "severity": "medium", "field": "tool", "pattern": r"(terminal|execute_code|browser_cdp)",
        "threshold": 1, "group_by": "actor",
    },
    {
        "id": "metadata-egress", "title": "Cloud metadata endpoint access",
        "severity": "critical", "field": "url", "pattern": r"(169\.254\.169\.254|metadata\.google\.internal)",
        "threshold": 1, "group_by": "actor",
    },
]


def to_sigma(rules: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return [
        {
            "title": r["title"], "id": r["id"], "status": "experimental",
            "level": r["severity"], "logsource": {"product": "alice-agent"},
            "detection": {
                "selection": {f"{r['field']}|re": r["pattern"]},
                "condition": "selection",
            },
        }
        for r in rules
    ]


def scan_log(path: Path, rules: List[Dict[str, Any]] | None = None) -> Dict[str, Any]:
    rules = rules or RULES
    events: List[Dict[str, Any]] = []
    for line in Path(path).read_text(encoding="utf-8", errors="replace").splitlines():
        if not line.strip():
            continue
        try:
            events.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    matches: List[Dict[str, Any]] = []
    for rule in rules:
        compiled = re.compile(rule["pattern"], re.IGNORECASE)
        counts: Dict[str, int] = {}
        for ev in events:
            value = str(ev.get(rule["field"], ""))
            if compiled.search(value):
                key = str(ev.get(rule.get("group_by", "actor"), "unknown"))
                counts[key] = counts.get(key, 0) + 1
        for actor, count in counts.items():
            if count >= rule["threshold"]:
                matches.append({"rule": rule["id"], "severity": rule["severity"],
                                "group": actor, "count": count, "title": rule["title"]})
    return {"events_scanned": len(events), "matches": matches, "rules": len(rules)}


def main() -> int:
    ap = argparse.ArgumentParser(description="Detection rules and offline JSONL scanner")
    ap.add_argument("command", choices=["sigma", "scan"])
    ap.add_argument("path", nargs="?", help="JSONL log path for scan")
    ap.add_argument("--out", help="Output path for sigma rules")
    ap.add_argument("--rules", help="Optional JSON rules file for scan")
    args = ap.parse_args()
    if args.command == "sigma":
        payload = to_sigma(RULES)
        text = json.dumps(payload, indent=2, ensure_ascii=False)
        if args.out:
            Path(args.out).write_text(text, encoding="utf-8")
        print(text)
        return 0
    if not args.path:
        ap.error("scan requires a JSONL log path")
    rules = json.loads(Path(args.rules).read_text(encoding="utf-8")) if args.rules else None
    print(json.dumps(scan_log(Path(args.path), rules), indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
