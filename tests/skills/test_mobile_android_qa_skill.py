"""Standards checks for the android-qa skill."""

import re
from pathlib import Path

SKILL = Path(__file__).resolve().parents[2] / "skills" / "mobile" / "android-qa" / "SKILL.md"
REQUIRED_SECTIONS = (
    "## When to Use", "## Prerequisites", "## How to Run",
    "## Quick Reference", "## Procedure", "## Pitfalls", "## Verification",
)


def test_frontmatter_standards():
    text = SKILL.read_text(encoding="utf-8")
    m = re.search(r"^description: (.*)$", text, re.MULTILINE)
    assert m
    desc = m.group(1).strip().strip('"')
    assert len(desc) <= 60, len(desc)
    assert desc.endswith(".")
    assert not any(w in desc.lower() for w in ("powerful", "comprehensive", "seamless", "advanced"))
    assert "platforms: [linux, macos, windows]" in text
    assert "author:" in text


def test_sections_and_native_tools():
    text = SKILL.read_text(encoding="utf-8")
    for section in REQUIRED_SECTIONS:
        assert section in text, section
    for tool in ("mobile_devices", "mobile_screenshot", "vision_analyze",
                 "mobile_tap", "mobile_ui_dump", "mobile_logcat"):
        assert tool in text, tool
    # Modern skill prose should not tell the model to use shell utilities.
    for forbidden in ("grep", "cat", "sed", "awk", "find"):
        assert not re.search(rf"\b{re.escape(forbidden)}\b", text), forbidden
