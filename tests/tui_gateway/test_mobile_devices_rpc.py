"""Mobile pairing/device RPCs surfaced in the desktop's Settings → Mobile view."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import tui_gateway.server as server  # noqa: E402
from alice_cli import device_pairing as dp  # noqa: E402


@pytest.fixture(autouse=True)
def temp_home(tmp_path, monkeypatch):
    monkeypatch.setenv("ALICE_HOME", str(tmp_path))
    dp.reset_rate_limits()
    return tmp_path


def _call(method, **params):
    resp = server.dispatch({"jsonrpc": "2.0", "id": 1, "method": method, "params": params})
    assert resp is not None, f"{method} was scheduled instead of answered inline"
    assert "error" not in resp, resp.get("error")
    return resp["result"]


def _call_err(method, **params):
    resp = server.dispatch({"jsonrpc": "2.0", "id": 1, "method": method, "params": params})
    assert resp is not None
    return resp.get("error")


def test_methods_are_registered():
    for name in ("pair.create", "devices.list", "devices.revoke", "devices.audit"):
        assert name in server._methods
        assert name not in server._LONG_HANDLERS


def test_pair_create_returns_a_code_link_and_qr(tmp_path):
    result = _call("pair.create", label="Pixel 9", ttl=120)

    assert len(result["code"]) == dp.CODE_LEN
    assert result["expires_at"] > 0
    assert result["label"] == "Pixel 9"
    assert result["link"].startswith("alice://pair?v=1&")
    assert f"code={result['code']}" in result["link"]
    assert result["qr"].startswith("data:image/svg+xml;base64,")
    assert {"host", "port", "tls", "reachable", "warning"} <= set(result)


def test_pair_create_warns_when_the_bind_is_loopback(tmp_path):
    (tmp_path / "dashboard.port").write_text('{"host": "127.0.0.1", "port": 9119}')

    result = _call("pair.create")

    assert result["reachable"] is False
    assert result["warning"]


def test_pair_create_honours_an_explicit_target(tmp_path):
    result = _call("pair.create", host="alice.example.ts.net", port=9443, tls=True)

    assert result["host"] == "alice.example.ts.net"
    assert result["port"] == 9443
    assert result["tls"] is True
    assert "host=alice.example.ts.net" in result["link"]
    assert "tls=1" in result["link"]


def test_created_code_is_redeemable(tmp_path):
    code = _call("pair.create")["code"]

    payload, error = dp.redeem_pairing(code, device_name="Pixel")

    assert not error and payload["device_token"]


def test_devices_list_and_revoke(tmp_path):
    payload, _ = dp.redeem_pairing(dp.create_pairing()["code"], device_name="Pixel")

    listed = _call("devices.list")["devices"]
    assert [d["id"] for d in listed] == [payload["device_id"]]

    assert _call("devices.revoke", device_id=payload["device_id"])["revoked"] is True
    assert _call("devices.list")["devices"] == []


def test_revoke_requires_a_device_id():
    error = _call_err("devices.revoke")

    assert error and error["code"] == 4012


def test_audit_is_empty_before_any_activity(tmp_path):
    result = _call("devices.audit")

    assert result["entries"] == []
    assert result["stats"] == {"total": 0, "by_action": {}, "by_device": {}}


def test_audit_returns_recorded_actions(tmp_path):
    from alice_cli import mobile_audit

    mobile_audit.record_request(
        {"id": "dev_1", "name": "Pixel"},
        {"method": "prompt.submit", "params": {"text": "hola"}},
    )

    result = _call("devices.audit", device_id="dev_1")

    assert [e["action"] for e in result["entries"]] == ["prompt"]
    assert result["stats"]["by_device"] == {"Pixel": 1}
