"""Regression tests for the failure modes observed in session 20261209_165404_86d086."""

from __future__ import annotations

import asyncio
import base64
import json
from unittest.mock import MagicMock

import pytest

from tools.computer_use.atspi_backend import ATSPIBackend
from tools.computer_use.backend import ActionResult, CaptureResult, UIElement
from tools.computer_use.wayland_backend import WaylandBackend


class _FakeBridge:
    def __init__(self, timeout: bool = False):
        self.calls = 0
        self.timeout = timeout

    def call(self, coro, timeout=10):
        self.calls += 1
        try:
            coro.close()
        except Exception:
            pass
        if self.timeout:
            raise TimeoutError()
        return []


class _FakeScreen:
    def __init__(self):
        self.capture_calls = []

    def capture(self, **kwargs):
        self.capture_calls.append(kwargs)
        return CaptureResult(
            mode="vision", width=1920, height=1080,
            png_b64="aGVsbG8=", image_mime_type="image/png",
            capabilities={"backend": "wayland"},
        )

    def _active_window(self):
        return {"class": "zen"}

    def _clients(self):
        return [{"class": "zen", "at": [0, 0], "size": [100, 100], "address": "0x1"}]


def _atspi(timeout: bool = False):
    b = object.__new__(ATSPIBackend)
    b._bridge = _FakeBridge(timeout)
    b._screen = _FakeScreen()
    b._snapshot_id = 1
    b._last_elements = []
    b._snapshot_cache = ()
    b._started = True
    b._dbus_semaphore = asyncio.Semaphore(4)
    return b


def test_vision_capture_skips_atspi_snapshot():
    b = _atspi()
    cap = b.capture(mode="vision", app="screen")
    assert cap.png_b64
    assert b._bridge.calls == 0  # the 20s timeout came from this needless walk


def test_snapshot_timeout_degrades_with_warning():
    b = _atspi(timeout=True)
    cap = b.capture(mode="som", app="screen")
    assert cap.png_b64
    assert cap.elements == []
    assert "timed out" in cap.capabilities["snapshot_warning"]


