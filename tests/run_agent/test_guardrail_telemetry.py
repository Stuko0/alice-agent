"""P2: guardrail repetitions are observable in the log, not just the transcript."""

import logging

from agent.tool_guardrails import ToolCallGuardrailController
from run_agent import AIAgent


def make_agent():
    agent = object.__new__(AIAgent)
    agent._tool_guardrails = ToolCallGuardrailController()
    agent._tool_guardrail_halt_decision = None
    agent._set_tool_guardrail_halt = lambda decision: setattr(
        agent, "_tool_guardrail_halt_decision", decision
    )
    return agent


def test_identical_repeat_is_logged_and_halts(caplog):
    agent = make_agent()
    args = {"url": "https://signin.example/authorize"}

    with caplog.at_level(logging.WARNING):
        for _ in range(4):
            agent._append_guardrail_observation(
                "browser_navigate", args, "<html>same page</html>", failed=False
            )

    records = [r for r in caplog.records if r.name == "run_agent" and "tool guardrail" in r.getMessage()]

    assert records, "expected a tool guardrail log line"
    assert "identical_repeat_halt" in records[-1].getMessage()
    assert "tool=browser_navigate" in records[-1].getMessage()
    assert agent._tool_guardrail_halt_decision is not None
    assert agent._tool_guardrail_halt_decision.code == "identical_repeat_halt"


def test_clean_calls_log_nothing(caplog):
    agent = make_agent()

    with caplog.at_level(logging.WARNING):
        agent._append_guardrail_observation(
            "browser_navigate", {"url": "https://a.example"}, "page a", failed=False
        )

    assert [r for r in caplog.records if "tool guardrail" in r.getMessage()] == []
    assert agent._tool_guardrail_halt_decision is None
