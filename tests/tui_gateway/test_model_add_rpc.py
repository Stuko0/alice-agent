"""`model.add` JSON-RPC and `/api/model/add` REST parity."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import tui_gateway.server as server  # noqa: E402


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("ALICE_HOME", str(tmp_path))
    (tmp_path / "config.yaml").write_text(
        yaml.safe_dump(
            {
                "providers": {
                    "ccode": {
                        "name": "CCode",
                        "base_url": "https://api.ccode.si/v1",
                        "key_env": "CCODE_API_KEY",
                        "models": {},
                    }
                }
            }
        )
    )
    return tmp_path


def _call(method, **params):
    resp = server.dispatch({"jsonrpc": "2.0", "id": 1, "method": method, "params": params})
    assert resp is not None
    return resp


def test_method_is_registered():
    assert "model.add" in server._methods
    assert "model.add" not in server._LONG_HANDLERS


def test_declares_a_model():
    resp = _call("model.add", provider="ccode", model="glm-5.4")

    assert "error" not in resp, resp.get("error")
    assert resp["result"] == {"provider": "ccode", "model": "glm-5.4", "added": True}


def test_rejects_blank_arguments():
    resp = _call("model.add", provider="ccode")

    assert resp["error"]["code"] == 4012


def test_unknown_provider_is_reported():
    resp = _call("model.add", provider="nope", model="m")

    assert resp["error"]["code"] == 4012
    assert "unknown provider" in resp["error"]["message"]


def test_rest_endpoint_matches_the_rpc(isolated):
    from starlette.testclient import TestClient

    from alice_cli import web_server

    client = TestClient(web_server.app)
    headers = {"Authorization": f"Bearer {web_server._SESSION_TOKEN}"}

    ok = client.post(
        "/api/model/add", json={"provider": "ccode", "model": "glm-5.3"}, headers=headers
    )
    assert ok.status_code == 200, ok.text
    assert ok.json() == {"ok": True, "provider": "ccode", "model": "glm-5.3", "added": True}

    bad = client.post("/api/model/add", json={"provider": "nope", "model": "m"}, headers=headers)
    assert bad.status_code == 400
