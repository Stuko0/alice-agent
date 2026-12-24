"""A6.2: credit by difference against the category base rate."""

from agent.skill_credit import base_rates, credit_report


def turn(success, skills, recorded_at=0):
    return {
        "recorded_at": recorded_at,
        "skills": skills,
        "utility": {"task_success": success},
    }


def test_base_rates_ignore_unverified_turns():
    records = [
        turn(True, ["coding/a"]),
        turn(False, ["coding/b"]),
        turn(None, ["coding/c"]),
    ]

    bases = base_rates(records)

    assert bases["turns"] == 2
    assert bases["overall"] == 0.5
    assert bases["by_category"] == {"coding": 0.5}


def test_a_skill_above_its_category_base_is_helped():
    records = [turn(index % 2 == 0, ["coding/filler"]) for index in range(10)]  # base 0.5
    records += [turn(True, ["coding/great"]) for _ in range(5)]

    report = credit_report(records)
    row = next(item for item in report["skills"] if item["skill"] == "coding/great")

    assert row["n"] == 5
    assert row["rate"] == 1.0
    assert row["base_rate"] == report["base"]["by_category"]["coding"]
    assert row["lift"] > 0.1
    assert row["verdict"] == "helped"
    assert report["outcomes"]["coding/great"] == "helped"


def test_a_skill_below_its_category_base_is_hurt():
    records = [turn(index % 2 == 0, ["coding/filler"]) for index in range(10)]
    records += [turn(False, ["coding/bad"]) for _ in range(5)]

    report = credit_report(records)
    row = next(item for item in report["skills"] if item["skill"] == "coding/bad")

    assert row["verdict"] == "hurt"
    assert row["lift"] < -0.1


def test_high_base_category_needs_a_higher_rate_for_credit():
    # "easy" category succeeds 90% of the time, "hard" only 20%.
    records = [turn(True, ["easy/x"]) for _ in range(9)] + [turn(False, ["easy/y"])]
    records += [turn(True, ["hard/x"]) for _ in range(2)] + [turn(False, ["hard/y"]) for _ in range(8)]
    # Same 8/10 skill rate in each category behaves differently against its base.
    records += [turn(True, ["easy/hit"]) for _ in range(8)] + [turn(False, ["easy/hit"]) for _ in range(2)]
    records += [turn(True, ["hard/hit"]) for _ in range(8)] + [turn(False, ["hard/hit"]) for _ in range(2)]

    report = credit_report(records)
    rows = {row["skill"]: row for row in report["skills"]}

    assert rows["easy/hit"]["verdict"] == "neutral"
    assert rows["hard/hit"]["verdict"] == "helped"


def test_a_rare_skill_is_neutral_for_lack_of_turns():
    records = [turn(True, ["coding/rare"]) for _ in range(2)]

    report = credit_report(records)

    assert report["outcomes"]["coding/rare"] == "neutral"
    assert report["skills"][0]["reason"] == "insufficient evidence"


def test_custom_category_resolver_is_used():
    records = [turn(True, ["skill-a"]) for _ in range(3)] + [turn(False, ["skill-b"]) for _ in range(3)]

    report = credit_report(records, category_of=lambda name: "my-domain")

    assert report["base"]["by_category"] == {"my-domain": 0.5}
    assert all(row["category"] == "my-domain" for row in report["skills"])


def test_empty_input_is_safe():
    report = credit_report([])

    assert report["base"] == {"overall": None, "turns": 0, "by_category": {}}
    assert report["skills"] == []
    assert report["outcomes"] == {}


def test_significance_comes_from_the_wilson_interval():
    # Large neutral base (~50%): 9/10 is significantly above it, 2/3 is not
    # distinguishable from it.
    records = [turn(index % 2 == 0, ["coding/filler"]) for index in range(200)]
    records += [turn(index < 9, ["coding/clear"]) for index in range(10)]
    records += [turn(index < 2, ["coding/ambiguous"]) for index in range(3)]

    report = credit_report(records)
    rows = {row["skill"]: row for row in report["skills"]}

    assert report["base"]["overall"] == 0.5211
    assert rows["coding/clear"]["wilson"][0] > 0.521
    assert rows["coding/clear"]["significant"] is True
    assert rows["coding/ambiguous"]["significant"] is False
