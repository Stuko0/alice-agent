"""`browser.act` forwards panel chrome actions to the surface.

Regression: the handler splatted `params` (which contains `action` itself) as
kwargs, so `surface_act(action, action=...)` raised TypeError and EVERY panel
navigation failed with 4028 while the browser stayed on about:blank.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import tui_gateway.server as server  # noqa: E402


def _call(method: str, **params) -> dict:
    return server.dispatch({"jsonrpc": "2.0", "id": 1, "method": method, "params": params})


def test_navigate_passes_the_url_once(monkeypatch):
    seen: dict = {}

    def fake_surface_act(action, **kwargs):
        seen["action"] = action
        seen["kwargs"] = kwargs

        return {"success": True, "data": {}}

    monkeypatch.setattr("tools.browser_surface.surface_act", fake_surface_act)

    response = _call("browser.act", action="navigate", url="https://example.com")

    assert response["result"] == {"success": True, "data": {}}
    assert seen["action"] == "navigate"
    # No `action` keyword leaked into the surface call.
    assert seen["kwargs"] == {"url": "https://example.com"}


def test_surface_errors_become_rpc_errors(monkeypatch):
    monkeypatch.setattr(
        "tools.browser_surface.surface_act",
        lambda action, **kwargs: {"success": False, "error": "nope"},
    )

    response = _call("browser.act", action="back")

    assert response["error"]["code"] == 4029
    assert "nope" in response["error"]["message"]


def test_missing_action_is_rejected(monkeypatch):
    response = _call("browser.act")

    assert response["error"]["code"] == 4027
