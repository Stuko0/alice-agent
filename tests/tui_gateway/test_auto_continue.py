"""Bounded auto-continuation after a turn exhausts its iteration budget."""

from __future__ import annotations

from tui_gateway.auto_continue import should_auto_continue


def test_continues_on_max_iterations():
    result = {"turn_exit_reason": "max_iterations_reached(200/200)", "completed": False}
    assert should_auto_continue(result, 0, 2) is True


def test_continues_on_budget_exhausted():
    result = {"turn_exit_reason": "budget_exhausted"}
    assert should_auto_continue(result, 1, 2) is True


def test_stops_at_the_limit():
    result = {"turn_exit_reason": "max_iterations_reached(200/200)"}
    assert should_auto_continue(result, 2, 2) is False


def test_does_not_continue_after_a_normal_text_answer():
    result = {"turn_exit_reason": "text_response(finish_reason=stop)"}
    assert should_auto_continue(result, 0, 2) is False


def test_does_not_continue_after_an_interrupt_or_failure():
    assert should_auto_continue(
        {"turn_exit_reason": "max_iterations_reached(200/200)", "interrupted": True},
        0, 2,
    ) is False
    assert should_auto_continue(
        {"turn_exit_reason": "max_iterations_reached(200/200)", "failed": True},
        0, 2,
    ) is False


def test_limit_zero_disables_it():
    result = {"turn_exit_reason": "budget_exhausted"}
    assert should_auto_continue(result, 0, 0) is False


def test_non_dict_results_are_ignored():
    assert should_auto_continue("done", 0, 2) is False
    assert should_auto_continue(None, 0, 2) is False
