#!/usr/bin/env python3
"""Deterministic critique of marketing copy against brand-canon.yaml (stdlib).

Usage:
  python3 skills/marketing/brand-critique/scripts/brand_check.py draft.md [--canon path]
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any, Dict, List

CANON = Path(__file__).resolve().parents[2] / "brand-canon" / "references" / "brand-canon.yaml"
CJK_RE = re.compile(r"[\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af]")


def _parse_simple_yaml(text: str) -> Dict[str, Any]:
    """Parse brand-canon.yaml (PyYAML when available; stdlib fallback)."""
    try:
        import yaml
        parsed = yaml.safe_load(text)
        if isinstance(parsed, dict):
            return parsed
    except Exception:
        pass
    root: Dict[str, Any] = {}
    section: Dict[str, Any] | None = None
    current_list: str | None = None
    for raw in text.splitlines():
        line = raw.rstrip()
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        indent = len(line) - len(line.lstrip())
        content = line.strip()
        if indent == 0 and content.endswith(":"):
            section = {}
            root[content[:-1]] = section
            current_list = None
        elif section is not None and indent == 2:
            if content.startswith("- "):
                if current_list:
                    section.setdefault(current_list, []).append(content[2:].strip().strip('"'))
            elif ":" in content:
                k, v = content.split(":", 1)
                k, v = k.strip(), v.strip().strip('"')
                if v == "":
                    current_list = k
                    section[k] = []
                else:
                    current_list = None
                    section[k] = v
    return root


def critique(text: str, canon: Dict[str, Any]) -> Dict[str, Any]:
    findings: List[Dict[str, Any]] = []
    voice = canon.get("voice") or {}
    banned = voice.get("banned_words") or []
    for word in banned:
        if re.search(rf"\b{re.escape(str(word))}\b", text, re.IGNORECASE):
            findings.append({"severity": "high", "rule": "banned-word",
                             "detail": f"Banned marketing word: {word}"})
    if CJK_RE.search(text):
        findings.append({"severity": "high", "rule": "locale",
                         "detail": "CJK characters in English copy"})
    claims = canon.get("claims") or {}
    for phrase in claims.get("never_claim") or []:
        if str(phrase).lower() in text.lower():
            findings.append({"severity": "critical", "rule": "unsupported-claim",
                             "detail": f"Forbidden claim: {phrase}"})
    if "For Alice" not in text and "Alice Agent" not in text:
        findings.append({"severity": "medium", "rule": "naming",
                         "detail": "Copy does not reference Alice Agent / For Alice"})
    if len(text.strip()) > 4000:
        findings.append({"severity": "low", "rule": "length",
                         "detail": "Draft over 4000 chars; consider tightening"})
    verdict = "block" if any(f["severity"] in {"critical", "high"} for f in findings) else "pass"
    return {"verdict": verdict, "findings": findings, "chars": len(text)}


def main() -> int:
    ap = argparse.ArgumentParser(description="Critique marketing copy against brand canon")
    ap.add_argument("draft", help="Path to marketing copy")
    ap.add_argument("--canon", default=str(CANON), help="Path to brand-canon.yaml")
    args = ap.parse_args()
    canon = _parse_simple_yaml(Path(args.canon).read_text(encoding="utf-8"))
    report = critique(Path(args.draft).read_text(encoding="utf-8"), canon)
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 1 if report["verdict"] == "block" else 0


if __name__ == "__main__":
    raise SystemExit(main())
