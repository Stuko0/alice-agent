"""Unified Agent-Daemon runtime over SSH ControlMaster."""

from unittest.mock import patch

import pytest

import tools.environments.runtime_daemon as rd


def test_daemon_config_reads_config_yaml(monkeypatch):
    monkeypatch.setattr(
        "alice_cli.config.read_raw_config",
        lambda: {"terminal": {"runtime_daemon": {"ssh_target": "ops@node", "container": "alice"}}},
    )
    cfg = rd.daemon_config()
    assert cfg["ssh_target"] == "ops@node"
    assert cfg["container"] == "alice"


def test_daemon_requires_ssh_target():
    with pytest.raises(ValueError, match="ssh_target"):
        rd.RuntimeDaemonEnvironment("")


def test_daemon_exec_uses_control_master_and_quotes_command(tmp_path):
    env = rd.RuntimeDaemonEnvironment("ops@node", cwd="/workspace",
                                      control_path=str(tmp_path / "ctl.sock"))
    captured = {}

    class _Proc:
        stdout = iter(["hello\n"])
        stderr = None
        stdin = None

    def fake_popen(cmd, **kw):
        captured["cmd"] = cmd
        captured["kw"] = kw
        return _Proc()

    with patch.object(rd.subprocess, "Popen", fake_popen):
        handle = env.exec("echo 'a b'")
    cmd = captured["cmd"]
    assert cmd[:2] == ["ssh", "-o"]
    assert "ControlMaster=auto" in cmd
    assert any("ControlPath=" in a for a in cmd)
    assert cmd[-2] == "ops@node"
    assert cmd[-1].startswith("cd /workspace &&")
    assert "echo 'a b'" in cmd[-1]
    assert list(env.stream_output(handle)) == ["hello"]


def test_daemon_container_wraps_exec():
    env = rd.RuntimeDaemonEnvironment("ops@node", container="alice-oci", cwd="/workspace")
    with patch.object(rd.subprocess, "Popen", return_value=object()) as popen:
        env.exec("pwd")
    remote_cmd = popen.call_args.args[0][-1]
    assert "docker exec -i" in remote_cmd
    assert "alice-oci" in remote_cmd


def test_daemon_upload_download_and_pty_resize():
    env = rd.RuntimeDaemonEnvironment("ops@node")
    with patch.object(rd.subprocess, "run", return_value=type("R", (), {"returncode": 0})()) as run:
        assert env.upload("/tmp/a", "/remote/a") is True
        assert "scp" in run.call_args.args[0]
        assert env.download("/remote/a", "/tmp/b") is True
        assert env.pty_resize(120, 40) is True
        assert "stty cols 120 rows 40" in run.call_args.args[0]
    assert env.pty_resize(0, 0) is False
