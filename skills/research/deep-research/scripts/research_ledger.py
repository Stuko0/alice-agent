#!/usr/bin/env python3
"""Deterministic evidence ledger for deep research (stdlib only, offline).

Binds every claim to a real source URL, tracks confidence and contradictions,
and renders a cited brief. No network calls and no model invocation.

Usage:
  python3 research_ledger.py init --topic "agent-memory"
  python3 research_ledger.py add --topic "agent-memory" --claim "X" \
      --source https://example.org/paper --confidence high
  python3 research_ledger.py validate --topic "agent-memory"
  python3 research_ledger.py brief --topic "agent-memory" --out brief.md
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List
from urllib.parse import urlparse

REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT))
from alice_constants import get_alice_home  # noqa: E402

CONFIDENCE = ("high", "medium", "low")
SLUG_RE = re.compile(r"[^a-z0-9]+")


def ledger_dir(explicit: str | None = None) -> Path:
    return Path(explicit) if explicit else get_alice_home() / "research"


def _path(topic: str, explicit: str | None = None) -> Path:
    slug = SLUG_RE.sub("-", topic.strip().lower()).strip("-")[:64] or "untitled"
    return ledger_dir(explicit) / f"{slug}.json"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _load(path: Path) -> Dict[str, Any]:
    if not path.is_file():
        return {"topic": path.stem, "created_at": _now(), "claims": []}
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("claims"), list):
        raise ValueError(f"Malformed ledger: {path}")
    return data


def _save(path: Path, data: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def init(topic: str, explicit: str | None = None) -> Dict[str, Any]:
    path = _path(topic, explicit)
    data = _load(path)
    data.setdefault("topic", topic)
    _save(path, data)
    return {"path": str(path), "topic": data["topic"], "claims": len(data["claims"])}


def add(topic: str, claim: str, source: str, *, confidence: str = "medium",
        contradicts: str = "", note: str = "", explicit: str | None = None) -> Dict[str, Any]:
    if confidence not in CONFIDENCE:
        raise ValueError(f"confidence must be one of {CONFIDENCE}")
    parsed = urlparse(source.strip())
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError("source must be an http(s) URL with a host")
    path = _path(topic, explicit)
    data = _load(path)
    data["topic"] = topic
    for existing in data["claims"]:
        if existing["claim"].casefold() == claim.strip().casefold() and existing["source"] == source.strip():
            return {"id": existing["id"], "duplicate": True, "path": str(path)}
    cid = f"C-{len(data['claims']) + 1:02d}"
    entry = {
        "id": cid,
        "claim": claim.strip(),
        "source": source.strip(),
        "accessed_at": _now(),
        "confidence": confidence,
        "contradicts": contradicts.strip(),
        "note": note.strip(),
    }
    data["claims"].append(entry)
    _save(path, data)
    return {"id": cid, "duplicate": False, "path": str(path), "claim": entry}


def validate(topic: str, explicit: str | None = None) -> Dict[str, Any]:
    path = _path(topic, explicit)
    data = _load(path)
    claims: List[Dict[str, Any]] = data["claims"]
    ids = {c["id"] for c in claims}
    issues: List[Dict[str, str]] = []
    conflicts: List[Dict[str, str]] = []
    sources: Dict[str, List[str]] = {}
    for c in claims:
        source = str(c.get("source") or "")
        parsed = urlparse(source)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            issues.append({"id": c["id"], "rule": "invalid-source", "detail": "Claim needs an http(s) URL"})
        if c.get("confidence") not in CONFIDENCE:
            issues.append({"id": c["id"], "rule": "invalid-confidence", "detail": "Confidence out of range"})
        if c.get("confidence") == "low" and not c.get("note"):
            issues.append({"id": c["id"], "rule": "low-confidence-unnoted", "detail": "Low-confidence claim needs a note"})
        ref = str(c.get("contradicts") or "").strip()
        if ref:
            if ref not in ids:
                issues.append({"id": c["id"], "rule": "dangling-contradiction", "detail": f"Unknown claim id {ref}"})
            else:
                conflicts.append({"claim": c["id"], "contradicts": ref})
        sources.setdefault(source, []).append(c["id"])
    verdict = "pass" if not issues else "fix"
    return {"topic": data.get("topic", topic), "claims": len(claims),
            "sources": len(sources), "issues": issues, "conflicts": conflicts,
            "verdict": verdict}


def to_brief(report: Dict[str, Any], topic: str, explicit: str | None = None) -> str:
    data = _load(_path(topic, explicit))
    claims = data["claims"]
    by_id = {c["id"]: c for c in claims}
    lines = [f"# Research brief — {data.get('topic', topic)}", "",
             "Every claim below is bound to a cited source. Generated offline from the evidence ledger.",
             "", "## Claims & evidence", ""]
    for c in claims:
        lines.append(f"- **{c['id']}** ({c.get('confidence', 'unknown')}): {c['claim']} "
                     f"— [source]({c.get('source', '')}) · accessed {c.get('accessed_at', 'unknown')}"
                     + (f" · note: {c['note']}" if c.get("note") else ""))
    lines += ["", "## Conflicting evidence", ""]
    if report["conflicts"]:
        for pair in report["conflicts"]:
            a, b = by_id[pair["claim"]], by_id[pair["contradicts"]]
            lines.append(f"- {a['id']} contradicts {b['id']}: \"{a['claim']}\" vs \"{b['claim']}\"")
    else:
        lines.append("- None recorded. Verify whether disagreement was actively looked for.")
    lines += ["", "## Needs verification", ""]
    if report["issues"]:
        for issue in report["issues"]:
            lines.append(f"- {issue['id']}: {issue['detail']} ({issue['rule']})")
    else:
        lines.append("- No structural issues.")
    lines += ["", "## Sources", ""]
    for src in sorted({c.get("source", "") for c in claims if c.get("source")}):
        lines.append(f"- {src}")
    return "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(description="Offline deep-research evidence ledger")
    sub = ap.add_subparsers(dest="command", required=True)
    for cmd in ("init", "add", "validate", "brief"):
        p = sub.add_parser(cmd)
        p.add_argument("--topic", required=True)
        p.add_argument("--dir", default=None, help="Override ledger directory (default $ALICE_HOME/research)")
        if cmd == "add":
            p.add_argument("--claim", required=True)
            p.add_argument("--source", required=True)
            p.add_argument("--confidence", default="medium", choices=CONFIDENCE)
            p.add_argument("--contradicts", default="")
            p.add_argument("--note", default="")
        if cmd == "brief":
            p.add_argument("--out", default=None)
    args = ap.parse_args()
    if args.command == "init":
        print(json.dumps(init(args.topic, args.dir), indent=2))
        return 0
    if args.command == "add":
        try:
            print(json.dumps(add(args.topic, args.claim, args.source, confidence=args.confidence,
                                 contradicts=args.contradicts, note=args.note, explicit=args.dir),
                             indent=2))
        except ValueError as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 1
        return 0
    report = validate(args.topic, args.dir)
    if args.command == "brief":
        text = to_brief(report, args.topic, args.dir)
        if args.out:
            Path(args.out).write_text(text, encoding="utf-8")
        print(text, end="")
    else:
        print(json.dumps(report, indent=2))
    return 1 if report["verdict"] == "fix" else 0


if __name__ == "__main__":
    raise SystemExit(main())
