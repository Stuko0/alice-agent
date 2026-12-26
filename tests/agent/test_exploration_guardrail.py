"""Exploration-without-progress guardrail (A2).

Small models can issue hundreds of *distinct* read_file/search_files calls
(session 20261226_023440_98b4d2: 148 reads + 116 searches, 1 failed patch)
that never match a signature-based identical-repeat rule. This caps the streak
of read-only exploration calls without any mutating action in a turn.
"""

from __future__ import annotations

import pytest

from agent.tool_guardrails import ToolCallGuardrailConfig, ToolCallGuardrailController


@pytest.fixture
def controller():
    cfg = ToolCallGuardrailConfig(
        warnings_enabled=True,
        hard_stop_enabled=True,
        exploration_warn_after=3,
        exploration_block_after=5,
    )
    return ToolCallGuardrailController(cfg)


def test_distinct_reads_trigger_warning_then_block(controller):
    for i in range(2):
        d = controller.after_call("read_file", {"path": f"f{i}.md"}, "ok")
        assert d.action == "allow"
    assert controller.after_call("read_file", {"path": "f2.md"}, "ok").code == "exploration_without_progress_warning"

    for i in range(3, 5):
        controller.after_call("read_file", {"path": f"f{i}.md"}, "ok")
    blocked = controller.before_call("search_files", {"query": "new"})
    assert blocked.action == "block"
    assert blocked.code == "exploration_without_progress_block"
    assert "STOP exploring" in blocked.message


def test_mutating_call_resets_exploration_streak(controller):
    for i in range(4):
        controller.after_call("read_file", {"path": f"f{i}.md"}, "ok")
    controller.after_call("patch", {"path": "a.md"}, '{"success": true}')
    assert controller._exploration_streak == 0
    assert controller.before_call("read_file", {"path": "f9.md"}).action == "allow"


def test_soft_mode_only_warns(controller):
    soft = ToolCallGuardrailController(
        ToolCallGuardrailConfig(
            warnings_enabled=True,
            hard_stop_enabled=False,
            exploration_warn_after=3,
            exploration_block_after=5,
        )
    )
    for i in range(8):
        soft.after_call("search_files", {"query": f"q{i}"}, "ok")
    assert soft.before_call("read_file", {"path": "x"}).action == "allow"
