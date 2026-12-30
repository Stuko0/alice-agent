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


def test_research_cli_installs_are_version_pinned():
    install_re = re.compile(
        r"\b(?:pip|pipx|npm|bun)\s+install(?:\s+--upgrade)?\s+"
        r"(?:\"(?P<q>[^\"]+)\"|(?P<u>[^\s]+))",
        re.MULTILINE,
    )
    npx_re = re.compile(r"\bnpx\s+(?:-y\s+)?(?P<pkg>[@\w./-]+)")
    checked = 0
    for p in (ROOT / "optional-skills" / "research").rglob("*"):
        if p.suffix not in {".md", ".sh"}:
            continue
        for lineno, line in enumerate(p.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            if "No PyPI package" in line or "-r requirements.txt" in line:
                continue
            for m in install_re.finditer(line):
                spec = m.group("q") or m.group("u")
                if not re.match(r"^[\"'@A-Za-z]", spec):  # repo-local `npm install && ...`
                    continue
                assert "==" in spec or "@" in spec.split()[0], (p, lineno, spec)
                checked += 1
            for m in npx_re.finditer(line):
                if m.group("pkg") in {"vite"}:  # local project tool, not a fetched CLI
                    continue
                assert re.search(r"@\d+\.\d+\.\d+", m.group("pkg")), (p, lineno, line.strip())
                checked += 1
    assert checked >= 15


def test_research_mcp_manifest_is_pinned_and_parses():
    from alice_cli import mcp_catalog
    entry = mcp_catalog.get_entry("gigaxity-deep-research")
    assert entry is not None, mcp_catalog.catalog_diagnostics()
    assert entry.install is not None
    assert re.fullmatch(r"[0-9a-f]{40}", entry.install.ref)
    assert entry.transport.type == "stdio"
    assert entry.auth.type == "api_key"
