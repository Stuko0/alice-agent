#!/usr/bin/env python3
"""Static cloud/IaC hardening checks (stdlib only, evidence-based).

Scans Terraform, Dockerfile, YAML/JSON config files for high-signal risks:
public S3 buckets, wildcard IAM, IMDSv2 disabled, privileged containers,
:latest image tags, debug ports and insecure TLS versions.

Usage:
  python3 skills/security/cloud-hardening/scripts/iac_check.py <project_dir>
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any, Dict, List

CHECKS: List[tuple[str, str, str, str]] = [
    ("public-s3", r"acl\s*=\s*[\"']public-read|public_access_block\s*=\s*false|Principal\s*:\s*\"\*\"",
     "high", "Block public S3 access and bucket policies"),
    ("wildcard-iam", r"(Action|Resource)\s*[:=]\s*[\"']\*[\"']",
     "high", "Scope IAM actions/resources to least privilege"),
    ("imdsv1", r"http_tokens\s*=\s*[\"']optional[\"']|HttpTokens.*optional",
     "high", "Require IMDSv2 (http_tokens = required)"),
    ("privileged-container", r"--privileged\b|privileged\s*:\s*true",
     "high", "Avoid privileged containers; add explicit capabilities"),
    ("floating-image", r"(?:image|FROM)\s+\S+:latest\b",
     "medium", "Pin container image tags or digests"),
    ("debug-exposure", r"0\.0\.0\.0:(9229|5678|8000)\b|--host\s+0\.0\.0\.0",
     "medium", "Bind debug ports to loopback only"),
    ("weak-tls", r"tls_version\s*=\s*TLSv1(_0|_1)?\b|ssl_protocols\s+[^;]*TLSv1(\.1)?\b",
     "high", "Require TLS 1.2+"),
]


def check_dir(project: Path) -> Dict[str, Any]:
    project = Path(project)
    if not project.is_dir():
        raise ValueError(f"Not a directory: {project}")
    findings: List[Dict[str, Any]] = []
    files = [p for p in project.rglob("*")
             if p.is_file() and p.suffix.lower() in {".tf", ".tfvars", ".yml", ".yaml", ".json", ".dockerfile"}
             or p.is_file() and p.name.lower().startswith("dockerfile")]
    for path in sorted(set(files)):
        rel = path.relative_to(project).as_posix()
        for lineno, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            for rule, pattern, severity, mitigation in CHECKS:
                if re.search(pattern, line, re.IGNORECASE):
                    findings.append({"rule": rule, "severity": severity, "file": rel,
                                     "line": lineno, "evidence": line.strip()[:160],
                                     "mitigation": mitigation})
    return {"project": project.name, "files_scanned": len(set(files)),
            "findings": findings, "verdict": "fail" if any(f["severity"] == "high" for f in findings) else "pass"}


def main() -> int:
    ap = argparse.ArgumentParser(description="Static cloud hardening checks")
    ap.add_argument("project", help="Target project directory")
    args = ap.parse_args()
    report = check_dir(Path(args.project))
    print(json.dumps(report, indent=2, ensure_ascii=False)[:40000])
    return 1 if report["verdict"] == "fail" else 0


if __name__ == "__main__":
    raise SystemExit(main())
