"""A4.2: deterministic skill A/B assignment and aggregation."""

from agent.skill_ab import (
    aggregate_results,
    assign_many,
    assign_variant,
    decide_winner,
    Variant,
)


def test_assignment_is_deterministic_and_stable_across_calls():
    first = assign_variant("task-42", ["control", "treatment"])
    second = assign_variant("task-42", ["control", "treatment"])

    assert first == second
    # Golden value: pins cross-process stability (hash-based, not random).
    assert first == "control"


def test_assignment_is_balanced_over_many_units():
    counts = {"control": 0, "treatment": 0}

    for index in range(2000):
        counts[assign_variant(f"unit-{index}", ["control", "treatment"])] += 1

    assert 850 < counts["control"] < 1150, counts
    assert 850 < counts["treatment"] < 1150, counts


def test_weights_are_respected():
    counts = {"control": 0, "treatment": 0}

    for index in range(2000):
        counts[assign_variant(f"unit-{index}", [Variant("control", 9), Variant("treatment", 1)])] += 1

    assert counts["control"] > 9 * counts["treatment"] / 2, counts


def test_salt_changes_the_assignment():
    a = [assign_variant(f"u{i}", ["x", "y"], salt="exp-a") for i in range(50)]
    b = [assign_variant(f"u{i}", ["x", "y"], salt="exp-b") for i in range(50)]

    assert a != b


def test_no_usable_variants_returns_none():
    assert assign_variant("u", []) is None
    assert assign_variant("u", [Variant("zero", 0)]) is None


def test_assign_many_is_a_stable_map():
    result = assign_many(["a", "b", "c"], ["control", "treatment"])

    assert list(result) == ["a", "b", "c"]
    assert result == assign_many(["a", "b", "c"], ["control", "treatment"])


def test_aggregate_counts_rates_and_mean_scores():
    assignments = {"a": "A", "b": "A", "c": "B", "d": "B", "e": "B"}
    results = {"a": True, "b": False, "c": True, "d": {"score": 0.25, "success": False}, "e": 1.0}
    # "e" has no assignment result miss? it does; "d" is a dict.

    stats = aggregate_results(assignments, results)

    assert stats["A"]["n"] == 2
    assert stats["A"]["rate"] == 0.5
    assert stats["B"]["n"] == 3
    assert stats["B"]["success"] == 2
    assert stats["B"]["rate"] == 0.6667
    assert stats["B"]["mean_score"] == round((1 + 0.25 + 1) / 3, 4)


def test_units_without_results_are_ignored():
    stats = aggregate_results({"a": "A", "b": "A"}, {"a": True})

    assert stats["A"]["n"] == 1


def test_decide_winner_requires_samples():
    stats = aggregate_results(
        {"a": "A", "b": "B"},
        {"a": True, "b": False},
    )

    assert decide_winner(stats, min_samples=10)["reason"] == "insufficient evidence"


def test_decide_winner_needs_a_real_lift():
    assignments = {}
    results = {}

    for index in range(20):
        assignments[f"a{index}"] = "A"
        assignments[f"b{index}"] = "B"
        results[f"a{index}"] = index % 2 == 0
        results[f"b{index}"] = index % 2 == 1

    tied = decide_winner(aggregate_results(assignments, results), min_samples=10)

    assert tied["winner"] is None
    assert tied["reason"] == "no meaningful lift"


def test_decide_winner_picks_a_clear_best_arm():
    assignments = {}
    results = {}

    for index in range(20):
        assignments[f"a{index}"] = "A"
        assignments[f"b{index}"] = "B"
        results[f"a{index}"] = False
        results[f"b{index}"] = True

    decision = decide_winner(aggregate_results(assignments, results), min_samples=10)

    assert decision["winner"] == "B"
    assert decision["lift"] == 1.0


def test_two_proportion_p_value_is_bounded_and_directional():
    from agent.skill_ab import two_proportion_p_value

    assert two_proportion_p_value(5, 10, 5, 10) == 1.0
    assert two_proportion_p_value(0, 0, 5, 10) == 1.0
    assert two_proportion_p_value(20, 20, 0, 20) < 0.001


def test_decide_winner_rejects_a_lift_that_is_not_significant():
    # 1 sample per arm difference at n=10: lift 0.1 but p ≈ 0.65.
    stats = {
        "A": {"n": 10, "success": 5, "rate": 0.5, "mean_score": 0.5},
        "B": {"n": 10, "success": 6, "rate": 0.6, "mean_score": 0.6},
    }

    decision = decide_winner(stats, min_samples=10, min_lift=0.1)

    assert decision["winner"] is None
    assert decision["reason"] == "not significant"
    assert decision["p_value"] > 0.05
