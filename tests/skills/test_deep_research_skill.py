"""Standards and offline tests for deep-research skill and evidence ledger."""

import importlib.util
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SKILL = ROOT / "skills" / "research" / "deep-research"
SCRIPT = SKILL / "scripts" / "research_ledger.py"
SECTIONS = ("## When to Use", "## Prerequisites", "## How to Run",
            "## Quick Reference", "## Procedure", "## Pitfalls", "## Verification")


def _load():
    spec = importlib.util.spec_from_file_location("research_ledger_test", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_skill_standards():
    text = (SKILL / "SKILL.md").read_text(encoding="utf-8")
    m = re.search(r"^description: (.*)$", text, re.MULTILINE)
    assert m and len(m.group(1).strip().strip('"')) <= 60 and m.group(1).strip().strip('"').endswith(".")
    assert "author: Stuko" in text
    positions = [text.index(s) for s in SECTIONS]
    assert positions == sorted(positions)
    assert (SKILL / "templates" / "research-brief.md").is_file()


def test_ledger_bindings_conflicts_and_validation(tmp_path):
    mod = _load()
    assert mod.init("Agent Memory", str(tmp_path))["claims"] == 0
    first = mod.add("Agent Memory", "Memory persists across sessions", "https://example.org/a",
                    confidence="high", explicit=str(tmp_path))
    second = mod.add("Agent Memory", "Memory resets each session", "https://example.org/b",
                     confidence="low", contradicts=first["id"], note="single forum report",
                     explicit=str(tmp_path))
    assert not first["duplicate"] and not second["duplicate"]
    report = mod.validate("Agent Memory", str(tmp_path))
    assert report["verdict"] == "pass" and report["claims"] == 2
    assert report["conflicts"] == [{"claim": "C-02", "contradicts": "C-01"}]
    brief = mod.to_brief(report, "Agent Memory", str(tmp_path))
    assert "## Conflicting evidence" in brief and "https://example.org/a" in brief
    assert "C-01 contradicts C-02" in brief or "C-02 contradicts C-01" in brief


def test_ledger_rejects_bad_sources_and_flags_uncited_claims(tmp_path):
    mod = _load()
    try:
        mod.add("Bad", "Claim", "not-a-url", explicit=str(tmp_path))
    except ValueError as exc:
        assert "http(s)" in str(exc)
    else:
        raise AssertionError("expected invalid source rejection")
    mod.init("Incomplete", str(tmp_path))
    path = mod._path("Incomplete", str(tmp_path))
    data = mod._load(path)
    data["claims"].append({"id": "C-01", "claim": "Uncited", "source": "",
                           "confidence": "high", "contradicts": "C-99", "note": ""})
    mod._save(path, data)
    report = mod.validate("Incomplete", str(tmp_path))
    assert report["verdict"] == "fix"
    rules = {i["rule"] for i in report["issues"]}
    assert {"invalid-source", "dangling-contradiction"}.issubset(rules)


def test_researcher_preset_includes_deep_research():
    from alice_cli.presets import load_presets
    assert "deep-research" in load_presets()["researcher"].skills
