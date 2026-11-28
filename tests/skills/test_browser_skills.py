"""Standards checks for the browser skills (browser, website-clone)."""

import re
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SKILLS = {
    "browser": REPO_ROOT / "skills/software-development/browser/SKILL.md",
    "website-clone": REPO_ROOT / "skills/software-development/website-clone/SKILL.md",
}

REQUIRED_SECTIONS = ("## When to Use", "## Prerequisites", "## Procedure", "## Pitfalls", "## Verification")


def _read(name: str) -> str:
    path = SKILLS[name]
    assert path.is_file(), f"missing {path}"
    return path.read_text(encoding="utf-8")


@pytest.mark.parametrize("name", sorted(SKILLS))
def test_description_is_short_and_ends_with_a_period(name):
    text = _read(name)
    match = re.search(r"^description: (.*)$", text, re.MULTILINE)
    assert match, "missing description"
    description = match.group(1).strip().strip('"')

    assert len(description) <= 60, f"{len(description)} chars: {description!r}"
    assert description.endswith("."), description
    # No marketing filler in a listing line.
    for banned in ("powerful", "comprehensive", "seamless", "advanced", "revolutionary"):
        assert banned not in description.lower(), banned


@pytest.mark.parametrize("name", sorted(SKILLS))
def test_frontmatter_declares_the_browser_toolset(name):
    text = _read(name)

    assert re.search(r"^name: " + re.escape(name) + r"$", text, re.MULTILINE)
    assert "toolsets: [browser]" in text, "preloading must enable the browser toolset"
    assert re.search(r"^platforms: \[", text, re.MULTILINE), "platforms must be declared"


@pytest.mark.parametrize("name", sorted(SKILLS))
def test_required_sections_are_present(name):
    text = _read(name)

    for section in REQUIRED_SECTIONS:
        assert section in text, f"missing section {section!r}"


@pytest.mark.parametrize("name", sorted(SKILLS))
def test_referenced_browser_tools_exist(name):
    """Every `browser_*` name in backticks must be a real registered tool."""
    from tools.registry import registry
    import tools.browser_actions  # noqa: F401  (registers the new tools)
    import tools.browser_tool  # noqa: F401
    import tools.browser_cdp_tool  # noqa: F401
    import tools.browser_dialog_tool  # noqa: F401

    text = _read(name)
    referenced = set(re.findall(r"`(browser_[a-z_]+)`", text))
    assert referenced, "skill does not reference any browser tool"

    for tool in sorted(referenced):
        assert registry.get_entry(tool) is not None, f"unknown tool in skill: {tool}"


def test_skills_live_under_a_category_directory():
    """Bundled skills are shipped as skills/<category>/<name>/SKILL.md."""
    for name, path in SKILLS.items():
        rel = path.relative_to(REPO_ROOT / "skills").parts
        assert len(rel) == 3, rel
        assert rel[1] == name


def test_loader_parses_frontmatter():
    from agent.skill_utils import parse_frontmatter

    for name in SKILLS:
        frontmatter, body = parse_frontmatter(_read(name))
        assert frontmatter.get("name") == name
        assert body.strip().startswith("#")
