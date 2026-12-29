"""Standards and offline tests for secure-diff-review skill."""

import importlib.util
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SKILL = ROOT / "skills" / "security" / "secure-diff-review"
SCRIPT = SKILL / "scripts" / "security_checks.py"


def _load():
    spec = importlib.util.spec_from_file_location("security_checks_test", SCRIPT)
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


def test_diff_checks_detect_secrets_pins_and_boundaries():
    mod = _load()
    diff = (
        "+++ b/tools/approval.py\n"
        "+API_KEY = 'sk-AAAAAAAAAAAAAAAAAAAAAAAA'\n"
        "+if eval(user_input): pass\n"
        "+++ b/.github/workflows/ci.yml\n"
        "+uses: actions/checkout@main\n"
        "+++ b/docs/readme.md\n"
        "+hello world\n"
    )
    report = mod.check_files(mod.parse_diff(diff))
    assert report["verdict"] == "escalate"
    assert "tools/approval.py" in report["boundary_files"]
    rules = {f["rule"] for f in report["findings"]}
    assert {"secret", "unsafe-exec", "unpinned-dep"}.issubset(rules)
    assert report["files_scanned"] == 3


def test_clean_diff_passes():
    mod = _load()
    diff = "+++ b/docs/guide.md\n+Add a section on threat modeling.\n"
    report = mod.check_files(mod.parse_diff(diff))
    assert report["verdict"] == "pass"
    assert report["findings"] == []
