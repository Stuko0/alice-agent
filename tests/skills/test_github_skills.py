"""Standards checks for the bundled github skills."""

import re
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
GITHUB_SKILLS = REPO_ROOT / "skills" / "github"
SKILL_NAMES = (
    "github-auth", "github-code-review", "github-issues",
    "github-pr-workflow", "github-repo-management", "codebase-inspection",
)
REQUIRED_SECTIONS = (
    "## When to Use", "## Prerequisites", "## How to Run",
    "## Quick Reference", "## Procedure", "## Pitfalls", "## Verification",
)
SHELL_UTILS = ("grep", "cat", "sed", "awk", "find", "curl", "jq")


@pytest.mark.parametrize("name", SKILL_NAMES)
def test_description_and_sections(name):
    text = (GITHUB_SKILLS / name / "SKILL.md").read_text(encoding="utf-8")
    m = re.search(r"^description: (.*)$", text, re.MULTILINE)
    assert m, name
    desc = m.group(1).strip().strip('"')
    assert len(desc) <= 60, (name, len(desc))
    assert desc.endswith("."), name
    assert not any(w in desc.lower() for w in ("powerful", "comprehensive", "seamless", "advanced"))

    positions = [text.index(section) for section in REQUIRED_SECTIONS]
    assert positions == sorted(positions), name
    assert "# " in text
    assert "author: Stuko" in text


@pytest.mark.parametrize("name", SKILL_NAMES)
def test_prose_uses_native_tools_not_shell_pipelines(name):
    text = (GITHUB_SKILLS / name / "SKILL.md").read_text(encoding="utf-8")
    for util in SHELL_UTILS:
        assert not re.search(rf"\b{util}\b", text), (name, util)
    assert "terminal" in text, name
    assert "read_file" in text or "search_files" in text, name


def test_shared_helper_script_exists_and_is_stdlib_only():
    script = GITHUB_SKILLS / "scripts" / "github_cli.py"
    assert script.is_file()
    source = script.read_text(encoding="utf-8")
    for banned in ("requests", "httpx", "aiohttp"):
        assert f"import {banned}" not in source
    assert "def auth_headers()" in source
