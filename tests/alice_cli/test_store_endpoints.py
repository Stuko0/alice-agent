"""Tests for the unified Store API (bundles catalog + apply/revert)."""

import pytest


def _client():
    try:
        from starlette.testclient import TestClient
    except ImportError:
        pytest.skip("fastapi/starlette not installed")
    import alice_state
    from alice_constants import get_alice_home
    from alice_cli.web_server import app, _SESSION_HEADER_NAME, _SESSION_TOKEN

    client = TestClient(app)
    client.headers[_SESSION_HEADER_NAME] = _SESSION_TOKEN
    alice_state.DEFAULT_DB_PATH = get_alice_home() / "state.db"
    return client


class TestStoreEndpoints:
    @pytest.fixture(autouse=True)
    def _setup(self, _isolate_alice_home):
        self.client = _client()

    def test_catalog_lists_bundles_plugins_and_mcp(self):
        r = self.client.get("/api/store/catalog")
        assert r.status_code == 200
        body = r.json()
        assert {"bundles", "plugins", "mcp"} <= set(body)
        assert any(b["id"] == "personal" for b in body["bundles"])
        assert all("applied" in b for b in body["bundles"])

    def test_apply_and_revert_bundle_roundtrip(self):
        r = self.client.post("/api/store/bundles/apply", json={"preset": "researcher"})
        assert r.status_code == 200 and r.json()["ok"] is True

        body = self.client.get("/api/store/catalog").json()
        researcher = next(b for b in body["bundles"] if b["id"] == "researcher")
        assert researcher["applied"] is True

        r = self.client.post("/api/store/bundles/revert", json={"preset": "researcher"})
        assert r.status_code == 200 and r.json()["ok"] is True

        body = self.client.get("/api/store/catalog").json()
        researcher = next(b for b in body["bundles"] if b["id"] == "researcher")
        assert researcher["applied"] is False

    def test_unknown_bundle_returns_404(self):
        r = self.client.post("/api/store/bundles/apply", json={"preset": "nope"})
        assert r.status_code == 404
