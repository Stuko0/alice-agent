"""Wayland monitor selection and HiDPI logical-pixel resizing."""

from __future__ import annotations

import io
from unittest.mock import patch

from PIL import Image

from tools.computer_use import wayland_backend as wb


def _png(width: int, height: int) -> bytes:
    img = Image.new("RGB", (width, height), (10, 20, 30))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def test_monitor_for_prefers_explicit_then_focused():
    b = wb.WaylandBackend()
    monitors = [
        {"name": "eDP-1", "focused": False, "width": 1920, "height": 1200, "scale": 1},
        {"name": "HDMI-A-1", "focused": True, "width": 2560, "height": 1440, "scale": 1},
    ]
    with patch.object(b, "_monitors", return_value=monitors):
        assert b._monitor_for("eDP-1")["name"] == "eDP-1"
        assert b._monitor_for(None)["name"] == "HDMI-A-1"
        assert b._monitor_for("hdmi")["name"] == "HDMI-A-1"


def test_hidpi_capture_is_resized_to_logical_pixels():
    b = wb.WaylandBackend()
    physical = _png(3840, 2160)

    def fake_run(argv, timeout):
        argv[-1] and open(argv[-1], "wb").write(physical)

        class R:
            returncode = 0
            stdout = ""
            stderr = ""

        return R()

    with patch.object(wb, "_run", side_effect=fake_run):
        png, size = b._capture_png(
            None,
            {"name": "eDP-1", "width": 3840, "height": 2160, "scale": 2},
        )

    assert png is not None
    assert size == (1920, 1080)
