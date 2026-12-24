"""A4.1: RSI dashboard over synthetic usage and turn-utility data."""

from agent.rsi_dashboard import (
    build_rsi_dashboard,
    format_rsi_dashboard,
    skill_effectiveness,
    success_trend,
)


def usage_record(helped=0, hurt=0, state="active", versions=None, created_by="agent"):
    record = {
        "created_by": created_by,
        "helped_count": helped,
        "hurt_count": hurt,
        "state": state,
        "use_count": helped + hurt,
    }
    if versions:
        record["versions"] = versions
    return record


def turn(success, day_ts):
    return {"recorded_at": day_ts, "utility": {"task_success": success}}


DAY = 24 * 3600
BASE = 1797350400  # 2026-12-15T00:00:00Z


def test_library_size_and_per_skill_effectiveness():
    data = build_rsi_dashboard(
        usage={
            "good": usage_record(helped=4, hurt=1),
            "bad": usage_record(helped=0, hurt=3),
            "cold": usage_record(),
            "old": usage_record(state="archived", created_by=None),
        },
        turn_records=[],
    )

    assert data["library"]["skills"] == 4
    assert data["library"]["agent_created"] == 3
    assert data["library"]["by_state"] == {"active": 3, "archived": 1}

    rows = {row["name"]: row for row in data["skills"]}
    assert rows["good"]["rate"] == 0.8
    assert rows["bad"]["rate"] == 0.0
    assert rows["cold"]["rate"] is None

    assert data["top_hurting"][0]["name"] == "bad"
    assert data["top_proven"][0]["name"] == "good"


def test_current_version_rate_is_surfaced():
    rows = skill_effectiveness(
        {"s": usage_record(helped=6, versions=[{"helped": 0, "hurt": 3}, {"helped": 2, "hurt": 1}])}
    )

    assert rows[0]["versions"] == 2
    assert rows[0]["current_version_rate"] == 0.667


def test_success_trend_groups_by_day():
    records = [
        turn(True, BASE),
        turn(False, BASE + 60),
        turn(None, BASE + 120),
        turn(True, BASE + DAY),
    ]

    trend = success_trend(records)

    assert [row["day"] for row in trend] == ["2026-12-15", "2026-12-16"]
    assert trend[0] == {
        "day": "2026-12-15",
        "turns": 3,
        "success": 1,
        "failed": 1,
        "unverified": 1,
        "rate": 0.333,
    }
    assert trend[1]["rate"] == 1.0


def test_catalog_cost_and_distillation_count():
    data = build_rsi_dashboard(
        usage={},
        turn_records=[
            {"distill_candidates": [{"key": "terminal:abc", "repeats": 3}]},
            {"distill_candidates": [{"key": "terminal:abc", "repeats": 2}]},
        ],
        catalog_chars=4000,
    )

    assert data["catalog"] == {"chars": 4000, "approx_tokens": 1000}
    assert data["distillation_suggestions"] == 1


def test_empty_data_is_safe_and_formats():
    data = build_rsi_dashboard(usage={}, turn_records=[])

    assert data["success"]["rate"] is None
    assert data["top_hurting"] == []

    text = format_rsi_dashboard(data)
    assert "RSI dashboard" in text
    assert "Library: 0 skills" in text
    assert "Task success: 0 turns" in text


def test_credit_by_difference_is_included():
    records = [
        {"utility": {"task_success": index % 2 == 0}, "skills": ["coding/filler"]}
        for index in range(10)
    ]
    records += [{"utility": {"task_success": True}, "skills": ["coding/great"]} for _ in range(5)]

    data = build_rsi_dashboard(usage={}, turn_records=records)

    assert data["credit"]["top"][0]["skill"] == "coding/great"
    assert data["credit"]["top"][0]["verdict"] == "helped"
    assert "Credit by difference" in format_rsi_dashboard(data)


def version(helped, hurt):
    return {"helped": helped, "hurt": hurt}


def test_degradation_alert_flags_a_worse_current_version():
    from agent.rsi_dashboard import degradation_alerts

    usage = {
        "regressed": usage_record(versions=[version(5, 0), version(0, 4)]),
        "improved": usage_record(versions=[version(1, 3), version(4, 0)]),
        "too-new": usage_record(versions=[version(5, 0), version(0, 1)]),
        "single": usage_record(versions=[version(1, 0)]),
    }

    alerts = degradation_alerts(usage)

    assert [alert["skill"] for alert in alerts] == ["regressed"]
    assert alerts[0]["previous_rate"] == 1.0
    assert alerts[0]["current_rate"] == 0.0
    assert alerts[0]["drop"] == 1.0


def test_degradation_alerts_render_in_the_dashboard():
    usage = {"regressed": usage_record(versions=[version(5, 0), version(0, 4)])}

    text = format_rsi_dashboard(build_rsi_dashboard(usage=usage, turn_records=[]))

    assert "Degradation alerts:" in text
    assert "regressed" in text
    assert "1.00 → 0.00" in text
