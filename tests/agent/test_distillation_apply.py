"""A8.1: a distillation proposal becomes a validated skill script + test."""

import importlib
from pathlib import Path

import pytest

from agent.distillation import (
    apply_distillation,
    build_script_bundle,
    distillation_candidates,
)


def call(name, args):
    return {
        "content": "",
        "role": "assistant",
        "tool_calls": [{"function": {"arguments": args, "name": name}, "id": f"{name}-id", "type": "function"}],
    }


def candidate():
    messages = [call("terminal", '{"command": "echo hi"}') for _ in range(3)]

    return distillation_candidates(messages)[0]


@pytest.fixture
def skills_home(tmp_path, monkeypatch):
    home = tmp_path / ".alice"
    skill_dir = home / "skills" / "demo"
    skill_dir.mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text(
        "---\nname: demo\ndescription: demo skill.\n---\n\n# demo\n", encoding="utf-8"
    )
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setenv("ALICE_HOME", str(home))

    # Skill modules bind paths at import time; reload per test home.
    import tools.skill_manager_tool as smt
    import tools.skill_usage as su

    importlib.reload(su)
    importlib.reload(smt)
    return home


def test_bundle_contains_a_script_and_an_executable_test():
    bundle = build_script_bundle(candidate(), skill_name="demo")

    assert bundle["script"].startswith("scripts/")
    assert bundle["test"].startswith("scripts/test_")
    assert "echo hi" in bundle["script_content"]
    assert "test_dry_run_reports_the_action" in bundle["test_content"]
    # A terminal command also gets a run-path test (mocked, never executed).
    assert "test_run_executes_the_command" in bundle["test_content"]


def test_bundle_omits_the_run_test_without_a_command():
    messages = [call("browser_navigate", '{"url": "https://example.dev"}') for _ in range(3)]
    bundle = build_script_bundle(distillation_candidates(messages)[0])

    assert "test_run_executes_the_command" not in bundle["test_content"]


def test_apply_writes_both_files_runs_the_test_and_records_versions(skills_home):
    ran = []

    def runner(skill_dir, test_rel, timeout):
        ran.append((Path(skill_dir), test_rel))
        return {"ok": True, "output": "1 passed"}

    result = apply_distillation("demo", candidate(), test_runner=runner)

    assert result["success"] is True
    skill_dir = skills_home / "skills" / "demo"
    assert (skill_dir / result["script"]).is_file()
    assert (skill_dir / result["test"]).is_file()
    assert ran == [(skill_dir, result["test"])]

    from tools.skill_usage import get_record, version_summary

    versions = version_summary(get_record("demo"))
    assert len(versions) == 2  # one per written file
    assert versions[1]["parent"] == versions[0]["hash"]


def test_apply_rolls_back_when_the_generated_test_fails(skills_home):
    result = apply_distillation(
        "demo", candidate(), test_runner=lambda *_: {"ok": False, "output": "boom"}
    )

    assert result["success"] is False
    assert "rolled back" in result["error"]
    scripts = skills_home / "skills" / "demo" / "scripts"
    assert list(scripts.glob("*")) == [] if scripts.exists() else True


def test_unknown_skill_is_reported(skills_home):
    result = apply_distillation("missing", candidate())

    assert result["success"] is False
    assert "not found" in result["error"]
