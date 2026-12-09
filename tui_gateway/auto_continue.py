"""Bounded auto-continuation after a turn hits its iteration budget.

The agent loop stops at ``max_turns`` and asks the model for a summary, which
turns a long build into "type continue" every N calls.  The TUI now feeds the
completion back for another turn when the stop reason was *only* the budget
(not an interrupt, not a failure), bounded by
``agent.auto_continue_turns`` so a runaway loop still stops.
"""

from __future__ import annotations

from typing import Any


def should_auto_continue(
    result: Any,
    auto_continues: int,
    limit: int,
) -> bool:
    """True when a finished turn should be resumed automatically."""
    if not isinstance(result, dict):
        return False
    if limit <= 0 or auto_continues >= limit:
        return False
    if result.get("interrupted") or result.get("failed"):
        return False
    reason = str(result.get("turn_exit_reason") or "")
    return reason.startswith("max_iterations_reached") or reason == "budget_exhausted"


__all__ = ["should_auto_continue"]