def test_wtype_super_uses_logo_modifier(monkeypatch):
    import tools.computer_use.wayland_backend as wb

    b = object.__new__(WaylandBackend)
    b._last_elements = []
    b._snapshot_id = 1
    b._last_capture_error = ""
    commands = []

    def fake_run(argv, timeout):
        commands.append(argv)
        return MagicMock(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(wb, "_run", fake_run)
    monkeypatch.setattr(wb.shutil, "which", lambda name: "/usr/bin/wtype" if name == "wtype" else None)
    monkeypatch.setattr(wb, "_input_injector", lambda: "ydotool")
    monkeypatch.setattr(wb, "_keyboard_injector", lambda: "wtype")
    result = b.key("super")
    assert result.ok is True
    assert "-M" in commands[0] and "logo" in commands[0]
    assert "SUPER" not in commands[0]


def test_wtype_failure_reports_stderr_not_fake_success(monkeypatch):
    import tools.computer_use.wayland_backend as wb

    b = object.__new__(WaylandBackend)
    b._last_elements = []
    b._snapshot_id = 1
    b._last_capture_error = ""

    def fake_run(argv, timeout):
        return MagicMock(returncode=1, stdout="", stderr="invalid modifier")

    monkeypatch.setattr(wb, "_run", fake_run)
    monkeypatch.setattr(wb.shutil, "which", lambda name: "/usr/bin/wtype" if name == "wtype" else None)
    result = b.key("return")
    assert result.ok is False
    assert "invalid modifier" in result.message
    assert "sent return" not in result.message


def test_ydotool_crash_falls_back_to_wtype(monkeypatch):
    import tools.computer_use.wayland_backend as wb

    b = object.__new__(WaylandBackend)
    b._last_elements = []
    b._snapshot_id = 1
    b._last_capture_error = ""

    def fake_run(argv, timeout):
        if argv[0] == "ydotool":
            return MagicMock(returncode=-6, stdout="", stderr="*** stack smashing detected ***")
        return MagicMock(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(wb, "_run", fake_run)
    monkeypatch.setattr(wb.shutil, "which", lambda name: "/usr/bin/" + name)
    monkeypatch.setattr(wb, "_input_injector", lambda: "ydotool")
    monkeypatch.setattr(wb, "_keyboard_injector", lambda: "wtype")
    result = b.key("super")
    assert result.ok is True
    assert result.meta["injector"] == "wtype"


def test_stale_element_index_is_rejected(monkeypatch):
    import tools.computer_use.wayland_backend as wb

    b = object.__new__(WaylandBackend)
    b._last_elements = [
        UIElement(index=1, role="AXWindow", label="old", bounds=(0, 0, 10, 10),
                  element_token="wayland|1|0")
    ]
    b._snapshot_id = 5
    b._last_capture_error = ""
    monkeypatch.setattr(wb.shutil, "which", lambda name: None)
    result = b.click(element=1)
    assert result.ok is False
    assert "not in the current snapshot" in result.message


def test_capture_error_preserves_grim_stderr(monkeypatch):
    import tools.computer_use.wayland_backend as wb

    b = object.__new__(WaylandBackend)
    b._started = True
    b._last_elements = []
    b._snapshot_id = 1
    b._last_capture_error = ""
    monkeypatch.setattr(wb, "_GRIM_TIMEOUT_S", 1)
    monkeypatch.setattr(wb, "_run", lambda argv, timeout: MagicMock(
        returncode=1, stdout="", stderr="unknown output 'DP-1'"
    ))
    png, size = b._capture_png({"at": [0, 0], "size": [100, 100]})
    assert png is None
    assert "unknown output" in b._last_capture_error


def test_tool_error_includes_exception_type(monkeypatch):
    from tools.computer_use import tool as cu

    class _Broken:
        def capture(self, **kwargs):
            raise TimeoutError()

    monkeypatch.setattr(cu, "_get_backend", lambda: _Broken())
    result = cu.handle_computer_use({"action": "capture", "mode": "vision"})
    assert "TimeoutError" in result
    assert 'capture failed: "' not in result


def test_post_action_verification_reports_change(monkeypatch):
    from tools.computer_use import tool as cu
    from tools.computer_use.backend import ActionResult, CaptureResult

    class _Backend:
        def __init__(self):
            self._last_capture_png = "AAAA"
            self._last_app = "Zen"
            self._last_capture_args = {"app": "Zen"}
            self.frames = ["BBBB", "BBBB", "BBBB"]

        def capture(self, **kwargs):
            return CaptureResult(
                mode=kwargs.get("mode", "vision"), width=100, height=100,
                png_b64=self.frames.pop(0), capabilities={},
            )

        def list_apps(self):
            return []

    b = _Backend()
    monkeypatch.setattr(cu, "_should_route_through_aux_vision", lambda: False)
    out = cu.handle_computer_use(
        {"action": "click", "x": 5, "y": 5, "capture_after": True},
    )
    # handle_computer_use resolves its own backend; verify the helper directly.
    res = ActionResult(ok=True, action="click", message="ok")
    cap = cu._verify_action(b, res)
    assert cap is not None
    assert res.meta["verified"]["changed"] is True
    assert res.meta["verified"]["stable"] is True


def test_region_capture_passes_geometry(monkeypatch):
    import tools.computer_use.wayland_backend as wb

    b = object.__new__(WaylandBackend)
    b._started = True
    b._last_elements = []
    b._snapshot_id = 1
    b._last_capture_error = ""
    calls = []

    def fake_capture_png(target, monitor=None, region=None):
        calls.append(region)
        return b"png", (100, 80)

    monkeypatch.setattr(b, "_capture_png", fake_capture_png)
    cap = b.capture(mode="vision", region={"x": 10, "y": 20, "width": 100, "height": 80})
    assert calls == [{"x": 10, "y": 20, "width": 100, "height": 80}]
    assert cap.width == 100 and cap.height == 80


def test_window_lifecycle_actions(monkeypatch):
    from tools.computer_use import tool as cu
    from tools.computer_use.backend import ActionResult

    class _Backend:
        def __init__(self):
            self.calls = []

        def list_windows(self):
            return [{"address": "0x1", "class": "Zen", "title": "Search Console"}]

        def close_window(self, window):
            self.calls.append(("close", window))
            return ActionResult(ok=True, action="close_window", message="closed")

        def move_window(self, window, x, y):
            self.calls.append(("move", window, x, y))
            return ActionResult(ok=True, action="move_window", message="moved")

        def resize_window(self, window, width, height):
            self.calls.append(("resize", window, width, height))
            return ActionResult(ok=True, action="resize_window", message="resized")

    b = _Backend()
    monkeypatch.setattr(cu, "_get_backend", lambda: b)
    assert '"found": true' in cu.handle_computer_use({"action": "wait_for_window", "app": "zen"})
    cu.handle_computer_use({"action": "close_window", "window": "0x1"})
    cu.handle_computer_use({"action": "move_window", "window": "0x1", "x": 10, "y": 20})
    cu.handle_computer_use({"action": "resize_window", "window": "0x1", "width": 100, "height": 80})
    assert b.calls == [("close", "0x1"), ("move", "0x1", 10, 20), ("resize", "0x1", 100, 80)]


def test_clipboard_paste_for_long_text(monkeypatch):
    import tools.computer_use.wayland_backend as wb

    b = object.__new__(WaylandBackend)
    b._last_elements = []
    b._snapshot_id = 1
    b._last_capture_error = ""
    import alice_cli.config as cfg

    monkeypatch.setattr(
        cfg, "load_config_readonly",
        lambda: {"computer_use": {"clipboard_paste": True, "type_chunk_chars": 200}},
    )
    monkeypatch.setattr(wb.shutil, "which", lambda name: "/usr/bin/wl-copy" if name == "wl-copy" else None)
    monkeypatch.setattr(wb.subprocess, "run", lambda *a, **kw: MagicMock(returncode=0, stdout="", stderr=""))
    keyed = []
    monkeypatch.setattr(b, "key", lambda keys: keyed.append(keys) or ActionResult(ok=True, action="key", message="ok"))
    res = b.type_text("x" * 400)
    assert res.ok is True
    assert keyed == ["ctrl+v"]
    assert "pasted" in res.message


def test_perception_merges_and_deduplicates(monkeypatch):
    from tools.computer_use import perception

    a = UIElement(index=1, role="push button", label="Save", bounds=(10, 10, 80, 30),
                  attributes={"source": "atspi"}, element_token="a")
    b = UIElement(index=1, role="icon", label="Save", bounds=(12, 12, 78, 28),
                  attributes={"source": "omniparser"}, element_token="b")
    c = UIElement(index=1, role="text", label="Query", bounds=(10, 60, 200, 30),
                  attributes={"source": "ocr"}, element_token="c")
    merged = perception.merge_elements([a], [b, c])
    assert len(merged) == 2
    assert merged[0].label == "Save" and merged[0].attributes["source"] == "atspi"
    assert [el.index for el in merged] == [1, 2]


def test_grounding_parses_normalized_coordinates():
    from plugins.grounding.openai_compatible import _parse_coords

    assert _parse_coords('{"x": 500, "y": 250, "label": "Save"}') == (500, 250, "Save")
    assert _parse_coords("not json") is None
    assert _parse_coords('{"x": "bad", "y": 1}') is None


def test_reflection_added_when_nothing_changed(monkeypatch):
    from tools.computer_use import tool as cu
    from tools.computer_use.backend import ActionResult, CaptureResult

    class _B:
        def __init__(self):
            self._last_capture_png = base64.b64encode(b"AAAA").decode()
            self._last_app = "Demo"
            self._last_capture_args = {"app": "Demo"}

        def capture(self, **kwargs):
            return CaptureResult(mode="vision", width=100, height=100,
                                 png_b64=base64.b64encode(b"AAAA").decode(),
                                 capabilities={})

    b = _B()
    res = ActionResult(ok=True, action="click")
    cu._verify_action(b, res)
    assert res.meta["verified"]["changed"] is False
    assert "reflection" in res.meta["verified"]
    assert "ground" in res.meta["verified"]["reflection"]


def test_grounding_is_a_plugin_category():
    from plugins.grounding import (
        discover_grounding_providers,
        get_grounding_provider,
    )

    names = [name for name, _, _ in discover_grounding_providers()]
    assert "openai_compatible" in names
    provider = get_grounding_provider("openai_compatible")
    assert provider is not None and provider.name == "openai_compatible"
    assert hasattr(provider, "ground") and hasattr(provider, "is_available")


def test_strategy_budget_blocks_same_approach(monkeypatch):
    from tools.computer_use import tool as cu

    import threading

    cu._reset_loop_guard_for_tests()
    with threading.Lock():
        cu._strategy_history.clear()
    args = {"action": "click", "x": 10, "y": 10}
    assert cu._strategy_budget_reason("click", args) is None
    cu._record_no_change("click", args)
    cu._record_no_change("click", args)
    assert "Switch strategy" in cu._strategy_budget_reason("click", args)
    assert cu._strategy_budget_reason("click", {"element": 3}) is None


def test_auto_grounding_on_click_when_no_coords(monkeypatch):
    from tools.computer_use import tool as cu
    from tools.computer_use.backend import ActionResult

    class _Backend:
        def __init__(self):
            self.clicked = []

        def capture(self, **kwargs):
            return CaptureResult(mode="vision", width=100, height=100,
                                 png_b64=base64.b64encode(b"img").decode(),
                                 capabilities={})

        def click(self, **kwargs):
            self.clicked.append(kwargs)
            return ActionResult(ok=True, action="click", message="clicked")

        def capabilities(self):
            return {}

    b = _Backend()
    monkeypatch.setattr(cu, "_get_backend", lambda: b)
    monkeypatch.setattr(
        cu, "_ground_point",
        lambda backend, target: {"x": 42, "y": 9, "label": target, "worker": "fake"},
    )
    out = cu.handle_computer_use({"action": "click", "target": "Enviar"})
    assert not json.loads(out).get("error")
    assert b.clicked and b.clicked[0]["x"] == 42 and b.clicked[0]["y"] == 9


def test_vision_accepts_path_alias():
    from tools.vision_tools import _handle_vision_analyze

    async def run():
        # Empty path returns the actionable error rather than the old alias-less one
        result = await _handle_vision_analyze({"path": "", "question": "q"})
        assert "path" in result

    asyncio.run(run())
