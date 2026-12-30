"""E2E validation of design purpose presets against real skills/toolsets."""

from pathlib import Path

from alice_cli.presets import (
    apply_presets,
    get_preset,
    load_presets,
    revert_preset,
    _valid_toolsets,
)

ROOT = Path(__file__).resolve().parents[2]
BUNDLED = {p.parent.name for p in (ROOT / "skills").rglob("SKILL.md")}
OPTIONAL = {p.parent.name for p in (ROOT / "optional-skills").rglob("SKILL.md")}


def test_design_presets_reference_real_skills_and_toolsets():
    presets = load_presets()
    for pid in ("creative", "ui-design"):
        assert pid in presets
        preset = presets[pid]
        assert set(preset.toolsets).issubset(_valid_toolsets())
        assert set(preset.skills).issubset(BUNDLED | OPTIONAL)
        assert "browser" in preset.toolsets
        assert "ui-preflight" in preset.skills


def test_ui_design_preset_applies_and_reverts_additively():
    assert get_preset("ui-design") is not None
    config = {"skills": {"disabled": ["claude-design"]}, "platform_toolsets": {"cli": ["web"]}}
    result = apply_presets(config, ["ui-design"], platform="cli")
    assert result["unknown"] == []
    assert "ui-design" in result["applied"]
    assert "browser" in config["platform_toolsets"]["cli"]
    assert "claude-design" not in config["skills"]["disabled"]
    assert revert_preset(config, "ui-design", platform="cli") is True
