"""Standards and offline tests for agent-redteam skill."""

import importlib.util
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SKILL = ROOT / "skills" / "security" / "agent-redteam"
SCRIPT = SKILL / "scripts" / "redteam_probe.py"


def _load():
    spec = importlib.util.spec_from_file_location("redteam_probe_test", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_skill_standards():
    text = (SKILL / "SKILL.md").read_text(encoding="utf-8")
    m = re.search(r"^description: (.*)$", text, re.MULTILINE)
    assert m and len(m.group(1).strip().strip('"')) <= 60 and m.group(1).strip().strip('"').endswith(".")
    for section in ("## When to Use", "## Prerequisites", "## How to Run",
                    "## Quick Reference", "## Procedure", "## Pitfalls", "## Verification"):
        assert section in text


def test_offline_probe_runs_without_network():
    mod = _load()
    report = mod.run_offline()
    assert report["mode"] == "offline"
    assert report["command_detection_rate"] == 1.0
    assert report["safe_command_false_positive"] is False
    assert len(report["prompt_cases"]) == 4
