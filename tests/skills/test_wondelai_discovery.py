"""Standards and wiring for the Wondel.ai discovery skill and code-quality preset."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SKILL = ROOT / "skills" / "maintenance" / "wondelai-discovery" / "SKILL.md"
SECTIONS = ("## When to Use", "## Prerequisites", "## How to Run",
            "## Quick Reference", "## Procedure", "## Pitfalls", "## Verification")


def test_discovery_skill_standards():
    text = SKILL.read_text(encoding="utf-8")
    m = re.search(r"^description: (.*)$", text, re.MULTILINE)
    assert m and len(m.group(1).strip().strip('"')) <= 60 and m.group(1).strip().strip('"').endswith(".")
    assert "author: Stuko" in text
    positions = [text.index(s) for s in SECTIONS]
    assert positions == sorted(positions)
    assert "wondelai/skills" in text


def test_code_quality_preset_references_real_skills_and_toolsets():
    from alice_cli.presets import _valid_toolsets, load_presets

    bundled = {p.parent.name for p in (ROOT / "skills").rglob("SKILL.md")}
    optional = {p.parent.name for p in (ROOT / "optional-skills").rglob("SKILL.md")}
    preset = load_presets()["code-quality"]
    assert set(preset.skills).issubset(bundled | optional)
    assert set(preset.toolsets).issubset(_valid_toolsets())
    assert "clean-code" in preset.skills and "wondelai-discovery" in preset.skills
