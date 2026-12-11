"""GitHub Copilot desktop onboarding: no-install device-code sign-in.

Regression for the new-user path: the featured "GitHub Copilot" row in the
desktop onboarding pointed at ``copilot-acp``, which shells out to the
external Copilot CLI. A fresh install has no ``copilot`` binary, so the row
was a dead end. The featured row now uses the native ``copilot`` provider,
whose device-code flow Alice runs itself and whose token lands in
``COPILOT_GITHUB_TOKEN`` — no extra install, no API key.
"""

from __future__ import annotations

import time
from unittest.mock import patch

from fastapi.testclient import TestClient

from alice_cli import web_server
from alice_cli.web_server import _SESSION_TOKEN, app

client = TestClient(app)
HEADERS = {"X-Alice-Session-Token": _SESSION_TOKEN}


def test_featured_accounts_provider_needs_no_install():
    catalog = web_server._build_oauth_catalog()

    assert catalog[0]["id"] == "copilot"
    assert catalog[0]["flow"] == "device_code"

    acp = next(p for p in catalog if p["id"] == "copilot-acp")
    assert acp["flow"] == "external"
    assert catalog.index(acp) > 0


def test_copilot_start_returns_a_user_code_and_spawns_the_poller():
    device = {
        "device_code": "device-123",
        "user_code": "ABCD-1234",
        "verification_uri": "https://github.com/login/device",
        "expires_in": 900,
        "interval": 5,
    }

    with patch(
        "alice_cli.copilot_auth.request_device_code", return_value=device
    ), patch.object(web_server, "_copilot_device_poller", return_value=None) as poller:
        resp = client.post("/api/providers/oauth/copilot/start", headers=HEADERS)

    assert resp.status_code == 200
    body = resp.json()
    assert body["flow"] == "device_code"
    assert body["user_code"] == "ABCD-1234"
    assert body["verification_url"] == "https://github.com/login/device"
    poller.assert_called_once()


def test_copilot_poller_saves_the_token_and_marks_the_session_approved(monkeypatch):
    sid, sess = web_server._new_oauth_session("copilot", "device_code")
    sess["device_code"] = "device-123"
    sess["interval"] = 1
    sess["expires_at"] = time.time() + 60

    saved: dict[str, str] = {}

    def _save(key, value):
        saved[key] = value

    with patch("time.sleep", return_value=None), patch(
        "alice_cli.copilot_auth.poll_device_token",
        return_value={"access_token": "gho_token"},
    ), patch(
        "alice_cli.copilot_auth.validate_copilot_token", return_value=(True, "OK")
    ), patch(
        "alice_cli.copilot_auth.get_copilot_api_token", return_value=("api-token", None)
    ), patch(
        "alice_cli.config.save_env_value", side_effect=_save
    ):
        web_server._copilot_device_poller(sid)

    assert saved.get("COPILOT_GITHUB_TOKEN") == "gho_token"
    assert sess["status"] == "approved"


def test_copilot_poller_surfaces_a_rejected_token(monkeypatch):
    sid, sess = web_server._new_oauth_session("copilot", "device_code")
    sess["device_code"] = "device-123"
    sess["interval"] = 1
    sess["expires_at"] = time.time() + 60

    with patch("time.sleep", return_value=None), patch(
        "alice_cli.copilot_auth.poll_device_token",
        return_value={"access_token": "ghp_classic"},
    ), patch(
        "alice_cli.copilot_auth.validate_copilot_token",
        return_value=(False, "Classic PATs are not supported"),
    ), patch(
        "alice_cli.config.save_env_value"
    ) as save:
        web_server._copilot_device_poller(sid)

    assert sess["status"] == "error"
    assert "not supported" in (sess["error_message"] or "")
    save.assert_not_called()
