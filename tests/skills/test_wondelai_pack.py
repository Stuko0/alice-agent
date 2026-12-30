"""Invariants for the curated Wondel.ai (MIT) optional skill pack."""

import re
from pathlib import Path

import yaml

from tools import skills_guard

ROOT = Path(__file__).resolve().parents[2]
PACK = ROOT / "optional-skills" / "wondelai"
UPSTREAM_SHA = "5702729f134fbaeb290d59ef438f561826affcb1"
SECTIONS = ("## When to Use", "## Prerequisites", "## How to Run",
            "## Quick Reference", "## Procedure", "## Pitfalls", "## Verification")
EXPECTED = ("clean-code", "clean-architecture", "refactoring-patterns",
            "remove-technical-debt", "design-code-architecture", "ux-heuristics",
            "refactoring-ui", "technical-documentation")


def test_wondelai_pack_frontmatter_and_provenance():
    names = sorted(p.name for p in PACK.iterdir() if p.is_dir())
    assert set(names) == set(EXPECTED)
    for name in names:
        text = (PACK / name / "SKILL.md").read_text(encoding="utf-8")
        m = re.match(r"^---\n(.*?)\n---\n", text, re.DOTALL)
        assert m, name
        fm = yaml.safe_load(m.group(1))
        desc = str(fm.get("description") or "")
        assert 0 < len(desc) <= 60 and desc.endswith("."), (name, desc)
        assert fm["name"] == name and fm["license"] == "MIT"
        assert "Wondel.ai" in str(fm.get("author"))
        assert fm["metadata"]["alice"]["upstream"] == f"github.com/wondelai/skills@{UPSTREAM_SHA}"
        assert "## When to Use" in text
        # Only a curated subset ships in-tree; keep upstream trigger prose in body.
        positions = [text.index(s) for s in SECTIONS if s in text]
        assert positions == sorted(positions), name


def test_wondelai_pack_passes_guard_and_ast10():
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "ast10_wondelai_test",
        ROOT / "skills" / "security" / "ast10-skill-review" / "scripts" / "ast10_review.py",
    )
    ast10 = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ast10)
    for name in EXPECTED:
        path = PACK / name
        scan = skills_guard.scan_skill(path, source="community")
        allowed, _ = skills_guard.should_allow_install(scan)
        assert allowed, (name, scan.verdict)
        findings = ast10.review(path)["findings"]
        assert not any(f.get("severity") in {"critical", "high"} for f in findings), name


def test_wondelai_is_a_default_hub_tap():
    from tools.skills_hub import GitHubSource
    assert {"repo": "wondelai/skills", "path": ""} in GitHubSource.DEFAULT_TAPS
