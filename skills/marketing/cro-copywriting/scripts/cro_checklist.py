#!/usr/bin/env python3
"""Deterministic CRO copy checklist for a local HTML/Markdown file (stdlib)."""

from __future__ import annotations

import argparse
import html
import json
import re
from pathlib import Path
from typing import Any, Dict, List

CTA_RE = re.compile(r"(?i)\b(get started|sign up|try|install|download|start free|buy now|book a demo)\b")
BANNED_RE = re.compile(r"(?i)\b(powerful|revolutionary|seamless|#1|guaranteed|100%)\b")


def check(text: str) -> Dict[str, Any]:
    findings: List[Dict[str, str]] = []
    plain = html.unescape(re.sub(r"<[^>]+>", " ", text))
    plain = re.sub(r"\s+", " ", plain).strip()
    cta_count = len(CTA_RE.findall(plain))
    if cta_count == 0:
        findings.append({"severity": "high", "rule": "cta-count", "detail": "No clear CTA found"})
    elif cta_count > 3:
        findings.append({"severity": "medium", "rule": "cta-count",
                         "detail": f"{cta_count} CTAs; pick one primary action"})
    m = re.search(r"<h1[^>]*>(.*?)</h1>", text, re.IGNORECASE | re.DOTALL) or re.search(r"^# (.+)$", text, re.MULTILINE)
    headline = re.sub(r"<[^>]+>", "", m.group(1)).strip() if m else ""
    if not headline:
        findings.append({"severity": "high", "rule": "headline", "detail": "Missing H1/headline"})
    elif len(headline) > 60:
        findings.append({"severity": "medium", "rule": "headline-length",
                         "detail": f"Headline {len(headline)} chars (>60)"})
    d = re.search(r'<meta\s+name="description"\s+content="([^"]+)"', text, re.IGNORECASE)
    if d and len(d.group(1)) > 160:
        findings.append({"severity": "low", "rule": "meta-length", "detail": "Meta description >160 chars"})
    if BANNED_RE.search(plain):
        findings.append({"severity": "high", "rule": "unsupported-claim",
                         "detail": "Banned/unsupported marketing claim"})
    return {"findings": findings, "cta_count": cta_count, "headline": headline,
            "verdict": "block" if any(f["severity"] == "high" for f in findings) else "pass"}


def main() -> int:
    ap = argparse.ArgumentParser(description="Deterministic CRO copy checklist")
    ap.add_argument("file", help="HTML or Markdown file")
    args = ap.parse_args()
    report = check(Path(args.file).read_text(encoding="utf-8", errors="replace"))
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 1 if report["verdict"] == "block" else 0


if __name__ == "__main__":
    raise SystemExit(main())
