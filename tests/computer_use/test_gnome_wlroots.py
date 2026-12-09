"""GNOME Introspect parsing and wlroots toplevel parsing."""

from __future__ import annotations

from tools.computer_use.gnome_backend import GNOMBackend, parse_introspect_windows
from tools.computer_use.wlroots_backend import WlrootsBackend, parse_toplevel_list


def test_parse_introspect_windows_flattens_variants():
    payload = {
        42: {
            "app-id": "firefox",
            "title": "Mozilla Firefox",
            "x": 10,
            "y": 20,
            "width": 1200,
            "height": 800,
            "pid": 1234,
            "is-hidden": False,
            "has-focus": True,
        }
    }
    windows = parse_introspect_windows(payload)
    assert len(windows) == 1
    w = windows[0]
    assert w["id"] == 42
    assert w["class"] == "firefox"
    assert w["bounds"] == (10, 20, 1200, 800)
    assert w["focused"] is True


def test_parse_introspect_windows_handles_empty_and_bad():
    assert parse_introspect_windows({}) == []
    assert parse_introspect_windows(None) == []


def test_gnome_capabilities():
    caps = GNOMBackend().capabilities()
    assert caps["backend"] == "gnome"
    assert caps["fullscreen"] is True
    assert caps["background_input"] is False


def test_parse_toplevel_list_plain_text():
    text = "0xabc firefox Mozilla Firefox\n123 kitty Terminal"
    windows = parse_toplevel_list(text)
    assert windows[0]["id"] == "0xabc"
    assert windows[0]["app-id"] == "firefox"
    assert windows[0]["title"] == "Mozilla Firefox"
    assert windows[1]["app-id"] == "kitty"


def test_parse_toplevel_list_json():
    text = '[{"id": "0x1", "app-id": "app", "title": "T"}]'
    assert parse_toplevel_list(text)[0]["app-id"] == "app"


def test_wlroots_capabilities():
    caps = WlrootsBackend().capabilities()
    assert caps["backend"] == "wlroots"
    assert caps["input"] == "ydotool"
