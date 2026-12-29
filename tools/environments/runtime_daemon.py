"""Unified Agent-Daemon runtime over multiplexed SSH (OCI / VM / HPC).

Every target — a local OCI container, a remote VM, an HPC Singularity node,
or a cloud sandbox that exposes SSH — speaks the same execution protocol:

    exec(command, cwd, env, timeout) -> ProcessHandle
    stream_output(handle)           -> iterator of output chunks
    upload(local_path, remote_path)
    download(remote_path, local_path)
    pty_resize(cols, rows)

Transport is persistent SSH with ``ControlMaster`` multiplexing, so commands,
file transfers and PTY resizes reuse a single authenticated connection and
Alice only needs one client instead of one SDK per sandbox provider.
"""

from __future__ import annotations

import logging
import os
import shlex
import subprocess
from pathlib import Path
from typing import Dict, Iterable, List, Optional

from alice_constants import get_alice_home
from tools.environments.base import BaseEnvironment

logger = logging.getLogger(__name__)


def daemon_config(extra: Optional[Dict] = None) -> Dict:
    """Resolve ``terminal.runtime_daemon`` settings from config.yaml."""
    cfg = dict(extra or {})
    try:
        from alice_cli.config import read_raw_config
        raw = read_raw_config() or {}
        section = (raw.get("terminal") or {}).get("runtime_daemon") or {}
        if isinstance(section, dict):
            merged = dict(section)
            merged.update(cfg)
            cfg = merged
    except Exception as exc:
        logger.debug("Could not read terminal.runtime_daemon config: %s", exc)
    return cfg


class RuntimeDaemonEnvironment(BaseEnvironment):
    """BaseEnvironment adapter for a persistent SSH control channel."""

    isolated = True
    host_write_access = False
    network_access = True

    def __init__(
        self,
        ssh_target: str,
        *,
        cwd: str = "/tmp",
        timeout: int = 120,
        control_path: Optional[str] = None,
        container: Optional[str] = None,
        ssh_options: Optional[List[str]] = None,
        task_id: Optional[str] = None,
    ) -> None:
        if not ssh_target or not str(ssh_target).strip():
            raise ValueError("runtime_daemon requires terminal.runtime_daemon.ssh_target")
        self.ssh_target = str(ssh_target).strip()
        self.container = (container or "").strip() or None
        self._control_path = control_path or str(
            get_alice_home() / "ssh" / "alice-%r@%h:%p.sock"
        )
        self._ssh_options = list(ssh_options or [])
        self._task_id = task_id
        super().__init__(cwd=cwd, timeout=timeout)
        Path(self._control_path).parent.mkdir(parents=True, exist_ok=True)

    def _ssh_base(self) -> List[str]:
        return [
            "ssh",
            "-o", "ControlMaster=auto",
            "-o", f"ControlPath={self._control_path}",
            "-o", "ControlPersist=10m",
            "-o", "BatchMode=yes",
            "-o", "StrictHostKeyChecking=accept-new",
            *self._ssh_options,
            self.ssh_target,
        ]

    def _wrap_command(self, cmd_string: str, cwd: str) -> str:
        quoted_cwd = shlex.quote(cwd or self.cwd)
        wrapped = f"cd {quoted_cwd} && {cmd_string}"
        if self.container:
            quoted_container = shlex.quote(self.container)
            wrapped = f"docker exec -i {quoted_container} bash -lc {shlex.quote(wrapped)}"
        return wrapped

    def exec(
        self,
        command: str,
        *,
        cwd: Optional[str] = None,
        timeout: Optional[int] = None,
        stdin_data: Optional[str] = None,
    ) -> subprocess.Popen:
        """Execute *command* over the multiplexed SSH control channel."""
        cmd = self._ssh_base() + [self._wrap_command(command, cwd or self.cwd)]
        return subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE if stdin_data is not None else subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,
        )

    def _run_bash(
        self,
        cmd_string: str,
        *,
        login: bool = False,
        timeout: int = 120,
        stdin_data: str | None = None,
    ) -> subprocess.Popen:
        handle = self.exec(cmd_string, timeout=timeout, stdin_data=stdin_data)
        if stdin_data is not None and handle.stdin:
            try:
                handle.stdin.write(stdin_data)
                handle.stdin.close()
            except BrokenPipeError:
                pass
        return handle

    def stream_output(self, handle: subprocess.Popen) -> Iterable[str]:
        """Yield decoded stdout lines from an active daemon handle."""
        if handle.stdout is None:
            return
        for line in handle.stdout:
            yield line.rstrip("\r\n")

    def upload(self, local_path: str, remote_path: str) -> bool:
        target = f"{self.ssh_target}:{shlex.quote(remote_path)}"
        cmd = ["scp", "-o", f"ControlPath={self._control_path}", str(local_path), target]
        return subprocess.run(cmd, check=False).returncode == 0

    def download(self, remote_path: str, local_path: str) -> bool:
        source = f"{self.ssh_target}:{shlex.quote(remote_path)}"
        cmd = ["scp", "-o", f"ControlPath={self._control_path}", source, str(local_path)]
        return subprocess.run(cmd, check=False).returncode == 0

    def pty_resize(self, cols: int, rows: int) -> bool:
        if cols <= 0 or rows <= 0:
            return False
        cmd = self._ssh_base() + [
            f"stty cols {int(cols)} rows {int(rows)}"
        ]
        return subprocess.run(cmd, check=False, capture_output=True).returncode == 0

    def cleanup(self) -> None:
        # ControlPersist closes the master automatically; explicit exit is best effort.
        try:
            subprocess.run(
                ["ssh", "-O", "exit", "-o", f"ControlPath={self._control_path}", self.ssh_target],
                check=False, capture_output=True, timeout=3,
            )
        except Exception as exc:
            logger.debug("runtime_daemon socket close failed: %s", exc)
