"""Native Windows backend is import-safe and its non-UIA paths are testable."""

from __future__ import annotations

import sys

import pytest

from tools.computer_use.backend import UIElement
from tools.computer_use.windows_backend import (
    WindowsBackend,
    _sendkeys_combo,
    windows_backend_available,
)


def test_sendkeys_translation():
    assert _sendkeys_combo("ctrl+s") == "{Ctrl}s"
    assert _sendkeys_combo("ctrl+shift+t") == "{Ctrl}{Shift}t"
    assert _sendkeys_combo("return") == "{Enter}"
    assert _sendkeys_combo("f5") == "{F5}"


@pytest.mark.skipif(
    sys.platform == "win32",
    reason="the native backend is available on Windows, so 'unavailable' cannot be asserted there",
)
def test_windows_backend_unavailable_off_windows():
    assert windows_backend_available() is False


def test_capabilities_describe_uia_and_sendinput():
    caps = WindowsBackend().capabilities()
    assert caps["platform"] == "win32"
    assert caps["element_source"] == "uia"
    assert caps["input"] == "sendinput"
    assert caps["native_value"] is True


def test_coordinate_click_uses_sendinput(monkeypatch):
    b = WindowsBackend()
    calls = []
    monkeypatch.setattr(b, "_send_mouse", lambda x, y, button, down: calls.append((x, y, button, down)))
    res = b.click(x=42, y=99)
    assert res.ok is True
    assert calls == [(42, 99, "left", True), (42, 99, "left", False)]


def test_element_click_uses_element_center(monkeypatch):
    b = WindowsBackend()
    b._last_elements = [UIElement(index=1, role="Button", label="OK", bounds=(10, 20, 60, 40))]
    b._origin = (5, 7)
    calls = []
    monkeypatch.setattr(b, "_send_mouse", lambda x, y, button, down: calls.append((x, y)))
    b.click(element=1)
    assert calls[0] == (5 + 40, 7 + 40)
