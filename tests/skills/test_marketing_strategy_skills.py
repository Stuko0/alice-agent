"""Standards and offline tests for marketing strategy skills."""

import importlib.util
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
MARKETING = ROOT / "skills" / "marketing"
STRATEGY = ("product-positioning", "launch-plan", "competitive-battlecard",
            "cro-copywriting", "social-listening")
SECTIONS = ("## When to Use", "## Prerequisites", "## How to Run",
            "## Quick Reference", "## Procedure", "## Pitfalls", "## Verification")


@pytest.mark.parametrize("name", STRATEGY)
def test_strategy_skill_standards(name):
    text = (MARKETING / name / "SKILL.md").read_text(encoding="utf-8")
    m = re.search(r"^description: (.*)$", text, re.MULTILINE)
    assert m, name
    desc = m.group(1).strip().strip('"')
    assert len(desc) <= 60, (name, len(desc))
    assert desc.endswith("."), name
    assert "author: Stuko" in text
    positions = [text.index(s) for s in SECTIONS]
    assert positions == sorted(positions), name


@pytest.mark.parametrize("name,template", [
    ("product-positioning", "templates/positioning.md"),
    ("launch-plan", "templates/launch-plan.md"),
    ("competitive-battlecard", "templates/battlecard.md"),
])
def test_templates_exist(name, template):
    assert (MARKETING / name / template).is_file()


def test_cro_checklist():
    script = MARKETING / "cro-copywriting" / "scripts" / "cro_checklist.py"
    spec = importlib.util.spec_from_file_location("cro_checklist_test", script)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    good = '<html><head><meta name="description" content="Clear agent description."></head><body><h1>Alice Agent — For Alice</h1><p>Run it in your terminal.</p><a>Get started</a></body></html>'
    assert mod.check(good)["verdict"] == "pass"
    bad = '<html><body><h1>A powerful, revolutionary, #1 product that does everything seamlessly</h1></body></html>'
    report = mod.check(bad)
    assert report["verdict"] == "block"
    rules = {f["rule"] for f in report["findings"]}
    assert {"cta-count", "headline-length", "unsupported-claim"}.issubset(rules)
