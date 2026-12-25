"""Request-budget fitting for character-capped endpoints.

The free onboarding provider caps the *whole* request (system prompt + tools
+ history) at a fixed number of characters and answers 413 beyond it, so the
agent trims older turns before each call. These tests pin the invariants that
make that safe: the system prompt survives, history is dropped oldest-first,
and an assistant ``tool_calls`` turn never loses its ``tool`` results.
"""

from __future__ import annotations

from agent.request_budget import (
    SAFETY_MARGIN_CHARS,
    fit_messages_to_char_budget,
    request_chars,
    sanitize_orphan_tool_messages,
)


def _system(size: int = 100) -> dict:
    return {"role": "system", "content": "s" * size}


def _user(size: int = 100) -> dict:
    return {"role": "user", "content": "u" * size}


def _assistant(size: int = 100) -> dict:
    return {"role": "assistant", "content": "a" * size}


def test_under_budget_is_returned_unchanged():
    messages = [_system(), _user()]

    fitted, dropped = fit_messages_to_char_budget(messages, 16000)

    assert fitted == messages
    assert dropped == 0


def test_system_prompt_is_always_kept():
    messages = [_system(), _user(), _assistant(), _user()]

    fitted, dropped = fit_messages_to_char_budget(messages, 400 + SAFETY_MARGIN_CHARS)

    assert fitted[0] is messages[0]
    assert dropped > 0
    assert request_chars(fitted) <= 400 + SAFETY_MARGIN_CHARS


def test_history_is_dropped_oldest_first():
    messages = [_system(), _user(), _assistant(), _user()]

    fitted, dropped = fit_messages_to_char_budget(messages, 500 + SAFETY_MARGIN_CHARS)

    assert fitted[0] is messages[0]
    assert fitted[-1] is messages[-1]
    assert dropped == len(messages) - len(fitted)


def test_tool_pairs_are_never_split():
    messages = [
        _system(),
        _user(),
        {
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {
                    "id": "call_1",
                    "type": "function",
                    "function": {"name": "read_file", "arguments": "{}"},
                }
            ],
        },
        {"role": "tool", "tool_call_id": "call_1", "content": "x" * 200},
        _user(),
    ]

    fitted, _dropped = fit_messages_to_char_budget(messages, 500 + SAFETY_MARGIN_CHARS)

    # Trimming must not leave the trailing tool result without its assistant
    # tool_calls turn (or vice versa) at the start of the kept window.
    assert fitted[1]["role"] == "user"
    assert all(
        not (m.get("role") == "tool" and i == 1) for i, m in enumerate(fitted)
    )


def test_in_flight_tool_loop_without_trailing_user_never_orphans_tool():
    """Regression for session 20261223_015455_a806ae (HTTP 400 on `[system, tool]`).

    A compact-mode request whose tail is `assistant(tool_calls) -> tool` has no
    `user` turn to resume at; the fitter must keep the assistant/tool pair,
    never drop the assistant and emit a bare tool result.
    """
    messages = [
        _system(685),
        _user(200),
        {"role": "assistant", "content": "", "tool_calls": [
            {"id": "call_1", "type": "function",
             "function": {"name": "search_files", "arguments": "{}"}}
        ]},
        {"role": "tool", "tool_call_id": "call_1", "content": "x" * 3000},
    ]
    tools = [
        {"type": "function", "function": {
            "name": name, "description": "d" * 400, "parameters": {"type": "object"}
        }}
        for name in ("a", "b", "c", "d")
    ]

    # Budget forces the user turn out but can hold the assistant/tool pair.
    fitted, _dropped = fit_messages_to_char_budget(messages, 5200, tools)

    assert [m["role"] for m in fitted] == ["system", "assistant", "tool"]
    assert fitted[1]["tool_calls"][0]["id"] == fitted[2]["tool_call_id"]
    assert request_chars(fitted, tools) <= 5200


def test_oversized_tool_loop_shrinks_results_instead_of_splitting_pair():
    messages = [
        _system(100),
        {"role": "assistant", "content": "", "tool_calls": [
            {"id": "call_1", "type": "function",
             "function": {"name": "read_file", "arguments": "{}"}}
        ]},
        {"role": "tool", "tool_call_id": "call_1", "content": "x" * 9000},
    ]
    fitted, _dropped = fit_messages_to_char_budget(messages, 1000 + SAFETY_MARGIN_CHARS)

    assert [m["role"] for m in fitted] == ["system", "assistant", "tool"]
    assert fitted[1]["tool_calls"][0]["id"] == fitted[2]["tool_call_id"]
    assert request_chars(fitted) <= 1000 + SAFETY_MARGIN_CHARS


def test_sanitize_orphan_tool_messages():
    fitted, dropped = sanitize_orphan_tool_messages([
        _system(10),
        {"role": "tool", "tool_call_id": "missing", "content": "orphan"},
    ])
    assert fitted == [_system(10)]
    assert dropped == 1

    kept, dropped = sanitize_orphan_tool_messages([
        _system(10),
        {"role": "assistant", "content": "", "tool_calls": [
            {"id": "call_1", "type": "function",
             "function": {"name": "read_file", "arguments": "{}"}}
        ]},
        {"role": "tool", "tool_call_id": "call_1", "content": "ok"},
    ])
    assert [m["role"] for m in kept] == ["system", "assistant", "tool"]
    assert dropped == 0


def test_sanitize_strips_unmatched_assistant_tool_calls():
    """Regression for session 20261223_015455_a806ae (HTTP 400): an assistant
    with 2 tool_calls followed by only 1 tool result must be reconciled to 1:1.
    """
    fitted, dropped = sanitize_orphan_tool_messages([
        _system(20),
        {"role": "assistant", "content": "", "tool_calls": [
            {"id": "call_1", "type": "function", "function": {"name": "a", "arguments": "{}"}},
            {"id": "call_2", "type": "function", "function": {"name": "b", "arguments": "{}"}},
        ]},
        {"role": "tool", "tool_call_id": "call_2", "content": "ok"},
    ])
    assert [m["role"] for m in fitted] == ["system", "assistant", "tool"]
    assert [c["id"] for c in fitted[1]["tool_calls"]] == ["call_2"]
    assert fitted[2]["tool_call_id"] == "call_2"
    assert dropped == 0


def test_oversized_latest_message_is_truncated_not_dropped():
    messages = [_system(80), _user(5000)]

    fitted, _dropped = fit_messages_to_char_budget(messages, 1000 + SAFETY_MARGIN_CHARS)

    assert fitted[0] is messages[0]
    assert fitted[-1]["role"] == "user"
    assert len(fitted[-1]["content"]) < 5000
    assert request_chars(fitted) <= 1000 + SAFETY_MARGIN_CHARS


def test_tool_schemas_count_against_the_budget():
    messages = [_system(), _user(), _assistant(), _user()]
    tools = [
        {
            "type": "function",
            "function": {
                "name": "read_file",
                "description": "d" * 400,
                "parameters": {"type": "object", "properties": {}},
            },
        }
    ]

    without_tools, _ = fit_messages_to_char_budget(messages, 1000)
    with_tools, _ = fit_messages_to_char_budget(messages, 1000, tools=tools)

    assert without_tools == messages
    assert len(with_tools) < len(messages)
    assert request_chars(with_tools, tools) <= 1000


def test_no_budget_is_a_no_op():
    messages = [_system(), _user()]

    assert fit_messages_to_char_budget(messages, 0) == (messages, 0)
    assert fit_messages_to_char_budget([], 1000) == ([], 0)
