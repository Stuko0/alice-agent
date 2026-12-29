"""Standards and offline tests for secure-module-builder templates."""

import importlib.util
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SKILL = ROOT / "skills" / "security" / "secure-module-builder"
TEMPLATES = SKILL / "templates"


def _load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def test_skill_standards():
    text = (SKILL / "SKILL.md").read_text(encoding="utf-8")
    m = re.search(r"^description: (.*)$", text, re.MULTILINE)
    assert m and len(m.group(1).strip().strip('"')) <= 60 and m.group(1).strip().strip('"').endswith(".")
    for section in ("## When to Use", "## Prerequisites", "## How to Run",
                    "## Quick Reference", "## Procedure", "## Pitfalls", "## Verification"):
        assert section in text


def test_templates_validate():
    mod = _load(SKILL / "scripts" / "validate_templates.py", "validate_templates_test")
    assert mod.validate() == {
        "valid": True,
        "templates": ["audit_log.py", "auth_rbac.py", "rate_limit.py", "secrets.py", "ssrf_guard.py"],
        "issues": [],
    }


def test_rbac_audit_and_rate_limit_behavior(tmp_path):
    rbac = _load(TEMPLATES / "auth_rbac.py", "tpl_rbac")
    policy = rbac.make_policy({"viewer": ["read"], "admin": ["read", "write"]})
    assert policy(rbac.Principal("u1", frozenset({"viewer"})), "read") is True
    assert policy(rbac.Principal("u1", frozenset({"viewer"})), "write") is False

    audit = _load(TEMPLATES / "audit_log.py", "tpl_audit")
    log = audit.AuditLog(tmp_path / "audit.jsonl")
    r1 = log.append("u1", "login")
    r2 = log.append("u1", "read", resource="doc")
    assert r2["prev_hash"] == r1["chain_hash"]

    rl = _load(TEMPLATES / "rate_limit.py", "tpl_rl")
    bucket = rl.TokenBucket(rate_per_sec=1.0, capacity=1)
    assert bucket.allow("k", now=0.0) is True
    assert bucket.allow("k", now=0.1) is False
    assert bucket.allow("k", now=2.0) is True
