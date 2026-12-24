"""A0.1-A0.3: turn utility, skill attribution and derived outcomes."""

from agent.utility import (
    compute_turn_utility,
    detect_user_correction,
    derive_skill_outcomes,
    loaded_skills,
    skill_load_positions,
)


def assistant_tool_call(call_id, name, args="{}"):
    return {
        "role": "assistant",
        "content": "",
        "tool_calls": [
            {"id": call_id, "type": "function", "function": {"name": name, "arguments": args}}
        ],
    }


def tool_result(call_id, content):
    return {"role": "tool", "tool_call_id": call_id, "content": content}


def user(text):
    return {"role": "user", "content": text}


def test_clean_turn_is_a_verified_success():
    messages = [
        user("do it"),
        assistant_tool_call("c1", "terminal", '{"command": "pytest"}'),
        tool_result("c1", '{"exit_code": 0, "output": "ok"}'),
    ]

    utility = compute_turn_utility(messages, final_response="done")

    assert utility.task_success is True
    assert utility.tool_errors == 0
    assert utility.repeated_calls == 0
    assert "clean_turn" in utility.evidence


def test_turn_ending_on_a_tool_error_is_a_failure():
    messages = [
        user("do it"),
        assistant_tool_call("c1", "terminal", '{"command": "pytest"}'),
        tool_result("c1", '{"exit_code": 1, "output": "boom"}'),
    ]

    utility = compute_turn_utility(messages, final_response="done")

    assert utility.task_success is False
    assert utility.tool_errors == 1
    assert "ended_on_tool_error" in utility.evidence


def test_recovered_error_is_unverified_not_success():
    messages = [
        assistant_tool_call("c1", "terminal", '{"command": "a"}'),
        tool_result("c1", '{"exit_code": 1}'),
        assistant_tool_call("c2", "terminal", '{"command": "b"}'),
        tool_result("c2", '{"exit_code": 0}'),
    ]

    utility = compute_turn_utility(messages, final_response="fixed")

    assert utility.task_success is None
    assert utility.tool_errors == 1


def test_interrupted_and_empty_turns_fail():
    assert compute_turn_utility([], interrupted=True).task_success is False
    assert compute_turn_utility([], final_response="").task_success is False


def test_repeated_identical_calls_are_counted():
    messages = [
        assistant_tool_call("c1", "browser_navigate", '{"url": "https://x"}'),
        assistant_tool_call("c2", "browser_navigate", '{"url": "https://x"}'),
        assistant_tool_call("c3", "browser_navigate", '{"url": "https://y"}'),
    ]

    assert compute_turn_utility(messages, final_response="ok").repeated_calls == 1


def test_usage_and_duration_are_carried():
    utility = compute_turn_utility(
        [],
        final_response="ok",
        usage={"total_tokens": 1200, "cost_usd": 0.03},
        started_at=10.0,
        ended_at=12.5,
    )

    assert utility.tokens == 1200
    assert utility.cost_usd == 0.03
    assert utility.duration_s == 2.5


def test_loaded_skills_comes_from_skill_view_and_slash_invocations():
    messages = [
        user('[IMPORTANT: The user has invoked the "planner" skill, indicating they want you to follow its instructions.]'),
        assistant_tool_call("c1", "skill_view", '{"name": "debugger"}'),
        assistant_tool_call("c2", "skill_view", '{"name": "debugger"}'),
        assistant_tool_call("c3", "terminal", '{"command": "ls"}'),
    ]

    assert loaded_skills(messages) == ["planner", "debugger"]


def test_derived_outcomes_replace_self_report():
    ok = compute_turn_utility([], final_response="done")
    failed = compute_turn_utility([], interrupted=True)
    corrected = compute_turn_utility([], final_response="done", user_correction=True)

    assert derive_skill_outcomes(ok, ["a", "b"]) == {"a": "helped", "b": "helped"}
    assert derive_skill_outcomes(failed, ["a"]) == {"a": "hurt"}
    assert derive_skill_outcomes(corrected, ["a"]) == {"a": "hurt"}
    assert derive_skill_outcomes(ok, []) == {}


def test_repeated_calls_downgrade_a_clean_turn_to_neutral():
    messages = [
        assistant_tool_call("c1", "browser_navigate", '{"url": "https://x"}'),
        assistant_tool_call("c2", "browser_navigate", '{"url": "https://x"}'),
    ]

    utility = compute_turn_utility(messages, final_response="done")

    assert derive_skill_outcomes(utility, ["browser"]) == {"browser": "neutral"}


def test_user_correction_detection_is_conservative():
    assert detect_user_correction("no, eso no era lo que pedí")
    assert detect_user_correction("corrige el formato")
    assert detect_user_correction("that's not the output I wanted")
    assert not detect_user_correction("no worries, looks good")
    assert not detect_user_correction("gracias, perfecto")
    assert not detect_user_correction("")


def test_outcome_only_imputes_skills_exposed_before_the_failing_call():
    messages = [
        user("go"),
        assistant_tool_call("s1", "skill_view", '{"name": "alpha"}'),
        assistant_tool_call("c1", "terminal", '{"command": "false"}'),
        tool_result("c1", '{"exit_code": 1}'),
        assistant_tool_call("s2", "skill_view", '{"name": "beta"}'),
    ]

    utility = compute_turn_utility(messages, final_response="done")
    positions = skill_load_positions(messages)

    assert utility.last_error_index == 3
    assert utility.task_success is False
    assert positions == {"alpha": 1, "beta": 4}
    # beta was loaded after the failure: it cannot be the cause.
    assert derive_skill_outcomes(utility, ["alpha", "beta"], positions) == {
        "alpha": "hurt",
        "beta": "neutral",
    }
    # Without positions the old whole-turn attribution is unchanged.
    assert derive_skill_outcomes(utility, ["alpha", "beta"]) == {
        "alpha": "hurt",
        "beta": "hurt",
    }


def test_load_positions_keep_the_first_exposure():
    messages = [
        assistant_tool_call("s1", "skill_view", '{"name": "alpha"}'),
        assistant_tool_call("s2", "skill_view", '{"name": "alpha"}'),
    ]

    assert skill_load_positions(messages) == {"alpha": 0}


def test_success_still_marks_every_loaded_skill_helped():
    messages = [
        assistant_tool_call("s1", "skill_view", '{"name": "alpha"}'),
        assistant_tool_call("c1", "terminal", '{"command": "true"}'),
        tool_result("c1", '{"exit_code": 0}'),
    ]

    utility = compute_turn_utility(messages, final_response="done")

    assert derive_skill_outcomes(utility, ["alpha"], skill_load_positions(messages)) == {"alpha": "helped"}
