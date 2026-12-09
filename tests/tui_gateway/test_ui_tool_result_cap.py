"""The TUI must not parse/ship multi-megabyte tool results.

A 1.9M-char vision/terminal result was JSON-parsed twice per completion and
sent as one WebSocket frame. That work held the GIL long enough to starve the
event loop ("event loop stalled" in loop-stall.log). The model still receives
the full result (or its persisted preview); the UI gets a bounded frame.
"""

from __future__ import annotations

import json

from tui_gateway import server


def _capture_emit(monkeypatch):
    emitted: list = []

    def fake_emit(event, sid, payload=None):
        emitted.append((event, sid, payload))

    monkeypatch.setattr(server, "_emit", fake_emit)
    monkeypatch.setattr(server, "_session_verbose", lambda sid: False)
    monkeypatch.setattr(server, "_tool_progress_enabled", lambda sid: True)
    return emitted


def test_large_tool_result_is_truncated_before_emitting(monkeypatch):
    emitted = _capture_emit(monkeypatch)
    monkeypatch.setitem(server._sessions, "sid-big", {})

    big = "x" * 2_000_000
    server._on_tool_complete("sid-big", "call-1", "vision_analyze", {}, big)

    assert len(emitted) == 1
    event, sid, payload = emitted[0]
    assert (event, sid) == ("tool.complete", "sid-big")
    assert payload["result"]["truncated"] is True
    assert payload["result"]["original_chars"] == 2_000_000
    assert "truncated for display" in payload["summary"]
    # The whole frame stays small instead of shipping 2 MB.
    assert len(json.dumps(payload)) < 40_000


def test_small_tool_result_still_parses_to_json(monkeypatch):
    emitted = _capture_emit(monkeypatch)
    monkeypatch.setitem(server._sessions, "sid-small", {})

    server._on_tool_complete(
        "sid-small", "call-2", "todo", {}, json.dumps({"success": True, "todos": []})
    )

    assert len(emitted) == 1
    payload = emitted[0][2]
    assert payload["result"] == {"success": True, "todos": []}
    assert payload.get("todos") == []
