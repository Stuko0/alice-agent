"""E2E: a paired phone's WebSocket traffic lands in the mobile audit trail."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from alice_cli import device_pairing as dp  # noqa: E402
from alice_cli import mobile_audit  # noqa: E402


@pytest.fixture
def paired(tmp_path, monkeypatch):
    monkeypatch.setenv("ALICE_HOME", str(tmp_path))
    dp.reset_rate_limits()
    monkeypatch.setattr(mobile_audit, "_session_map", mobile_audit.OrderedDict())
    payload, error = dp.redeem_pairing(dp.create_pairing()["code"], device_name="Pixel 9")
    assert not error, error
    return tmp_path, payload


@pytest.fixture
def ws_app(monkeypatch):
    """web_server.app with the WS gates satisfied and no bound-host guard."""
    from starlette.testclient import TestClient

    from alice_cli import web_server

    monkeypatch.setattr(web_server, "_DASHBOARD_EMBEDDED_CHAT_ENABLED", True)
    # Loopback-style gate: no bound host (no Host/Origin pinning), auth off.
    # ``testclient`` is one of ``_LOOPBACK_HOSTS``, so the peer check passes.
    monkeypatch.setattr(web_server.app.state, "auth_required", False, raising=False)
    monkeypatch.delattr(web_server.app.state, "bound_host", raising=False)
    return TestClient(web_server.app)


def _entries():
    return mobile_audit.read_audit()


def test_device_ws_activity_is_audited(paired, ws_app):
    tmp_path, payload = paired

    with ws_app.websocket_connect(f"/api/ws?token={payload['device_token']}") as ws:
        ready = ws.receive_json()
        assert ready["params"]["type"] == "gateway.ready"

        ws.send_json(
            {
                "jsonrpc": "2.0",
                "id": 7,
                "method": "session.delete",
                "params": {"session_id": "does-not-exist"},
            }
        )
        reply = ws.receive_json()
        assert reply["id"] == 7

    entries = _entries()
    assert len(entries) == 1
    entry = entries[0]
    assert entry["device_id"] == payload["device_id"]
    assert entry["device_name"] == "Pixel 9"
    assert entry["action"] == "session.delete"
    assert entry["session_id"] == "does-not-exist"
    assert (tmp_path / "mobile_audit.jsonl").exists()


def test_sensitive_payload_is_not_written(paired, ws_app):
    tmp_path, payload = paired

    with ws_app.websocket_connect(f"/api/ws?token={payload['device_token']}") as ws:
        ws.receive_json()
        ws.send_json(
            {
                "jsonrpc": "2.0",
                "id": 8,
                "method": "secret.respond",
                "params": {"session_id": "s", "value": "super-secret-value"},
            }
        )
        ws.receive_json()

    raw = (tmp_path / "mobile_audit.jsonl").read_text()
    assert "super-secret-value" not in raw
    assert json.loads(raw.splitlines()[0])["detail"] == {"provided": True}


def test_desktop_session_token_is_not_audited(paired, ws_app, monkeypatch):
    from alice_cli import web_server

    tmp_path, _ = paired

    with ws_app.websocket_connect(f"/api/ws?token={web_server._SESSION_TOKEN}") as ws:
        ws.receive_json()
        ws.send_json(
            {
                "jsonrpc": "2.0",
                "id": 9,
                "method": "session.delete",
                "params": {"session_id": "does-not-exist"},
            }
        )
        ws.receive_json()

    assert _entries() == []
    assert not (tmp_path / "mobile_audit.jsonl").exists()


def test_unpaired_token_cannot_connect(ws_app):
    with pytest.raises(Exception) as exc:
        with ws_app.websocket_connect("/api/ws?token=not-a-device-token"):
            pass

    assert getattr(exc.value, "code", None) == 4401
