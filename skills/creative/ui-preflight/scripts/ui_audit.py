#!/usr/bin/env python3
"""Deterministic pre-ship UI/accessibility/motion audit (stdlib only).

Checks HTML/CSS/JSX artifacts for high-signal defects: missing image alt,
unlabelled inputs/icon controls, `transition: all`, absent
prefers-reduced-motion when animations exist, viewport/lang, heading skips,
focus styles and inline hex contrast below WCAG AA.

This is a review aid, not a security or accessibility certification.

Usage:
  python3 skills/creative/ui-preflight/scripts/ui_audit.py page.html styles.css
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List

TEXT_EXT = {".html", ".htm", ".css", ".jsx", ".tsx"}
TAG_RE = re.compile(r"<([a-zA-Z][\w-]*)([^>]*)>", re.DOTALL)
ATTR_RE = re.compile(r"([\w:-]+)\s*=\s*([\"'])(.*?)\2", re.DOTALL)
HEX_RE = re.compile(r"#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})\b")
MOTION_RE = re.compile(r"(@keyframes\b|\btransition\s*:|\banimation\s*:)", re.IGNORECASE)


def _rel(path: Path, root: Path | None) -> str:
    try:
        return path.relative_to(root).as_posix() if root else path.name
    except ValueError:
        return str(path)


def _attrs(raw: str) -> Dict[str, str]:
    return {k.lower(): v for k, _, v in ATTR_RE.findall(raw)}


def _lum(hex_color: str) -> float:
    h = hex_color.lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    channels = [int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4)]
    linear = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def _contrast(a: str, b: str) -> float:
    la, lb = _lum(a), _lum(b)
    return (max(la, lb) + 0.05) / (min(la, lb) + 0.05)


def audit_paths(paths: List[Path]) -> Dict[str, Any]:
    files: List[tuple[Path, str]] = []
    for p in paths:
        if p.is_dir():
            for child in sorted(p.rglob("*")):
                if child.is_file() and child.suffix.lower() in TEXT_EXT:
                    files.append((child, child.read_text(encoding="utf-8", errors="replace")))
        elif p.is_file():
            files.append((p, p.read_text(encoding="utf-8", errors="replace")))
        else:
            raise FileNotFoundError(str(p))
    root = paths[0] if len(paths) == 1 and paths[0].is_dir() else None
    findings: List[Dict[str, Any]] = []

    def add(rule: str, severity: str, path: Path, line: int, detail: str) -> None:
        findings.append({"rule": rule, "severity": severity,
                         "file": _rel(path, root), "line": line, "detail": detail})

    all_text = "\n".join(text for _, text in files)
    has_motion = bool(MOTION_RE.search(all_text))
    has_reduced_motion = "prefers-reduced-motion" in all_text
    has_focus = bool(re.search(r":focus(-visible)?\b", all_text))
    label_fors = set(re.findall(r"<label[^>]*\bfor=[\"']([^\"']+)[\"']", all_text, re.IGNORECASE))

    for path, text in files:
        lower = path.suffix.lower()
        lines = text.splitlines()
        html_like = lower in {".html", ".htm", ".jsx", ".tsx"}

        if html_like and "<html" in text.lower() and not re.search(r"<html[^>]*\blang=", text, re.IGNORECASE):
            add("lang", "low", path, 1, "Root <html> missing lang attribute")
        if html_like and lower in {".html", ".htm"} and not re.search(r'name=["\']viewport["\']', text, re.IGNORECASE):
            add("viewport", "medium", path, 1, "Missing viewport meta tag")

        headings: List[tuple[int, int]] = []
        for lineno, line in enumerate(lines, 1):
            if re.search(r"transition\s*:\s*all\b", line, re.IGNORECASE):
                add("transition-all", "medium", path, lineno,
                    "Avoid `transition: all`; enumerate animated properties")
            if lower == ".css":
                m = re.search(r"\bcolor\s*:\s*(#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6}))", line)
                bg = re.search(r"\bbackground(?:-color)?\s*:\s*(#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6}))", line)
                if m and bg and _contrast(m.group(1), bg.group(1)) < 4.5:
                    add("contrast", "medium", path, lineno,
                        f"Inline color/bg contrast {_contrast(m.group(1), bg.group(1)):.2f}:1 < 4.5:1")

        if html_like:
            for match in TAG_RE.finditer(text):
                tag = match.group(1).lower()
                attrs = _attrs(match.group(2))
                lineno = text.count("\n", 0, match.start()) + 1
                if tag == "img" and "alt" not in attrs:
                    add("img-alt", "high", path, lineno, "<img> missing alt attribute")
                if tag in {"input", "textarea", "select"} and attrs.get("type", "").lower() not in {"hidden", "submit", "button", "reset"}:
                    labelled = ("aria-label" in attrs or "aria-labelledby" in attrs
                                or ("id" in attrs and attrs["id"] in label_fors))
                    if not labelled:
                        add("input-label", "high", path, lineno, f"<{tag}> has no accessible label")
                if tag in {"button", "a"}:
                    has_visible = bool(re.sub(r"<[^>]+>", "", match.group(0)).strip())
                    has_name = any(k in attrs for k in ("aria-label", "aria-labelledby", "title"))
                    if not has_visible and not has_name:
                        add("control-name", "high", path, lineno,
                            f"<{tag}> has no accessible name")
                hm = re.match(r"^h([1-6])$", tag)
                if hm:
                    headings.append((int(hm.group(1)), lineno))
            prev = 0
            for level, lineno in headings:
                if prev and level > prev + 1:
                    add("heading-order", "medium", path, lineno,
                        f"Heading jumps from h{prev} to h{level}")
                prev = level

    if has_motion and not has_reduced_motion:
        add("reduced-motion", "medium", files[0][0] if files else Path("."), 1,
            "Motion declared without prefers-reduced-motion guard")
    if has_motion and not has_focus:
        add("focus-visible", "low", files[0][0] if files else Path("."), 1,
            "Interactive styles without :focus-visible / :focus rule")

    verdict = "fix" if any(f["severity"] in {"high", "medium"} for f in findings) else "pass"
    return {"verdict": verdict, "files_scanned": len(files), "findings": findings,
            "mode": "deterministic review aid (not a certification)"}


def main() -> int:
    ap = argparse.ArgumentParser(description="Pre-ship UI/accessibility/motion audit")
    ap.add_argument("paths", nargs="+", help="HTML/CSS/JSX files or directories")
    args = ap.parse_args()
    report = audit_paths([Path(p) for p in args.paths])
    print(json.dumps(report, indent=2, ensure_ascii=False)[:40000])
    return 1 if report["verdict"] == "fix" else 0


if __name__ == "__main__":
    raise SystemExit(main())
