"""AT-SPI element actions and monitor math (no live accessibility bus)."""

from __future__ import annotations

from tools.computer_use.atspi_backend import ATSPIBackend
from tools.computer_use.backend import UIElement
from tools.computer_use.wayland_backend import WaylandBackend


class _FakeBridge:
    def __init__(self):
        self.calls = []

    def call(self, coro, timeout=10):
        # The real code passes a coroutine; close it and record a marker.
        try:
            coro.close()
        except Exception:
            pass
        self.calls.append("call")
        return None


def _backend():
    b = object.__new__(ATSPIBackend)
    b._bridge = _FakeBridge()
    b._last_elements = []
    b._snapshot_id = 1
    b._screen = None
    b._started = True
    return b


def test_do_action_uses_atspi_for_button():
    b = _backend()
    el = UIElement(
        index=1,
        role="push button",
        label="Close",
        attributes={
            "service": ":1.2",
            "path": "/org/a11y/atspi/accessible/1",
            "actions": ["Click"],
        },
    )
    assert b._do_action(el) is True
    assert b._bridge.calls


def test_do_action_refuses_window_frames():
    b = _backend()
    el = UIElement(
        index=1,
        role="frame",
        label="Window",
        attributes={
            "service": ":1.2",
            "path": "/org/a11y/atspi/accessible/1",
            "actions": ["page.save"],
        },
    )
    assert b._do_action(el) is False


def test_window_on_monitor_uses_center():
    assert WaylandBackend._window_on_monitor(
        {"at": [100, 100], "size": [200, 100]}, 0, 0, 1920, 1200
    ) is True
    assert WaylandBackend._window_on_monitor(
        {"at": [2000, 100], "size": [200, 100]}, 0, 0, 1920, 1200
    ) is False
