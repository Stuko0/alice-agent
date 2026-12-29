"""Matrix Go sidecar transport (mautrix-go) protocol and adapter routing."""

import asyncio
import json
from unittest.mock import AsyncMock, patch

import pytest

from plugins.platforms.matrix import go_transport as gt


def test_transport_selection_defaults_to_go(monkeypatch):
    monkeypatch.setattr("alice_cli.config.read_raw_config", lambda: {"matrix": {"transport": "go"}})
    assert gt.matrix_transport() == "go"
    monkeypatch.setattr("alice_cli.config.read_raw_config", lambda: {"matrix": {"transport": "python"}})
    assert gt.matrix_transport() == "python"


def test_binary_resolution(monkeypatch, tmp_path):
    binary = tmp_path / "alice-matrix-sidecar"
    binary.write_bytes(b"")
    binary.chmod(0o755)
    monkeypatch.setenv("MATRIX_SIDECAR_BIN", str(binary))
    assert gt.matrix_go_binary() == str(binary)
    monkeypatch.setenv("MATRIX_SIDECAR_BIN", str(tmp_path / "missing"))
    assert gt.matrix_go_binary() is None


@pytest.mark.asyncio
async def test_send_and_typing_over_loopback():
    calls = []

    class _Resp:
        status = 200

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def json(self):
            return {"ok": True, "event_id": "$evt1"}

        def raise_for_status(self):
            pass

    class _Session:
        def post(self, url, json=None, headers=None, timeout=None):
            calls.append((url, json, headers))
            return _Resp()

    transport = gt.MatrixGoTransport("https://matrix.org", "token", binary="/bin/true", token="shared")
    transport._session = _Session()
    assert await transport.send("!room:example.com", "hello", reply_to="$prev") == "$evt1"
    assert calls[0][1] == {"room_id": "!room:example.com", "text": "hello", "reply_to": "$prev"}
    assert calls[0][2] == {"X-Alice-Sidecar-Token": "shared"}
    await transport.set_typing("!room:example.com", True)
    assert calls[1][1] == {"room_id": "!room:example.com", "typing": True}


@pytest.mark.asyncio
async def test_inbound_reader_normalizes_events():
    transport = gt.MatrixGoTransport("https://matrix.org", "token", binary="/bin/true", token="shared")
    received = []

    async def fake_iter():
        yield {"room_id": "!r:e.com", "sender": "@u:e.com", "body": "hi", "event_id": "$1", "timestamp": 1700000000000}

    transport.iter_inbound = fake_iter
    seen = asyncio.Event()

    async def on_event(ev):
        received.append(ev)
        seen.set()

    task = transport.start_inbound_reader(on_event)
    await asyncio.wait_for(seen.wait(), timeout=2)
    assert received[0]["body"] == "hi"
    await transport.stop()


def test_adapter_routes_to_go_transport_when_active():
    from plugins.platforms.matrix.adapter import MatrixAdapter, SendResult
    from gateway.config import Platform, PlatformConfig

    adapter = MatrixAdapter(PlatformConfig(enabled=True))
    fake_go = AsyncMock()
    fake_go.send.return_value = "$go-event"
    adapter._go = fake_go
    result = asyncio.run(adapter.send("!r:e.com", "hello"))
    assert isinstance(result, SendResult)
    assert result.success is True
    assert result.message_id == "$go-event"
    fake_go.send.assert_awaited_once()
