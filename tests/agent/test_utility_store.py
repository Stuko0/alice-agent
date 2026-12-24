"""A0.4: the turn-utility log persists what the loop learned."""

import json

from agent.utility_store import append_turn_utility, read_turn_utility, utility_log_path


def test_append_and_read_roundtrip(tmp_path, monkeypatch):
    monkeypatch.setenv("ALICE_HOME", str(tmp_path))

    path = append_turn_utility({"session_id": "s1", "turn_id": "t1", "utility": {"task_success": True}})

    assert path == tmp_path / "state" / "turn-utility.jsonl"
    records = read_turn_utility()

    assert len(records) == 1
    assert records[0]["session_id"] == "s1"
    assert records[0]["utility"] == {"task_success": True}
    assert "recorded_at" in records[0]


def test_read_limit_returns_the_newest(tmp_path, monkeypatch):
    monkeypatch.setenv("ALICE_HOME", str(tmp_path))

    for index in range(5):
        append_turn_utility({"turn_id": f"t{index}"})

    assert [r["turn_id"] for r in read_turn_utility(limit=2)] == ["t3", "t4"]


def test_malformed_lines_are_skipped(tmp_path, monkeypatch):
    monkeypatch.setenv("ALICE_HOME", str(tmp_path))

    append_turn_utility({"turn_id": "good"})
    with utility_log_path().open("a", encoding="utf-8") as handle:
        handle.write("{not json\n")

    assert [r["turn_id"] for r in read_turn_utility()] == ["good"]


def test_missing_file_is_empty(tmp_path, monkeypatch):
    monkeypatch.setenv("ALICE_HOME", str(tmp_path))

    assert read_turn_utility() == []
