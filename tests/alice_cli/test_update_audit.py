"""Offline tests for the unified read-only update drift audit."""

import json
from pathlib import Path

import pytest

from alice_cli.update_audit import collect_update_audit


def test_collect_update_audit_is_read_only_and_reports_surfaces(tmp_path):
    cfg = {
        "mcp_servers": {"adzviser": {"url": "https://mcp.adzviser.com/api/http"}},
        "mcp": {"proxy": {"pinned_tools": {"adzviser.query_report": "sha256:abc"}}},
        "platform_toolsets": {"cli": ["web", "marketing", "not-a-toolset"]},
    }
    before = json.dumps(cfg, sort_keys=True)
    report = collect_update_audit(cfg, home=tmp_path)
    assert json.dumps(cfg, sort_keys=True) == before
    assert report["mode"] == "read-only"
    assert report["dependencies"]["uv_lock"]["status"] in {"ok", "stale", "uv-unavailable", "check-failed", "no-lockfile"}
    names = {e["name"] for e in report["mcp"]["catalog"]}
    assert {"adzviser", "supermetrics", "hubspot", "figma"}.issubset(names)
    assert "marketing" in report["toolsets"]["enabled_by_platform"]["cli"]
    assert "not-a-toolset" not in report["toolsets"]["enabled_by_platform"]["cli"]
    assert report["skills"]["hub_status"].startswith("skipped")
    assert isinstance(report["config"]["missing_top_level_keys"], list)


def test_update_parser_exposes_audit_flag():
    import argparse
    from alice_cli.subcommands.update import build_update_parser
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers()
    build_update_parser(sub, cmd_update=lambda args: None)
    parsed = parser.parse_args(["update", "--audit", "--hub-updates"])
    assert parsed.audit is True and parsed.hub_updates is True


def test_audit_does_not_require_config():
    report = collect_update_audit(config={}, home=Path("."))
    assert report["version"]
    assert isinstance(report["findings"], list)
