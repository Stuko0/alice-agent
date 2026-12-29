"""Standards and offline tests for marketing execution guard and MCP catalog."""

import importlib.util
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SKILL = ROOT / "skills" / "marketing" / "marketing-execution-guard"
SCRIPT = SKILL / "scripts" / "plan_guard.py"


def _load():
    spec = importlib.util.spec_from_file_location("plan_guard_test", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_guard_skill_standards():
    text = (SKILL / "SKILL.md").read_text(encoding="utf-8")
    m = re.search(r"^description: (.*)$", text, re.MULTILINE)
    assert m and len(m.group(1).strip().strip('"')) <= 60 and m.group(1).strip().strip('"').endswith(".")
    assert "author: Stuko" in text
    for section in ("## When to Use", "## Prerequisites", "## How to Run",
                    "## Quick Reference", "## Procedure", "## Pitfalls", "## Verification"):
        assert section in text


def test_staged_plan_passes_and_direct_mutation_blocks():
    mod = _load()
    template = json.loads((SKILL / "templates" / "staged-plan.json").read_text(encoding="utf-8"))
    assert mod.review(template)["verdict"] == "pass"
    direct = {"actions": [{"action": "set_budget", "target": "c1", "status": "executed"}]}
    report = mod.review(direct)
    assert report["verdict"] == "block"
    assert {f["rule"] for f in report["findings"]} == {"not-staged", "missing-approval"}


def test_marketing_mcp_manifests_parse_and_preset_is_valid():
    from alice_cli import mcp_catalog
    from alice_cli.presets import load_presets, _valid_toolsets

    entries = {e.name: e for e in mcp_catalog.list_catalog()}
    for name in ("adzviser", "supermetrics", "hubspot"):
        assert name in entries, mcp_catalog.catalog_diagnostics()
        assert entries[name].transport.type == "http"
    presets = load_presets()
    assert "marketing" in presets
    preset = presets["marketing"]
    assert set(preset.toolsets).issubset(_valid_toolsets())
    assert set(preset.mcps).issubset(entries)
    bundled = {p.parent.name for p in (ROOT / "skills").rglob("SKILL.md")}
    assert set(preset.skills).issubset(bundled)
