#!/usr/bin/env python3
"""Deterministic pre-review security checks for a git diff (stdlib only).

Mantis-style workflow: run deterministic checks first, fix scoped issues,
escalate risky diffs (auth, approval, toolsets, gateway, SSRF) to a human.
Checks are review aids, not a security boundary (SECURITY.md §2.4).

Usage:
  python3 skills/security/secure-diff-review/scripts/security_checks.py --diff changes.diff
  python3 skills/security/secure-diff-review/scripts/security_checks.py --base origin/main --head HEAD
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List

BOUNDARY_PATH_RE = re.compile(
    r"(^|/)(SECURITY\.md|toolsets\.py|tools/approval\.py|tools/write_approval\.py|"
    r"gateway/mcp_proxy\.py|gateway/authz_mixin\.py|gateway/run\.py|"
    r"tools/url_safety\.py|tools/skills_guard\.py|alice_cli/config\.py|"
    r"alice_cli/main\.py|\.github/workflows/)",
    re.IGNORECASE,
)
SECRET_RE = re.compile(
    r"(?i)(sk-[A-Za-z0-9]{20,}|ghp_[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}|"
    r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----|"
    r"(?:api_key|token|password|secret)\s*[:=]\s*['\"][^'\"]{16,}['\"])"
)
UNSAFE_RE = re.compile(r"\b(eval|exec)\s*\(|shell\s*=\s*True|yaml\.load\s*\(|pickle\.loads\s*\(|subprocess\.\w+\([^)]*shell=True")
PIN_RE = re.compile(r"@latest\b|@main\b|uses:\s+\S+@(?!#|\s)|(?<!==)[<>=~]{1,2}[0-9]+\.[0-9]+")
SSRF_WIDEN_RE = re.compile(r"allow_private_urls\s*[:=]\s*True|ssrf_allowlist\s*[:=]\s*\[?\s*['\"]\*")


def parse_diff(text: str) -> List[Dict[str, Any]]:
    files: List[Dict[str, Any]] = []
    current: Dict[str, Any] | None = None
    for line in text.splitlines():
        if line.startswith("+++ b/"):
            current = {"path": line[6:].strip(), "added": []}
            files.append(current)
        elif current is not None and line.startswith("+") and not line.startswith("+++"):
            current["added"].append(line[1:])
    return files


def git_diff(base: str, head: str) -> str:
    return subprocess.run(
        ["git", "diff", f"{base}...{head}", "--unified=0"],
        capture_output=True, text=True, timeout=60, check=False,
    ).stdout


def check_files(files: List[Dict[str, Any]]) -> Dict[str, Any]:
    findings: List[Dict[str, Any]] = []
    boundary: List[str] = []
    for entry in files:
        path = entry["path"]
        if BOUNDARY_PATH_RE.search(path):
            boundary.append(path)
        for idx, line in enumerate(entry["added"], 1):
            if SECRET_RE.search(line):
                findings.append({"rule": "secret", "severity": "critical", "file": path,
                                 "line": idx, "action": "fix", "detail": "Possible secret literal in diff"})
            if UNSAFE_RE.search(line):
                findings.append({"rule": "unsafe-exec", "severity": "high", "file": path,
                                 "line": idx, "action": "escalate", "detail": "Dynamic execution / unsafe deserialization"})
            if SSRF_WIDEN_RE.search(line):
                findings.append({"rule": "ssrf-widen", "severity": "high", "file": path,
                                 "line": idx, "action": "escalate", "detail": "SSRF / private-URL restriction weakened"})
            if PIN_RE.search(line) and (path.endswith((".yml", ".yaml", ".toml", ".json", ".lock")) or "workflows/" in path):
                findings.append({"rule": "unpinned-dep", "severity": "medium", "file": path,
                                 "line": idx, "action": "fix", "detail": "Unpinned dependency or action ref"})
    escalate = bool(boundary) or any(f["action"] == "escalate" for f in findings)
    fix = any(f["action"] == "fix" for f in findings)
    verdict = "escalate" if escalate else "fix" if fix else "pass"
    return {"verdict": verdict, "boundary_files": sorted(set(boundary)), "findings": findings,
            "files_scanned": len(files)}


def main() -> int:
    ap = argparse.ArgumentParser(description="Deterministic security pre-review")
    ap.add_argument("--diff", help="Path to a unified diff file")
    ap.add_argument("--base", help="Git base ref")
    ap.add_argument("--head", default="HEAD", help="Git head ref (default HEAD)")
    args = ap.parse_args()
    if args.diff:
        text = Path(args.diff).read_text(encoding="utf-8", errors="replace")
    elif args.base:
        text = git_diff(args.base, args.head)
    else:
        ap.error("provide --diff or --base")
    result = check_files(parse_diff(text))
    print(json.dumps(result, indent=2, ensure_ascii=False)[:40000])
    return 1 if result["verdict"] in {"escalate", "fix"} else 0


if __name__ == "__main__":
    raise SystemExit(main())
