"""Standards and offline tests for brand-canon and brand-critique skills."""

import importlib.util
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MARKETING = ROOT / "skills" / "marketing"
SCRIPT = MARKETING / "brand-critique" / "scripts" / "brand_check.py"
CANON = MARKETING / "brand-canon" / "references" / "brand-canon.yaml"


def _load():
    spec = importlib.util.spec_from_file_location("brand_check_test", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_skill_standards():
    for name in ("brand-canon", "brand-critique"):
        text = (MARKETING / name / "SKILL.md").read_text(encoding="utf-8")
        m = re.search(r"^description: (.*)$", text, re.MULTILINE)
        assert m and len(m.group(1).strip().strip('"')) <= 60 and m.group(1).strip().strip('"').endswith(".")
        for section in ("## When to Use", "## Prerequisites", "## How to Run",
                        "## Quick Reference", "## Procedure", "## Pitfalls", "## Verification"):
            assert section in text
        assert "author: Stuko" in text


def test_canon_parses_and_good_copy_passes():
    mod = _load()
    canon = mod._parse_simple_yaml(CANON.read_text(encoding="utf-8"))
    assert canon["product"]["byline"] == "For Alice"
    assert "powerful" in canon["voice"]["banned_words"]
    report = mod.critique("Alice Agent — For Alice. A clear personal AI agent for technical builders.", canon)
    assert report["verdict"] == "pass"


def test_bad_copy_is_blocked():
    mod = _load()
    canon = mod._parse_simple_yaml(CANON.read_text(encoding="utf-8"))
    bad = "A powerful, revolutionary agent with 100% accuracy. 中文 For Alice"
    report = mod.critique(bad, canon)
    assert report["verdict"] == "block"
    rules = {f["rule"] for f in report["findings"]}
    assert {"banned-word", "locale", "unsupported-claim"}.issubset(rules)


def test_marketing_toolset_is_configurable_and_opt_in():
    from toolsets import TOOLSETS
    from alice_cli.tools_config import CONFIGURABLE_TOOLSETS, _DEFAULT_OFF_TOOLSETS

    assert "marketing" in TOOLSETS and "mobile" in TOOLSETS
    assert "web_search" in TOOLSETS["marketing"]["tools"]
    assert "marketing" in {k for k, _, _ in CONFIGURABLE_TOOLSETS}
    assert "marketing" in _DEFAULT_OFF_TOOLSETS
