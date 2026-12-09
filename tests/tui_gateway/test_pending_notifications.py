"""Deferred background-process notifications in the TUI.

A completion should be context for the next user turn, not an extra model
turn of its own.
"""

from __future__ import annotations

import threading

from tui_gateway import server


def test_mode_defaults_to_all_when_unset(monkeypatch):
    monkeypatch.setattr(server, "_load_cfg", lambda: {"display": {}})
    assert server._tui_notification_mode() == "all"


def test_mode_reads_defer(monkeypatch):
    monkeypatch.setattr(
        server,
        "_load_cfg",
        lambda: {"display": {"background_process_notifications": "defer"}},
    )
    assert server._tui_notification_mode() == "defer"


def test_mode_falls_back_on_unknown_value(monkeypatch):
    monkeypatch.setattr(
        server,
        "_load_cfg",
        lambda: {"display": {"background_process_notifications": "nonsense"}},
    )
    assert server._tui_notification_mode() == "all"


def test_defer_mode_queues_everything():
    assert server._should_defer_notification({"type": "completion"}, "defer") is True
    assert server._should_defer_notification({"type": "watch_match"}, "defer") is True


def test_result_mode_only_dispatches_final_completions():
    assert server._should_defer_notification({"type": "completion"}, "result") is False
    assert server._should_defer_notification({"type": "watch_match"}, "result") is True


def test_error_mode_defers_successful_processes():
    assert server._should_defer_notification(
        {"type": "completion", "exit_code": 0}, "error"
    ) is True
    assert server._should_defer_notification(
        {"type": "completion", "exit_code": 2}, "error"
    ) is False


def test_all_mode_never_defers():
    assert server._should_defer_notification({"type": "completion"}, "all") is False


def test_off_mode_drops_everything():
    assert server._should_defer_notification({"type": "completion"}, "off") is True


def test_deferred_updates_are_prepended_to_the_next_prompt():
    session = {"history_lock": threading.RLock()}
    server._queue_pending_notification(session, "proc_1 completed normally")

    text = server._attach_pending_notifications(session, "revisa la UI")

    assert text.startswith("[Background process updates since the previous turn]")
    assert "proc_1 completed normally" in text
    assert text.endswith("revisa la UI")
    # The update rode along with this turn instead of starting its own.
    assert server._drain_pending_notifications(session) == []


def test_pending_round_trip_is_bounded_and_drained():
    session = {"history_lock": threading.RLock()}
    for i in range(25):
        server._queue_pending_notification(session, f"update {i}")

    pending = server._drain_pending_notifications(session)

    assert len(pending) == 20
    assert pending[0] == "update 5"
    assert pending[-1] == "update 24"
    # Draining clears the queue; a second turn does not replay it.
    assert server._drain_pending_notifications(session) == []
