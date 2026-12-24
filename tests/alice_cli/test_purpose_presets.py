"""Tests for purpose presets — additive, reversible capability bundles."""

from __future__ import annotations

import pytest

from alice_cli import presets as P


def test_shipped_presets_load_and_have_known_toolsets():
    presets = P.list_presets()
    assert presets, "expected shipped presets"
    from alice_cli.tools_config import CONFIGURABLE_TOOLSETS

    valid = {key for key, _, _ in CONFIGURABLE_TOOLSETS}
    for preset in presets:
        assert preset.id == preset.id.lower()
        assert preset.label
        unknown = [ts for ts in preset.toolsets if ts not in valid]
        assert not unknown, f"{preset.id} references unknown toolsets: {unknown}"


def test_apply_is_additive_and_reversible():
    cfg = {"platform_toolsets": {"cli": ["alice-cli"]}, "skills": {"disabled": ["maps", "arxiv"]}}
    summary = P.apply_presets(cfg, ["researcher"])
    applied = summary["applied"]["researcher"]

    # Additive: existing entries survive.
    assert "alice-cli" in cfg["platform_toolsets"]["cli"]
    assert "web" in cfg["platform_toolsets"]["cli"]
    assert "web" in applied["toolsets"]
    # Skills removed from disabled list are recorded for revert.
    assert "arxiv" not in cfg["skills"]["disabled"]
    assert "maps" in cfg["skills"]["disabled"]  # untouched by researcher

    assert P.revert_preset(cfg, "researcher") is True
    assert cfg["platform_toolsets"]["cli"] == ["alice-cli"]
    assert "arxiv" in cfg["skills"]["disabled"]
    assert P.applied_presets(cfg) == {}


def test_apply_seeds_default_composite_when_unset():
    cfg = {}
    P.apply_presets(cfg, ["home"])
    assert cfg["platform_toolsets"]["cli"][0] == "alice-cli"
    assert "homeassistant" in cfg["platform_toolsets"]["cli"]


def test_apply_unknown_preset_is_reported_not_raised():
    cfg = {}
    summary = P.apply_presets(cfg, ["nope"])
    assert summary["unknown"] == ["nope"]
    assert summary["applied"] == {}


def test_plugin_and_mcp_entries_added_and_reverted():
    cfg = {}
    P.apply_presets(cfg, ["developer"])
    assert "linear" in cfg["mcp_servers"]
    assert cfg["mcp_servers"]["linear"]["url"] == "https://mcp.linear.app/mcp"
    P.revert_preset(cfg, "developer")
    assert "mcp_servers" not in cfg


def test_suggest_presets_matches_intent():
    assert P.suggest_presets("quiero programar y revisar pull requests")[0].id == "developer"
    assert P.suggest_presets("aprender a estudiar para la universidad")[0].id == "learning"
    assert P.suggest_presets("") == []
