"""E2E test for `alice worktree` with a real temporary git repo."""

import subprocess
import sys
from pathlib import Path

from alice_cli.worktree_cmd import _load_active


def _git(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True)


def test_worktree_start_list_finish(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "user.name", "Test")
    (repo / "README.md").write_text("hello\n")
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "init")
    monkeypatch.chdir(repo)
    monkeypatch.setenv("ALICE_HOME", str(tmp_path / "alice_home"))

    from argparse import Namespace

    from alice_cli.worktree_cmd import cmd_worktree

    assert cmd_worktree(Namespace(worktree_command="start")) == 0
    active = _load_active()
    assert active and Path(active["path"]).is_dir()
    assert active["repo_root"] == str(repo)

    assert cmd_worktree(Namespace(worktree_command="list")) == 0

    assert cmd_worktree(Namespace(worktree_command="finish", force=False)) == 0
    assert _load_active() is None
    assert not Path(active["path"]).exists()
