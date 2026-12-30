"""Validate Dependabot grouped security updates and pinning posture."""

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
CONFIG = ROOT / ".github" / "dependabot.yml"


def test_dependabot_groups_security_updates_without_scheduled_source_bumps():
    data = yaml.safe_load(CONFIG.read_text(encoding="utf-8"))
    assert data["version"] == 2
    by_eco = {u["package-ecosystem"]: u for u in data["updates"]}
    assert {"github-actions", "pip", "npm"}.issubset(by_eco)

    for eco in ("pip", "npm"):
        entry = by_eco[eco]
        assert entry["open-pull-requests-limit"] == 0, eco
        groups = entry["groups"]
        assert any(g.get("applies-to") == "security-updates" for g in groups.values()), eco

    actions = by_eco["github-actions"]
    assert any(g.get("applies-to") == "version-updates" for g in actions["groups"].values())
    assert any(g.get("applies-to") == "security-updates" for g in actions["groups"].values())
