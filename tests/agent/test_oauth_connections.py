"""Tests for OAuth connection store (PKCE, scopes, least privilege)."""

import json

import pytest

from agent.oauth_connections import ConnectionStore, resolve_scopes


def test_resolve_scopes_least_privilege():
    assert resolve_scopes("google", ["gmail_read", "bigquery"]) == [
        "https://www.googleapis.com/auth/gmail.readonly",
        "https://www.googleapis.com/auth/bigquery",
    ]
    assert len(resolve_scopes("google", ["all"])) > 5
    with pytest.raises(ValueError, match="Unknown capability"):
        resolve_scopes("google", ["nope"])


def test_connection_store_flow(tmp_path, monkeypatch):
    monkeypatch.setenv("ALICE_HOME", str(tmp_path / "alice"))
    store = ConnectionStore("google")
    secret = tmp_path / "client_secret.json"
    secret.write_text(json.dumps({"installed": {"client_id": "cid", "client_secret": "csec"}}))
    store.configure_client_secret(str(secret))
    assert store.status()["client_configured"] is True

    auth = store.authorization_url(["gmail_read"])
    assert "code_challenge=S256" not in auth["auth_url"]
    assert "code_challenge_method=S256" in auth["auth_url"]
    pending = json.loads(store.pending_path.read_text())
    assert pending["verifier"] and pending["state"]

    # Simulate token exchange (offline so no real network call)
    import agent.oauth_connections as mod

    monkeypatch.setattr(
        mod,
        "_post_form",
        lambda url, fields: {"access_token": "tok", "refresh_token": "ref", "expires_in": 3600},
    )
    info = store.exchange_code(f"http://localhost:1/?code=abc&state={pending['state']}")
    assert info["authorized"] is True
    assert store.access_token(["gmail_read"]) == "tok"
    with pytest.raises(PermissionError, match="missing scopes"):
        store.access_token(["bigquery"])

    store.revoke()
    assert store.status()["authorized"] is False
