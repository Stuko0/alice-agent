#!/usr/bin/env python3
"""Evidence gate for promoting agent-created or updated skills (stdlib + repo helpers).

Checks HARDLINE frontmatter, AST10 governance, skills_guard verdict, optional
usage evidence, frozen eval set and explicit human approval before a skill
change is promoted. LLM proposals are never trusted on their own.

Usage:
  python3 evidence_gate.py <skill_dir> [--approved-by "Name"] [--require-usage]
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List

REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT))

from alice_constants import get_alice_home  # noqa: E402
from agent.skill_ab import aggregate_results, decide_winner  # noqa: E402
from tools import skills_guard  # noqa: E402

AST10_SCRIPT = REPO_ROOT / "skills" / "security" / "ast10-skill-review" / "scripts" / "ast10_review.py"


def _load_ast10():
    spec = importlib.util.spec_from_file_location("ast10_review_gate", AST10_SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _frontmatter(text: str) -> Dict[str, str]:
    m = re.match(r"^---\n(.*?)\n---", text, re.DOTALL)
    if not m:
        return {}
    out: Dict[str, str] = {}
    for line in m.group(1).splitlines():
        if ":" in line and not line.startswith(" "):
            k, v = line.split(":", 1)
            out[k.strip()] = v.strip().strip('"')
    return out


def _hardline(skill_dir: Path) -> Dict[str, Any]:
    skill_md = skill_dir / "SKILL.md"
    if not skill_md.is_file():
        return {"pass": False, "detail": "Missing SKILL.md"}
    fm = _frontmatter(skill_md.read_text(encoding="utf-8"))
    desc = fm.get("description", "")
    ok = (0 < len(desc) <= 60 and desc.endswith(".")
          and bool(fm.get("name")) and bool(fm.get("author")))
    return {"pass": ok, "name": fm.get("name", ""),
            "detail": "HARDLINE frontmatter OK" if ok else "HARDLINE frontmatter violation (≤60-char description ending with '.', name and author required)"}


def _eval_set(name: str, eval_dir: Path | None) -> Dict[str, Any]:
    root = eval_dir or (get_alice_home() / "skills" / ".eval")
    path = root / f"{name}.json"
    if not path.is_file():
        return {"pass": False, "detail": f"Missing frozen eval set: {path}"}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        return {"pass": False, "detail": f"Unreadable eval set: {exc}"}
    cases = data.get("cases") if isinstance(data, dict) else None
    if not isinstance(cases, list) or not cases:
        return {"pass": False, "detail": "Eval set must contain a non-empty 'cases' list"}
    ab: Dict[str, Any] | None = None
    if isinstance(data.get("assignments"), dict) and isinstance(data.get("results"), dict):
        stats = aggregate_results(data["assignments"], data["results"])
        ab = decide_winner(stats)
    return {"pass": True, "cases": len(cases), "ab_decision": ab,
            "detail": f"Frozen eval set with {len(cases)} case(s)"}


def review_skill(skill_dir: Path, *, approved_by: str = "",
                 eval_dir: Path | None = None, require_usage: bool = False,
                 require_eval: bool = True, require_approval: bool = True) -> Dict[str, Any]:
    skill_dir = Path(skill_dir)
    findings: List[Dict[str, str]] = []
    checks: Dict[str, Any] = {}

    hardline = _hardline(skill_dir)
    checks["hardline"] = hardline
    if not hardline["pass"]:
        findings.append({"area": "hardline", "severity": "high", "detail": hardline["detail"]})

    name = hardline.get("name") or skill_dir.name
    ast10 = _load_ast10().review(skill_dir)
    blockers = [f for f in ast10.get("findings", []) if f.get("severity") in {"critical", "high"}]
    checks["ast10"] = {"verdict": ast10.get("verdict"), "blocking": len(blockers)}
    for f in blockers[:10]:
        findings.append({"area": "ast10", "severity": f.get("severity", "high"),
                         "detail": f"{f.get('ast_id', '')} {f.get('file', '')}:{f.get('line', 0)} {f.get('detail', '')}"})

    scan = skills_guard.scan_skill(skill_dir, source="community")
    allowed, reason = skills_guard.should_allow_install(scan)
    checks["skills_guard"] = {"verdict": getattr(scan, "verdict", "unknown"), "allowed": allowed}
    if not allowed:
        findings.append({"area": "skills_guard", "severity": "high", "detail": reason})

    if require_usage:
        from tools import skill_usage
        rec = skill_usage.get_record(name) or {}
        count = skill_usage.activity_count(rec)
        checks["usage"] = {"activity": count}
        if count < 1:
            findings.append({"area": "usage", "severity": "medium",
                             "detail": "No usage evidence for this skill"})

    if require_eval:
        ev = _eval_set(name, eval_dir)
        checks["eval_set"] = ev
        if not ev["pass"]:
            findings.append({"area": "eval_set", "severity": "high", "detail": ev["detail"]})
    else:
        checks["eval_set"] = {"pass": True, "detail": "not required for staged updates"}

    checks["approval"] = {"approved_by": approved_by or "", "required": require_approval}
    if require_approval and not approved_by.strip():
        findings.append({"area": "approval", "severity": "critical",
                         "detail": "Explicit human approval (--approved-by) required before promotion"})

    verdict = "block" if findings else "pass"
    return {"skill": name, "verdict": verdict, "checks": checks, "findings": findings,
            "enforcement": "deterministic review aid; promotion requires human approval"}


def main() -> int:
    ap = argparse.ArgumentParser(description="Evidence gate for skill promotion")
    ap.add_argument("skill_dir", help="Path to candidate skill directory")
    ap.add_argument("--approved-by", default="", help="Human approver name")
    ap.add_argument("--eval-dir", default=None, help="Override frozen eval-set directory")
    ap.add_argument("--require-usage", action="store_true")
    args = ap.parse_args()
    report = review_skill(Path(args.skill_dir), approved_by=args.approved_by,
                          eval_dir=Path(args.eval_dir) if args.eval_dir else None,
                          require_usage=args.require_usage)
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 1 if report["verdict"] == "block" else 0


if __name__ == "__main__":
    raise SystemExit(main())
