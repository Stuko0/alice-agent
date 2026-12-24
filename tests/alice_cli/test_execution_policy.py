"""Tests for declarative execution policy."""

from alice_cli.execution_policy import resolve_execution_policy, wrap_local_command


def test_profiles():
    strict = resolve_execution_policy(
        {"security": {"execution_profile": "strict", "sandbox_backend": "off"},
         "terminal": {"backend": "local"}}
    )
    assert strict.allow_write is False
    assert strict.require_worktree is True
    assert strict.approval_mode == "strict"

    balanced = resolve_execution_policy({"security": {"execution_profile": "balanced"}})
    assert balanced.allow_write is True
    assert balanced.approval_mode == "prompt"

    full = resolve_execution_policy({"security": {"execution_profile": "local-full"}})
    assert full.require_worktree is False


def test_wrap_local_command_without_sandbox_binary(monkeypatch):
    monkeypatch.setattr("alice_cli.execution_policy.shutil.which", lambda _: None)
    policy = resolve_execution_policy(
        {"security": {"execution_profile": "strict", "sandbox_backend": "auto"}}
    )
    args, warning = wrap_local_command(["bash", "-c", "echo hi"], "/tmp/work", policy)
    assert args == ["bash", "-c", "echo hi"]
    assert "falling back to approval checks" in warning


def test_wrap_local_command_with_bwrap(monkeypatch):
    monkeypatch.setattr(
        "alice_cli.execution_policy.shutil.which",
        lambda name: "/usr/bin/bwrap" if name == "bwrap" else None,
    )
    policy = resolve_execution_policy(
        {"security": {"execution_profile": "strict", "sandbox_backend": "auto"}}
    )
    args, warning = wrap_local_command(["bash", "-c", "echo hi"], "/tmp/work", policy)
    assert warning == ""
    assert args[0] == "bwrap"
    assert "--ro-bind" in args and "--share-net" not in args
    assert args[-3:] == ["bash", "-c", "echo hi"]
