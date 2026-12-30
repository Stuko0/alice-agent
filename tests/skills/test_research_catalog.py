"""HARDLINE frontmatter and pinned research MCP manifest invariants."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SECTIONS = ("## When to Use", "## Prerequisites", "## How to Run",
            "## Quick Reference", "## Procedure", "## Pitfalls", "## Verification")


def _frontmatter(text: str) -> dict:
    m = re.match(r"^---\n(.*?)\n---", text, re.DOTALL)
    assert m
    return {
        k.strip(): v.strip().strip('"')
        for line in m.group(1).splitlines()
        if ":" in line and not line.startswith(" ")
        for k, v in [line.split(":", 1)]
    }


def test_optional_research_skills_follow_hardline():
    paths = sorted((ROOT / "optional-skills" / "research").glob("*/SKILL.md"))
    assert len(paths) >= 10
    for p in paths:
        text = p.read_text(encoding="utf-8")
        fm = _frontmatter(text)
        desc = fm.get("description", "")
        assert 0 < len(desc) <= 60, (p, len(desc))
        assert desc.endswith("."), p
        assert fm.get("author"), p
        if all(s in text for s in SECTIONS):
            positions = [text.index(s) for s in SECTIONS]
            assert positions == sorted(positions), p


def test_research_mcp_manifest_is_pinned_and_parses():
    from alice_cli import mcp_catalog
    entry = mcp_catalog.get_entry("gigaxity-deep-research")
    assert entry is not None, mcp_catalog.catalog_diagnostics()
    assert entry.install is not None
    assert re.fullmatch(r"[0-9a-f]{40}", entry.install.ref)
    assert entry.transport.type == "stdio"
    assert entry.auth.type == "api_key"
