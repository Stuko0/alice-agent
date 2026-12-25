"""Regression: Hysteria bypasses the balanced worktree guard, not strict."""

from __future__ import annotations

import subprocess

import pytest

from tools import approval


@pytest.fixture
def checkout(tmp_path, monkeypatch):
    repo = tmp_path / "checkout"
    repo.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.email", "t@example.com"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.name", "T"], cwd=repo, check=True)
    (repo / "a.txt").write_text("a\n")
    subprocess.run(["git", "add", "."], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-qm", "init"], cwd=repo, check=True)
    monkeypatch.chdir(repo)
    monkeypatch.setenv("ALICE_HOME", str(tmp_path / "alice_home"))
    return repo


def _set_profile(monkeypatch, profile: str, mode: str = "manual"):
    cfg = {"security": {"execution_profile": profile}, "approvals": {"mode": mode}}
    monkeypatch.setattr("alice_cli.config.load_config", lambda: cfg)
    monkeypatch.setattr(approval, "_get_approval_config", lambda: cfg["approvals"])
    monkeypatch.setattr(approval, "_is_interactive_cli", lambda: True)
    monkeypatch.setattr(approval, "_is_gateway_approval_context", lambda: True)


@pytest.mark.parametrize("profile", ["balanced", "strict"])
def test_session_yolo_vs_worktree_guard(checkout, monkeypatch, profile):
    _set_profile(monkeypatch, profile)
    approval.enable_session_yolo("hysteria-session")
    token = approval.set_current_session_key("hysteria-session")
    try:
        result = approval.check_all_command_guards("cp a.txt b.txt", "local")
    finally:
        approval.reset_current_session_key(token)
        approval.disable_session_yolo("hysteria-session")
    if profile == "balanced":
        assert result["approved"] is True, result
    else:
        assert result["approved"] is False
        assert "worktree guard" in result["message"]


@pytest.mark.parametrize("profile", ["balanced", "strict"])
def test_global_approvals_off_vs_worktree_guard(checkout, monkeypatch, profile):
    _set_profile(monkeypatch, profile, mode="off")
    result = approval.check_all_command_guards("cp a.txt b.txt", "local")
    if profile == "balanced":
        assert result["approved"] is True, result
    else:
        assert result["approved"] is False
        assert "worktree guard" in result["message"]


def test_balanced_guard_reason_surfaced_when_hysteria_off(checkout, monkeypatch):
    _set_profile(monkeypatch, "balanced")
    token = approval.set_current_session_key("normal-session")
    try:
        result = approval.check_all_command_guards("rm -rf a.txt", "local")
    finally:
        approval.reset_current_session_key(token)
    assert result["approved"] is False
    assert "requires an isolated worktree" in (result.get("description") or "").lower()
