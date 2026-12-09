"""KWin backend command construction and availability."""

from __future__ import annotations

from unittest.mock import patch

from tools.computer_use import kwin_backend as kb


def test_kwin_available_requires_kde_and_kdotool(monkeypatch):
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", "Hyprland")
    with patch.object(kb.shutil, "which", return_value="/usr/bin/kdotool"):
        assert kb.kwin_available() is False
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", "KDE")
    with patch.object(kb.shutil, "which", return_value=None):
        assert kb.kwin_available() is False
    with patch.object(kb.shutil, "which", return_value="/usr/bin/kdotool"):
        assert kb.kwin_available() is True


def test_click_moves_pointer_and_clicks():
    calls = []

    def fake_run(argv, timeout=15):
        calls.append(argv)

        class R:
            returncode = 0
            stdout = ""
            stderr = ""

        return R()

    b = kb.KWinBackend()
    with patch.object(kb, "_run", side_effect=fake_run):
        res = b.click(x=100, y=200)
    assert res.ok is True
    assert ["kdotool", "mousemove", "100", "200"] in calls
    assert ["kdotool", "click", "1"] in calls


def test_key_uses_kdotool_combo():
    calls = []

    def fake_run(argv, timeout=15):
        calls.append(argv)

        class R:
            returncode = 0
            stdout = ""
            stderr = ""

        return R()

    b = kb.KWinBackend()
    with patch.object(kb, "_run", side_effect=fake_run):
        res = b.key("ctrl+s")
    assert res.ok is True
    assert calls == [["kdotool", "key", "ctrl+s"]]


def test_window_ids_parses_lines():
    class R:
        returncode = 0
        stdout = "123\n456\n"
        stderr = ""

    b = kb.KWinBackend()
    with patch.object(kb, "_run", return_value=R()):
        assert b._window_ids() == ["123", "456"]
