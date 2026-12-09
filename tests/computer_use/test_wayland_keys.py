"""Wayland key combos: wtype keysyms and ydotool keycodes."""

from __future__ import annotations

from unittest.mock import patch

from tools.computer_use import wayland_backend as wb


def test_normalize_keys_aliases():
    assert wb._normalize_keys("ctrl+shift+t") == ["ctrl", "shift", "t"]
    assert wb._normalize_keys("command+s") == ["ctrl", "s"]
    assert wb._normalize_keys("windows+e") == ["super", "e"]


def test_wtype_uses_keysym_names():
    calls = []

    def fake_run(argv, timeout):
        calls.append(argv)

        class R:
            returncode = 0
            stdout = ""
            stderr = ""

        return R()

    with patch.object(wb.shutil, "which", side_effect=lambda b: "/usr/bin/wtype" if b == "wtype" else None), \
         patch.object(wb, "_run", side_effect=fake_run):
        res = wb.WaylandBackend().key("ctrl+return")

    assert res.ok is True
    assert calls == [["wtype", "-M", "CTRL", "-k", "Return", "-m", "CTRL"]]


def test_ydotool_uses_keycodes_in_press_release_order():
    calls = []

    def fake_run(argv, timeout):
        calls.append(argv)

        class R:
            returncode = 0
            stdout = ""
            stderr = ""

        return R()

    with patch.object(wb.shutil, "which", side_effect=lambda b: "/usr/bin/ydotool" if b == "ydotool" else None), \
         patch.object(wb, "_run", side_effect=fake_run):
        res = wb.WaylandBackend().key("ctrl+s")

    assert res.ok is True
    assert calls[0][0] == "ydotool"
    assert calls[0][1] == "key"
    assert "29:1" in calls[0]  # ctrl down
    assert "31:1" in calls[0]  # s down
    assert calls[0][-2:] == ["31:0", "29:0"]


def test_keymap_covers_special_keys():
    for key in ("return", "escape", "tab", "backspace", "pageup", "pagedown", "f12"):
        assert key in wb._KEYSYM_NAMES
        assert wb._KEYSYM_NAMES[key]
