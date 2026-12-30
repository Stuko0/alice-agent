#!/usr/bin/env python3
"""Staged, approval-gated update of a skill directory (stdlib + repo helpers).

Plan by default (read-only). Apply only with --apply --approved-by <human>:
snapshot existing target -> copy staged candidate -> re-run AST10/guard.

Usage:
  python3 update_gate.py <candidate_dir> --name <skill-name>
  python3 update_gate.py <candidate_dir> --name <skill-name> --apply --approved-by "Name"
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

REPO_ROOT = Path(__file__).resolve().parents[4]
sys_path = str(REPO_ROOT)

from alice_constants import get_alice_home  # noqa: E402

AST10_SCRIPT = REPO_ROOT / "skills" / "security" / "ast10-skill-review" / "scripts" / "ast10_review.py"
GATE_SCRIPT = REPO_ROOT / "skills" / "self-improvement" / "evidence-gate" / "scripts" / "evidence_gate.py"
SKIP_DIRS = {"__pycache__", ".git", ".pytest_cache"}


def _load(name: str, path: Path):
    if sys_path not in __import__("sys").path:
        __import__("sys").path.insert(0, sys_path)
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _files(root: Path) -> Dict[str, str]:
    if not root.is_dir():
        return {}
    out: Dict[str, str] = {}
    for p in root.rglob("*"):
        if p.is_file() and not (set(p.parts) & SKIP_DIRS):
            out[p.relative_to(root).as_posix()] = str(p.stat().st_size)
    return out


def _diff(candidate: Path, target: Path) -> Dict[str, List[str]]:
    a, b = _files(candidate), _files(target)
    return {
        "added": sorted(set(a) - set(b)),
        "removed": sorted(set(b) - set(a)),
        "changed_size": sorted(k for k in set(a) & set(b) if a[k] != b[k]),
    }


def plan(candidate: Path, name: str, *, approved_by: str = "",
         apply: bool = False, home: Path | None = None) -> Dict[str, Any]:
    candidate = Path(candidate)
    if not candidate.is_dir():
        raise ValueError(f"Candidate directory not found: {candidate}")
    slug = re.sub(r"[^a-z0-9-]+", "-", name.strip().lower()).strip("-")
    if not slug:
        raise ValueError("Invalid skill name")
    root = Path(home) if home else get_alice_home()
    target = root / "skills" / "creative" / slug
    # Prefer an existing install location if the skill lives in another category.
    if not target.is_dir():
        for existing in (root / "skills").glob(f"*/{slug}"):
            if existing.is_dir():
                target = existing
                break

    gate = _load("evidence_gate_update_suite", GATE_SCRIPT)
    assessment = gate.review_skill(candidate, approved_by="", require_eval=False, require_approval=False)
    findings = [f for f in assessment.get("findings", []) if f.get("area") != "approval"]

    report: Dict[str, Any] = {
        "skill": slug, "candidate": str(candidate), "target": str(target),
        "mode": "apply" if apply else "plan",
        "diff": _diff(candidate, target),
        "findings": findings,
        "approved_by": approved_by or "",
        "backup": None, "applied": False,
    }
    if apply and not approved_by.strip():
        report["findings"].append({"area": "approval", "severity": "critical",
                                   "detail": "--apply requires --approved-by <human>"})
    if report["findings"]:
        report["verdict"] = "block"
        return report

    report["verdict"] = "pass"
    if not apply:
        return report

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    if target.is_dir():
        backup = root / "skills" / ".backups" / f"{slug}-{stamp}"
        backup.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(target, backup, ignore=shutil.ignore_patterns(*SKIP_DIRS))
        report["backup"] = str(backup)
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(candidate, target, dirs_exist_ok=True,
                    ignore=shutil.ignore_patterns(*SKIP_DIRS))
    post = _load("ast10_update_suite_post", AST10_SCRIPT).review(target)
    report["post_apply_ast10"] = post.get("verdict")
    report["applied"] = True
    return report


def main() -> int:
    ap = argparse.ArgumentParser(description="Staged approval-gated skill update")
    ap.add_argument("candidate", help="Staged candidate skill directory")
    ap.add_argument("--name", required=True, help="Canonical skill name")
    ap.add_argument("--apply", action="store_true", help="Apply to ALICE_HOME after checks")
    ap.add_argument("--approved-by", default="", help="Human approver name")
    ap.add_argument("--home", default=None, help="Override ALICE_HOME (tests)")
    args = ap.parse_args()
    report = plan(Path(args.candidate), args.name, approved_by=args.approved_by,
                  apply=args.apply, home=Path(args.home) if args.home else None)
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 1 if report["verdict"] == "block" else 0


if __name__ == "__main__":
    raise SystemExit(main())
