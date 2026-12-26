"""Agent mode switch (auto | compact | full) — deferred, cache-safe."""

from __future__ import annotations

import pytest

from tui_gateway import server


@pytest.fixture
def cfg(tmp_path, monkeypatch):
    path = tmp_path / ".alice" / "config.yaml"
    monkeypatch.setenv("ALICE_HOME", str(tmp_path / ".alice"))
    monkeypatch.setattr(server, "_alice_home_webhook", tmp_path / ".alice")
    monkeypatch.setattr(server, "_load_cfg", lambda: {"model": {}})
    return path


@pytest.mark.parametrize("value,expected", [
    ("auto", "auto"), ("compact", "compact"), ("full", "full"),
    ("on", "compact"), ("off", "full"),
])
def test_config_set_compact_mode(cfg, monkeypatch, value, expected):
    written = {}

    def _write(key, val):
        written[key] = val

    monkeypatch.setattr(server, "_write_config_key", _write)
    resp = server.handle_request({
        "id": "1", "method": "config.set",
        "params": {"key": "compact_mode", "value": value},
    })
    assert resp["result"]["value"] == value
    assert resp["result"]["scope"] == "next_session"
    assert written == {"model.compact_mode": ("on" if expected == "compact" else "off" if expected == "full" else "auto")}


def test_config_get_compact_mode(monkeypatch):
    monkeypatch.setattr(server, "_load_cfg", lambda: {"model": {"compact_mode": "off"}})
    resp = server.handle_request({"id": "2", "method": "config.get", "params": {"key": "compact_mode"}})
    assert resp["result"]["value"] == "off"


def test_command_dispatch_compactmode(cfg, monkeypatch):
    written = {}
    monkeypatch.setattr(server, "_write_config_key", lambda k, v: written.__setitem__(k, v))
    monkeypatch.setattr(server, "_load_cfg", lambda: {"model": {}})

    status = server.handle_request({
        "id": "3", "method": "command.dispatch",
        "params": {"name": "compactmode", "arg": "status"},
    })
    assert "auto" in status["result"]["output"]

    resp = server.handle_request({
        "id": "4", "method": "command.dispatch",
        "params": {"name": "compactmode", "arg": "full"},
    })
    assert written == {"model.compact_mode": "off"}
    assert "next session" in resp["result"]["output"]
