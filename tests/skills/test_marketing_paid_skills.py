"""Standards and offline tests for ad-hygiene and creative-brief skills."""

import importlib.util
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
MARKETING = ROOT / "skills" / "marketing"
SCRIPT = MARKETING / "ad-hygiene" / "scripts" / "ad_budget_check.py"
SECTIONS = ("## When to Use", "## Prerequisites", "## How to Run",
            "## Quick Reference", "## Procedure", "## Pitfalls", "## Verification")


@pytest.mark.parametrize("name", ["ad-hygiene", "creative-brief"])
def test_skill_standards(name):
    text = (MARKETING / name / "SKILL.md").read_text(encoding="utf-8")
    m = re.search(r"^description: (.*)$", text, re.MULTILINE)
    assert m and len(m.group(1).strip().strip('"')) <= 60 and m.group(1).strip().strip('"').endswith(".")
    assert "author: Stuko" in text
    for section in SECTIONS:
        assert section in text


def test_ad_budget_checker():
    spec = importlib.util.spec_from_file_location("ad_budget_test", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    import tempfile

    with tempfile.TemporaryDirectory() as td:
        csv_path = Path(td) / "campaigns.csv"
        csv_path.write_text(
            "campaign,platform,spend,budget,conversions,impressions,status\n"
            "Launch,google,120,100,4,1000,active\n"
            "Prospecting,meta,50,100,0,2000,active\n"
            "Old,linkedin,20,100,1,500,paused\n",
            encoding="utf-8",
        )
        report = mod.analyze_csv(csv_path)
    rules = {f["rule"] for f in report["findings"]}
    assert {"overspend", "zero-conversions", "inactive-with-spend"}.issubset(rules)
    assert report["mode"].startswith("read-only")
    assert report["platform_cpa"]["google"] == 30.0


def test_creative_brief_template_exists():
    assert (MARKETING / "creative-brief" / "templates" / "creative-brief.md").is_file()
