"""Tests for `alice doctor --dry-run` toolset migration planner."""

import json
from pathlib import Path

from alice_cli.toolset_migration import format_plan, plan_toolset_migration


def test_plan_is_read_only_and_detects_drift():
    cfg = {
        "platform_toolsets": {
            "cli": ["web", "marketing", "mobile", "spotify", "not-a-toolset"]
        }
    }
    before = json.dumps(cfg, sort_keys=True)
    plan = plan_toolset_migration(cfg, platform="cli")
    assert json.dumps(cfg, sort_keys=True) == before
    assert plan["mutated"] is False and plan["mode"].startswith("dry-run")
    assert "web" in plan["keep"] and "marketing" in plan["keep"] and "mobile" in plan["keep"]
    assert plan["remove_unknown"] == ["not-a-toolset"]
    assert "spotify" in plan["explicit_opt_in"]
    assert "terminal" in plan["opt_in_candidates"]
    assert "browser" in "\n".join(format_plan(plan))


def test_doctor_parser_exposes_dry_run():
    import argparse
    from alice_cli.subcommands.doctor import build_doctor_parser
    parser = argparse.ArgumentParser()
    build_doctor_parser(parser.add_subparsers(), cmd_doctor=lambda args: None)
    assert parser.parse_args(["doctor", "--dry-run"]).dry_run is True


def test_doctor_dry_run_writes_no_config(tmp_path, monkeypatch, capsys):
    from alice_cli import doctor
    home = tmp_path / ".alice"
    home.mkdir()
    cfg = home / "config.yaml"
    cfg.write_text("platform_toolsets:\n  cli: [web, obsolete-tool]\n", encoding="utf-8")
    monkeypatch.setenv("ALICE_HOME", str(home))
    import argparse
    doctor.run_doctor(argparse.Namespace(dry_run=True, fix=False, ack=None))
    out = capsys.readouterr().out
    assert "Toolset migration dry-run" in out
    assert "obsolete-tool" in out
    assert cfg.read_text(encoding="utf-8") == "platform_toolsets:\n  cli: [web, obsolete-tool]\n"
