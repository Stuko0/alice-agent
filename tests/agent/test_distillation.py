"""A2.4: repeated procedures become distillation proposals."""

from agent.distillation import (
    aggregate_candidates,
    distillation_candidates,
    propose_script,
)


def call(name, args="{}"):
    return {
        "content": "",
        "role": "assistant",
        "tool_calls": [
            {"function": {"arguments": args, "name": name}, "id": f"{name}-{args}", "type": "function"}
        ],
    }


def test_three_identical_calls_are_a_candidate():
    messages = [call("terminal", '{"command": "aws login"}') for _ in range(3)]

    candidates = distillation_candidates(messages)

    assert len(candidates) == 1
    assert candidates[0].tool_name == "terminal"
    assert candidates[0].repeats == 3


def test_two_calls_or_varying_args_are_not():
    two = [call("terminal", '{"command": "aws login"}') for _ in range(2)]
    varying = [
        call("terminal", '{"command": "aws login"}'),
        call("terminal", '{"command": "aws login --profile x"}'),
        call("terminal", '{"command": "aws sts get-caller-identity"}'),
    ]

    assert distillation_candidates(two) == []
    assert distillation_candidates(varying) == []


def test_argument_order_does_not_split_a_candidate():
    messages = [
        call("terminal", '{"command": "x", "timeout": 5}'),
        call("terminal", '{"timeout": 5, "command": "x"}'),
        call("terminal", '{"command": "x", "timeout": 5}'),
    ]

    assert len(distillation_candidates(messages)) == 1


def test_proposal_names_a_script_and_its_test():
    candidate = distillation_candidates([call("browser_navigate", '{"url": "https://x"}') for _ in range(3)])[0]

    proposal = propose_script(candidate, skill_name="browser")

    assert proposal["script"].startswith("scripts/")
    assert proposal["test"].startswith("scripts/test_")
    assert proposal["skill"] == "browser"
    assert "3×" in proposal["summary"]


def test_aggregation_sums_repeats_across_turns_and_dedupes():
    records = [
        {"distill_candidates": [{"key": "terminal:abc", "repeats": 2, "tool": "terminal"}]},
        {"distill_candidates": [{"key": "terminal:abc", "repeats": 3, "tool": "terminal"}]},
        {"distill_candidates": [{"key": "browser:xyz", "repeats": 1, "tool": "browser"}]},
        {"distill_candidates": [{"key": "browser:xyz", "repeats": 1, "tool": "browser"}]},
    ]

    aggregated = aggregate_candidates(records)

    assert [item["key"] for item in aggregated] == ["terminal:abc"]
    assert aggregated[0]["repeats"] == 5


def test_curator_surfaces_suggestions_from_persisted_turns(tmp_path, monkeypatch):
    import json

    monkeypatch.setenv("ALICE_HOME", str(tmp_path))
    log = tmp_path / "state" / "turn-utility.jsonl"
    log.parent.mkdir(parents=True)
    log.write_text(
        json.dumps({"distill_candidates": [{"key": "terminal:abc", "repeats": 3, "tool": "terminal"}]})
        + "\n"
        + json.dumps({"distill_candidates": [{"key": "terminal:abc", "repeats": 2, "tool": "terminal"}]})
        + "\n",
        encoding="utf-8",
    )

    from agent.curator import distillation_suggestions

    suggestions = distillation_suggestions()

    assert [item["key"] for item in suggestions] == ["terminal:abc"]
    assert suggestions[0]["repeats"] == 5
