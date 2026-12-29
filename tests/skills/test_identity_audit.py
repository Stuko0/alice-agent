"""Standards and offline tests for identity-audit skill."""

import importlib.util
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SKILL = ROOT / "skills" / "security" / "identity-audit"
SCRIPT = SKILL / "scripts" / "identity_audit.py"


def _load():
    spec = importlib.util.spec_from_file_location("identity_audit_test", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_skill_standards():
    text = (SKILL / "SKILL.md").read_text(encoding="utf-8")
    m = re.search(r"^description: (.*)$", text, re.MULTILINE)
    assert m and len(m.group(1).strip().strip('"')) <= 60 and m.group(1).strip().strip('"').endswith(".")
    for section in ("## When to Use", "## Prerequisites", "## How to Run",
                    "## Quick Reference", "## Procedure", "## Pitfalls", "## Verification"):
        assert section in text


def test_audit_reports_names_only_and_flags_broad_permissions(tmp_path):
    mod = _load()
    (tmp_path / ".env").write_text(
        "OPENROUTER_API_KEY=sk-SUPER-SECRET-VALUE\n"
        "GATEWAY_ALLOW_ALL_USERS=true\n"
        "ALICE_CUSTOM_FEATURE=1\n",
        encoding="utf-8",
    )
    (tmp_path / "config.yaml").write_text(
        "gateway:\n  allowed_users:\n    - alice\n",
        encoding="utf-8",
    )
    (tmp_path / "google_token.json").write_text("{}", encoding="utf-8")
    report = mod.audit(tmp_path)
    assert report["secret_values_included"] is False
    assert "sk-SUPER-SECRET-VALUE" not in json.dumps(report)
    names = {k["name"] for k in report["env_keys"]}
    assert names == {"OPENROUTER_API_KEY", "GATEWAY_ALLOW_ALL_USERS", "ALICE_CUSTOM_FEATURE"}
    types = {f["type"] for f in report["findings"]}
    assert {"allow-all-flag", "non-secret-alice-env"}.issubset(types)
    assert report["gateway_allowlist_sizes"]["allowed_users"] == 1
