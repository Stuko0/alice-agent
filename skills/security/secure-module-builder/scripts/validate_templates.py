#!/usr/bin/env python3
"""Validate security module templates compile and meet basic invariants."""

from __future__ import annotations

import ast
import json
import sys
from pathlib import Path

TEMPLATES = Path(__file__).resolve().parents[1] / "templates"
REQUIRED_SYMBOLS = {
    "ssrf_guard.py": ("validate_url", "SSRFBlocked"),
    "auth_rbac.py": ("Principal", "make_policy", "require_permission"),
    "audit_log.py": ("AuditLog",),
    "secrets.py": ("require_secret", "MissingSecret"),
    "rate_limit.py": ("TokenBucket",),
}


def validate() -> dict:
    issues = []
    for name, symbols in REQUIRED_SYMBOLS.items():
        path = TEMPLATES / name
        if not path.is_file():
            issues.append(f"missing template: {name}")
            continue
        source = path.read_text(encoding="utf-8")
        try:
            tree = ast.parse(source)
        except SyntaxError as exc:
            issues.append(f"{name}: syntax error {exc}")
            continue
        defined = {n.name for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.ClassDef))}
        for sym in symbols:
            if sym not in defined:
                issues.append(f"{name}: missing symbol {sym}")
        if "subprocess" in source or "eval(" in source or "exec(" in source:
            issues.append(f"{name}: unexpected dynamic execution")
    return {"valid": not issues, "templates": sorted(REQUIRED_SYMBOLS), "issues": issues}


if __name__ == "__main__":
    result = validate()
    print(json.dumps(result, indent=2))
    raise SystemExit(0 if result["valid"] else 1)
