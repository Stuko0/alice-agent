"""E2E offline test for Docker copy-sync workspace mode."""

import os
import shutil
import subprocess
import uuid

import pytest

from tools.environments.docker import DockerEnvironment


def _docker_ready() -> bool:
    if not shutil.which("docker"):
        return False
    try:
        return subprocess.run(
            ["docker", "info"], capture_output=True, timeout=5,
            stdin=subprocess.DEVNULL,
        ).returncode == 0
    except Exception:
        return False


@pytest.mark.skipif(not _docker_ready(), reason="Docker daemon unavailable")
def test_copy_sync_round_trip(tmp_path, monkeypatch):
    import alice_cli.config as cfg_mod

    host = tmp_path / "repo"
    host.mkdir()
    (host / "seed.txt").write_text("from host\n")

    monkeypatch.setenv("ALICE_HOME", str(tmp_path / "alice"))
    monkeypatch.setattr(
        cfg_mod, "load_config",
        lambda: {"terminal": {"docker_workspace_mode": "copy-sync"}},
    )

    env = DockerEnvironment(
        image="python:3.12-slim",
        cwd="/workspace",
        timeout=60,
        host_cwd=str(host),
        auto_mount_cwd=True,
        persistent_filesystem=False,
        persist_across_processes=False,
        task_id="e2e-" + uuid.uuid4().hex[:8],
        network=False,
    )
    try:
        result = env.execute("cat /workspace/seed.txt && echo from-container > /workspace/marker.txt")
        assert result.get("returncode") == 0, result
        assert "from host" in result.get("output", "")
        assert (host / "marker.txt").read_text().strip() == "from-container"
        assert env._copy_sync_host_cwd == os.path.abspath(str(host))
    finally:
        env.cleanup(force_remove=True)
