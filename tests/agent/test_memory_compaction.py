"""A3.1: memory compaction proposals (clusters, contradictions, merge planning)."""

from agent.memory_compaction import (
    cluster_duplicates,
    compaction_report,
    detect_contradictions,
    plan_merges,
)


def test_detects_a_negation_pair():
    entries = [
        "Use pytest for the test suite",
        "Don't use pytest for the test suite",
        "Deploy with docker",
    ]

    found = detect_contradictions(entries)

    assert len(found) == 1
    assert found[0].reason == "one entry negates the other"


def test_detects_same_subject_different_value():
    found = detect_contradictions(["Editor: vim", "Editor: emacs"])

    assert len(found) == 1
    assert found[0].reason == "same subject, different value"


def test_ignores_unrelated_entries():
    assert detect_contradictions(["User prefers dark mode", "Deploy with docker"]) == []


def test_clusters_near_duplicates_and_keeps_the_most_complete():
    entries = [
        "User prefers concise answers",
        "User prefers concise answers.",
        "Deploy with docker compose",
    ]

    clusters = cluster_duplicates(entries)

    assert len(clusters) == 1
    assert clusters[0].keep == "User prefers concise answers"
    assert len(clusters[0].removable) == 1


def test_plan_merges_builds_remove_operations():
    entries = ["a fact", "a fact (older)"]
    operations, errors = plan_merges(entries, [{"keep": "a fact", "remove": ["a fact (older)"]}])

    assert errors == []
    assert operations == [{"action": "remove", "old_text": "a fact (older)"}]


def test_plan_merges_rewrites_the_kept_entry_when_merged_text_is_given():
    entries = ["short fact", "short fact with more detail"]
    operations, errors = plan_merges(
        entries,
        [{"keep": "short fact", "merged": "short fact with more detail", "remove": ["short fact with more detail"]}],
    )

    assert errors == []
    assert operations[0] == {
        "action": "replace",
        "content": "short fact with more detail",
        "old_text": "short fact",
    }
    assert operations[1] == {"action": "remove", "old_text": "short fact with more detail"}


def test_plan_merges_is_all_or_nothing():
    entries = ["a fact"]
    operations, errors = plan_merges(entries, [{"keep": "missing", "remove": ["a fact"]}])

    assert operations == []
    assert errors and "keep entry not found" in errors[0]


def test_plan_merges_rejects_removing_the_kept_entry_or_removing_twice():
    entries = ["one", "two"]
    _, errors = plan_merges(entries, [{"keep": "one", "remove": ["one"]}])
    assert any("cannot remove the kept entry" in error for error in errors)

    _, errors = plan_merges(
        entries,
        [{"keep": "one", "remove": ["two"]}, {"keep": "one", "remove": ["two"]}],
    )
    assert any("removed twice" in error for error in errors)


def test_report_includes_savings_and_headroom():
    report = compaction_report(
        ["User prefers concise answers", "User prefers concise answers.", "Deploy with docker"],
        limit=1000,
        current=120,
    )

    assert report["entries"] == 3
    assert report["headroom"] == 880
    assert report["estimated_savings_chars"] > 0
    assert len(report["duplicate_clusters"]) == 1
