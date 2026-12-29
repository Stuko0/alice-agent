#!/usr/bin/env python3
"""Check a staged marketing execution plan for missing approval gates (stdlib).

Reviews a JSON plan of proposed actions. It is a review aid, not an enforcement
boundary: live ad accounts, CRM writes and sends are only ever mutated by an
external MCP/approval gate after explicit human confirmation.

Plan shape:
  {"actions": [{"action": "pause_campaign"|"set_budget"|"send_email"|...,
                "target": "...", "status": "staged",
                "approval": "approved-by:<name>"}]}

Usage:
  python3 skills/marketing/marketing-execution-guard/scripts/plan_guard.py plan.json
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any, Dict, List

MUTATING = re.compile(
    r"(?i)(pause|resume|enable|disable|set_budget|increase_budget|decrease_budget|"
    r"update_audience|create_campaign|delete_campaign|send_email|send_sms|publish_post|"
    r"enrol|enroll|update_contact|write_)"
)
APPROVED = re.compile(r"^approved-by:.+", re.IGNORECASE)


def review(plan: Dict[str, Any]) -> Dict[str, Any]:
    actions = plan.get("actions") if isinstance(plan, dict) else None
    if not isinstance(actions, list):
        raise ValueError("plan must be a JSON object with an 'actions' list")
    findings: List[Dict[str, Any]] = []
    mutating_count = 0
    for idx, item in enumerate(actions, 1):
        if not isinstance(item, dict):
            findings.append({"line": idx, "severity": "high", "rule": "invalid-action",
                             "detail": "action entry must be a mapping"})
            continue
        name = str(item.get("action") or "")
        if not MUTATING.search(name):
            continue
        mutating_count += 1
        status = str(item.get("status") or "").lower()
        approval = str(item.get("approval") or "")
        if status != "staged":
            findings.append({"line": idx, "severity": "critical", "rule": "not-staged",
                             "detail": f"{name} must be staged, not executed directly"})
        if not APPROVED.match(approval):
            findings.append({"line": idx, "severity": "critical", "rule": "missing-approval",
                             "detail": f"{name} requires approved-by:<human>"})
    verdict = "block" if findings else "pass"
    return {
        "verdict": verdict,
        "actions_reviewed": len(actions),
        "mutating_actions": mutating_count,
        "findings": findings,
        "enforcement": "heuristic review aid; live mutations require external approval gates",
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Review staged marketing plan approvals")
    ap.add_argument("plan", help="Path to JSON plan")
    args = ap.parse_args()
    plan = json.loads(Path(args.plan).read_text(encoding="utf-8"))
    report = review(plan)
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 1 if report["verdict"] == "block" else 0


if __name__ == "__main__":
    raise SystemExit(main())
