"""Lean system prompt for character-capped endpoints.

A free public endpoint that caps requests at 16,000 characters cannot carry
Alice's full prompt (several thousand characters of tool and workflow
guidance) plus tool schemas plus history. ``model.max_request_chars`` selects
a byte-stable minimal prompt for the whole session instead.
"""

from __future__ import annotations

from types import SimpleNamespace

from agent.system_prompt import build_lean_system_prompt, build_system_prompt_parts


def _agent(**overrides):
    base = {
        "valid_tool_names": {"read_file", "search_files"},
        "max_request_chars": 16000,
        "_lean_prompt": True,
    }
    base.update(overrides)
    return SimpleNamespace(**base)


def test_lean_prompt_fits_a_capped_request():
    prompt = build_lean_system_prompt(_agent())

    assert len(prompt) < 2000
    assert "compact mode" in prompt
    assert "16,000" in prompt
    assert "read_file" in prompt
    assert "Do not re-read files" in prompt and "or repeat searches" in prompt
    assert "compact checkpoint" in prompt


def test_lean_prompt_is_stable_across_turns():
    agent = _agent()

    assert build_lean_system_prompt(agent) == build_lean_system_prompt(agent)


def test_lean_prompt_says_when_there_are_no_tools():
    prompt = build_lean_system_prompt(_agent(valid_tool_names=set()))

    assert "chat only" in prompt


def test_parts_skip_context_and_memory_in_lean_mode():
    parts = build_system_prompt_parts(_agent())

    assert parts["context"] == ""
    assert parts["volatile"] == ""
    assert len(parts["stable"]) < 2000
