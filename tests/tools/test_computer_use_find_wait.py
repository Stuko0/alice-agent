"""find / wait_for / fail-closed approval."""

from __future__ import annotations

import json
from unittest.mock import patch

from tools.computer_use.backend import ActionResult, CaptureResult, UIElement
from tools.computer_use.tool import (
    _NoopBackend,
    _reset_loop_guard_for_tests,
    handle_computer_use,
)


class _FindBackend(_NoopBackend):
    def __init__(self, bounds=(10, 20, 80, 30)):
        super().__init__()
        self._bounds = bounds
        self.scrolls = []

    def capture(self, mode="som", app=None, monitor=None):
        el = UIElement(
            index=1,
            role="push button",
            label="Save",
            bounds=self._bounds,
        )
        return CaptureResult(
            mode=mode, width=800, height=600, elements=[el],
            capabilities=self.capabilities(),
        )

    def scroll(self, **kwargs):
        self.scrolls.append(kwargs)
        return ActionResult(ok=True, action="scroll", message="scrolled")


def test_find_matches_role_and_query():
    with patch("tools.computer_use.tool._get_backend", return_value=_FindBackend()):
        raw = handle_computer_use({"action": "find", "query": "save", "role": "button"})
    payload = json.loads(raw)
    assert payload["found"] is True
    assert payload["elements"][0]["label"] == "Save"


def test_assert_visible_fails_with_actionable_error():
    with patch("tools.computer_use.tool._get_backend", return_value=_NoopBackend()):
        raw = handle_computer_use(
            {"action": "assert_visible", "query": "missing"}
        )
    payload = json.loads(raw)
    assert payload["found"] is False
    assert "no visible element" in payload["error"]


def test_scroll_into_view_scrolls_for_offscreen_element():
    backend = _FindBackend(bounds=(0, -120, 80, 30))
    with patch("tools.computer_use.tool._get_backend", return_value=backend):
        raw = handle_computer_use({"action": "scroll_into_view", "element": 1})
    payload = json.loads(raw)
    assert payload["scrolled"] is True
    assert payload["direction"] == "up"
    assert backend.scrolls and backend.scrolls[0]["direction"] == "up"


def test_scroll_into_view_leaves_visible_element_alone():
    backend = _FindBackend(bounds=(10, 10, 80, 30))
    with patch("tools.computer_use.tool._get_backend", return_value=backend):
        raw = handle_computer_use({"action": "scroll_into_view", "element": 1})
    payload = json.loads(raw)
    assert payload["in_view"] is True
    assert backend.scrolls == []


def test_loop_guard_blocks_third_identical_click():
    _reset_loop_guard_for_tests()
    backend = _NoopBackend()
    with patch("tools.computer_use.tool._get_backend", return_value=backend):
        first = json.loads(handle_computer_use({"action": "click", "coordinate": [1, 2]}))
        second = json.loads(handle_computer_use({"action": "click", "coordinate": [1, 2]}))
        third = json.loads(handle_computer_use({"action": "click", "coordinate": [1, 2]}))
    assert first.get("ok") is True
    assert second.get("ok") is True
    assert "loop guard" in third["error"]


def test_capture_resets_loop_guard():
    _reset_loop_guard_for_tests()
    backend = _NoopBackend()
    with patch("tools.computer_use.tool._get_backend", return_value=backend):
        handle_computer_use({"action": "click", "coordinate": [3, 4]})
        handle_computer_use({"action": "click", "coordinate": [3, 4]})
        handle_computer_use({"action": "capture", "mode": "ax"})
        again = json.loads(handle_computer_use({"action": "click", "coordinate": [3, 4]}))
    assert again.get("ok") is True


def test_require_approval_denies_without_callback():
    with patch("tools.computer_use.tool._approval_callback", None), \
         patch(
             "alice_cli.config.load_config",
             return_value={"computer_use": {"require_approval": True}},
         ), \
         patch("tools.computer_use.tool._get_backend", return_value=_NoopBackend()):
        raw = handle_computer_use({"action": "click", "coordinate": [1, 2]})
    payload = json.loads(raw)
    assert "approval required" in payload["error"]
