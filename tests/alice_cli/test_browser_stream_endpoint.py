"""Auth/availability tests for the desktop browser stream proxy."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))


def test_stream_url_is_loopback_and_tokenised_when_bound():
    from alice_cli import web_server

    original_host = getattr(web_server.app.state, "bound_host", None)
    original_port = getattr(web_server.app.state, "bound_port", None)
    try:
        web_server.app.state.bound_host = "0.0.0.0"
        web_server.app.state.bound_port = 4321

        url = web_server.browser_stream_url()

        assert url.startswith("ws://127.0.0.1:4321/api/browser/stream?token=")
        assert web_server._SESSION_TOKEN in url
    finally:
        web_server.app.state.bound_host = original_host
        web_server.app.state.bound_port = original_port


def test_stream_url_is_empty_before_the_server_binds():
    from alice_cli import web_server

    original = getattr(web_server.app.state, "bound_port", None)
    try:
        web_server.app.state.bound_port = 0
        assert web_server.browser_stream_url() == ""
    finally:
        web_server.app.state.bound_port = original


def test_stream_endpoint_requires_the_session_token():
    from starlette.testclient import TestClient
    from starlette.websockets import WebSocketDisconnect

    from alice_cli import web_server

    client = TestClient(web_server.app)
    with pytest.raises(WebSocketDisconnect) as exc:
        with client.websocket_connect("/api/browser/stream"):
            pass

    assert exc.value.code == 4401


def test_stream_endpoint_reports_no_surface(monkeypatch):
    from starlette.testclient import TestClient
    from starlette.websockets import WebSocketDisconnect

    from alice_cli import web_server

    # Auth + peer guards are covered by their own tests; focus the surface gate.
    monkeypatch.setattr(web_server, "_ws_auth_ok", lambda ws: True)
    monkeypatch.setattr(web_server, "_ws_request_is_allowed", lambda ws: True)
    monkeypatch.setattr(
        "tools.browser_surface.surface_status",
        lambda: {"success": True, "stream_ws": ""},
    )

    client = TestClient(web_server.app)
    with pytest.raises(WebSocketDisconnect) as exc:
        with client.websocket_connect("/api/browser/stream"):
            pass

    assert exc.value.code == 4404
