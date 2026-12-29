#!/usr/bin/env python3
"""Generate a STRIDE threat model skeleton for a target project (stdlib only).

Reads filenames and dependency manifests (never secret values) to identify
trust boundaries and produces Markdown + JSON threats/mitigations.

Usage:
  python3 skills/security/threat-model-project/scripts/threat_model.py <project_dir> [--out report.md]
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any, Dict, List

STRIDE = ("Spoofing", "Tampering", "Repudiation", "Information disclosure",
          "Denial of service", "Elevation of privilege")

SIGNALS = [
    (r"(?i)(auth|login|oauth|jwt|session|token)", "Authentication surface", "Spoofing"),
    (r"(?i)(upload|file|path|download)", "File/input handling", "Tampering"),
    (r"(?i)(log|audit|event)", "Audit logging", "Repudiation"),
    (r"(?i)(\.env|secret|credential|config)", "Secret/configuration store", "Information disclosure"),
    (r"(?i)(api|endpoint|webhook|route|http)", "Network entrypoint", "Denial of service"),
    (r"(?i)(admin|role|permission|rbac|sudo)", "Privilege boundary", "Elevation of privilege"),
]


def analyze(project: Path) -> Dict[str, Any]:
    project = Path(project)
    if not project.is_dir():
        raise ValueError(f"Not a directory: {project}")
    files = [p.relative_to(project).as_posix() for p in project.rglob("*")
             if p.is_file() and not any(part in {".git", "node_modules", "__pycache__", ".venv", "venv"}
                                        for part in p.parts)]
    surfaces: Dict[str, List[str]] = {}
    for sig, label, _threat in SIGNALS:
        hits = [f for f in files if re.search(sig, f)]
        if hits:
            surfaces[label] = hits[:12]
    threats: List[Dict[str, str]] = []
    for label, hits in surfaces.items():
        category = next(t for sig, lbl, t in SIGNALS if lbl == label)
        threats.append({
            "id": f"T-{len(threats) + 1:02d}",
            "stride": category,
            "surface": label,
            "evidence": ", ".join(hits[:3]),
            "mitigation": _mitigation(category),
        })
    return {"project": project.name, "files_scanned": len(files),
            "surfaces": surfaces, "threats": threats, "stride_categories": list(STRIDE)}


def _mitigation(category: str) -> str:
    return {
        "Spoofing": "Verify identity with signed tokens/OAuth; enforce MFA and short-lived credentials.",
        "Tampering": "Validate and canonicalize all inputs; enforce integrity checks and path allowlists.",
        "Repudiation": "Emit tamper-evident audit logs with actor, timestamp and action.",
        "Information disclosure": "Keep secrets in .env/KMS; redact logs; enforce least privilege.",
        "Denial of service": "Add rate limits, timeouts, bounded payloads and circuit breakers.",
        "Elevation of privilege": "Default-deny RBAC; separate admin actions with explicit approval.",
    }.get(category, "Apply least privilege and defense in depth.")


def to_markdown(report: Dict[str, Any]) -> str:
    lines = [f"# Threat model — {report['project']}", "",
             f"Files scanned: {report['files_scanned']}", "",
             "| ID | STRIDE | Surface | Evidence | Mitigation |",
             "|---|---|---|---|---|"]
    for t in report["threats"]:
        lines.append(f"| {t['id']} | {t['stride']} | {t['surface']} | {t['evidence']} | {t['mitigation']} |")
    lines += ["", "## Verification", "",
              "- Confirm each trust boundary with the project owner.",
              "- Implement the mitigations as reviewable code (see secure-module-builder).",
              "- Validate with secure-diff-review and detection-engineering."]
    return "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(description="STRIDE threat model skeleton")
    ap.add_argument("project", help="Target project directory")
    ap.add_argument("--out", help="Write Markdown report to this path")
    args = ap.parse_args()
    report = analyze(Path(args.project))
    md = to_markdown(report)
    if args.out:
        Path(args.out).write_text(md, encoding="utf-8")
    print(json.dumps(report, indent=2, ensure_ascii=False)[:40000])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
