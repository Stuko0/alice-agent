"""Python client for the Matrix Go sidecar (mautrix-go transport).

Speaks the loopback NDJSON/HTTP protocol implemented in
``scripts/matrix-go-sidecar/main.go``. Used by ``MatrixAdapter`` when
``matrix.transport: go`` (preferred) and the Go sidecar binary is available.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import secrets
import shutil
import subprocess
from pathlib import Path
from typing import Any, AsyncIterator, Callable, Dict, Optional

import aiohttp

from alice_constants import get_alice_home

logger = logging.getLogger(__name__)


def matrix_go_binary() -> Optional[str]:
    """Locate the precompiled Matrix Go sidecar binary."""
    override = os.getenv("MATRIX_SIDECAR_BIN", "").strip()
    if override:
        return override if os.path.isfile(override) and os.access(override, os.X_OK) else None
    bundled = get_alice_home() / "bin" / "alice-matrix-sidecar"
    if bundled.is_file() and os.access(bundled, os.X_OK):
        return str(bundled)
    in_path = shutil.which("alice-matrix-sidecar")
    return in_path


def matrix_transport() -> str:
    """Resolve ``matrix.transport`` from config.yaml (default: go)."""
    try:
        from alice_cli.config import read_raw_config
        section = (read_raw_config() or {}).get("matrix") or {}
        if isinstance(section, dict):
            return str(section.get("transport") or "go").strip().lower()
    except Exception as exc:
        logger.debug("Could not read matrix.transport: %s", exc)
    return "go"


class MatrixGoTransport:
    """Manage the Go sidecar process and its loopback HTTP protocol."""

    def __init__(
        self,
        homeserver: str,
        access_token: str,
        *,
        user_id: str = "",
        encryption: str = "",
        crypto_store: str = "",
        port: int = 8790,
        binary: Optional[str] = None,
        token: Optional[str] = None,
    ) -> None:
        self.homeserver = homeserver
        self.access_token = access_token
        self.user_id = user_id
        self.encryption = encryption
        self.crypto_store = crypto_store
        self.port = int(port)
        self.binary = binary or matrix_go_binary()
        self.token = token or secrets.token_urlsafe(24)
        self._base = f"http://127.0.0.1:{self.port}"
        self._headers = {"X-Alice-Sidecar-Token": self.token}
        self._proc: Optional[subprocess.Popen] = None
        self._session: Optional[aiohttp.ClientSession] = None
        self._reader_task: Optional[asyncio.Task] = None

    async def start(self, *, startup_timeout: float = 15.0) -> bool:
        if not self.binary:
            raise RuntimeError(
                "Matrix Go sidecar binary not found. Build it with: "
                "cd scripts/matrix-go-sidecar && GOEXPERIMENT=jsonv2 go build "
                "-o ~/.alice/bin/alice-matrix-sidecar ."
            )
        env = os.environ.copy()
        env.update({
            "MATRIX_HOMESERVER": self.homeserver,
            "MATRIX_ACCESS_TOKEN": self.access_token,
            "MATRIX_USER_ID": self.user_id,
            "MATRIX_SIDECAR_TOKEN": self.token,
            "MATRIX_SIDECAR_PORT": str(self.port),
            "MATRIX_ENCRYPTION": self.encryption,
            "MATRIX_CRYPTO_STORE": self.crypto_store,
        })
        self._proc = subprocess.Popen(
            [self.binary],
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
        )
        self._session = aiohttp.ClientSession()
        deadline = asyncio.get_event_loop().time() + startup_timeout
        while asyncio.get_event_loop().time() < deadline:
            try:
                health = await self.health()
                if health and health.get("status") in {"connected", "connecting"}:
                    return True
            except Exception:
                pass
            if self._proc.poll() is not None:
                err = self._proc.stderr.read() if self._proc.stderr else ""
                raise RuntimeError(f"Matrix Go sidecar exited: {err[:400]}")
            await asyncio.sleep(0.2)
        raise TimeoutError("Matrix Go sidecar did not become healthy in time")

    async def health(self) -> Dict[str, Any]:
        assert self._session is not None
        async with self._session.get(f"{self._base}/healthz", timeout=aiohttp.ClientTimeout(total=2)) as resp:
            resp.raise_for_status()
            return await resp.json()

    async def iter_inbound(self) -> AsyncIterator[Dict[str, Any]]:
        assert self._session is not None
        async with self._session.get(
            f"{self._base}/inbound",
            headers=self._headers,
            timeout=aiohttp.ClientTimeout(total=None, sock_read=None),
        ) as resp:
            resp.raise_for_status()
            async for line in resp.content:
                raw = line.decode("utf-8", errors="replace").strip()
                if not raw:
                    continue
                try:
                    yield json.loads(raw)
                except json.JSONDecodeError:
                    logger.debug("Matrix Go sidecar emitted invalid NDJSON line")

    async def send(self, room_id: str, text: str, reply_to: Optional[str] = None) -> Optional[str]:
        assert self._session is not None
        payload: Dict[str, Any] = {"room_id": room_id, "text": text}
        if reply_to:
            payload["reply_to"] = reply_to
        async with self._session.post(
            f"{self._base}/send", json=payload, headers=self._headers,
            timeout=aiohttp.ClientTimeout(total=45),
        ) as resp:
            resp.raise_for_status()
            data = await resp.json()
            return str(data.get("event_id") or "") or None

    async def set_typing(self, room_id: str, typing: bool) -> None:
        assert self._session is not None
        async with self._session.post(
            f"{self._base}/typing",
            json={"room_id": room_id, "typing": typing},
            headers=self._headers,
            timeout=aiohttp.ClientTimeout(total=10),
        ) as resp:
            resp.raise_for_status()

    def start_inbound_reader(self, on_event: Callable[[Dict[str, Any]], Any]) -> asyncio.Task:
        async def _loop() -> None:
            while True:
                try:
                    async for event in self.iter_inbound():
                        result = on_event(event)
                        if asyncio.iscoroutine(result):
                            await result
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    logger.warning("Matrix Go sidecar inbound stream error: %s", exc)
                await asyncio.sleep(1.0)

        self._reader_task = asyncio.create_task(_loop(), name="matrix-go-inbound")
        return self._reader_task

    async def stop(self) -> None:
        if self._reader_task:
            self._reader_task.cancel()
            try:
                await self._reader_task
            except asyncio.CancelledError:
                pass
            self._reader_task = None
        if self._session:
            await self._session.close()
            self._session = None
        proc, self._proc = self._proc, None
        if proc and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
