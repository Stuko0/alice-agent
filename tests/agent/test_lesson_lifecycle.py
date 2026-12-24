"""A2.3: lessons carry evidence, verify on repetition, and get pruned."""

import importlib
from pathlib import Path

import pytest

from agent.lesson_lifecycle import (
    lessons_in,
    parse_lesson,
    prune_unverified_lessons,
    render_lesson,
)


def test_parses_legacy_and_flagged_lines():
    legacy = parse_lesson("- 2026-01-02 — old style lesson", 3)

    assert legacy is not None
    assert legacy.verified is False
    assert legacy.text == "old style lesson"
    assert legacy.index == 3
    assert legacy.evidence == ""

    flagged = parse_lesson("- 2026-01-02 [verified] confirmed (evidence: pytest ok)", 4)

    assert flagged is not None
    assert flagged.verified is True
    assert flagged.text == "confirmed"
    assert flagged.evidence == "pytest ok"

    assert parse_lesson("- not a lesson") is None


def test_render_roundtrips():
    parsed = parse_lesson(render_lesson("  a   lesson ", date="2026-01-02", evidence="tool output"), 0)

    assert parsed is not None
    assert parsed.text == "a lesson"
    assert parsed.evidence == "tool output"
    assert parsed.verified is False


def _lessons_text() -> str:
    return "\n".join(
        [
            "# Skill",
            "",
            "## Lessons",
            "",
            "- 2026-01-01 [unverified] old one",
            "- 2026-01-01 [verified] old but confirmed",
            "- 2026-06-01 [unverified] young one",
            "",
        ]
    )


def test_prunes_only_old_unverified_lessons():
    def sessions(date):
        return 12 if date == "2026-01-01" else 1

    text, pruned = prune_unverified_lessons(_lessons_text(), min_sessions=10, sessions_since=sessions)

    assert [lesson.text for lesson in pruned] == ["old one"]
    assert "old one" not in text
    assert "old but confirmed" in text
    assert "young one" in text


def test_returns_the_same_text_when_nothing_is_prunable():
    original = _lessons_text()
    text, pruned = prune_unverified_lessons(original, min_sessions=10, sessions_since=lambda date: 0)

    assert pruned == []
    assert text is original


def test_zero_sessions_disables_pruning():
    text, pruned = prune_unverified_lessons(_lessons_text(), min_sessions=0, sessions_since=lambda date: 99)

    assert pruned == []
    assert text == _lessons_text()


def test_lessons_in_ignores_text_outside_the_section():
    text = "# S\n\n- 2026-01-01 [unverified] not a lesson\n\n## Lessons\n\n- 2026-01-02 [unverified] real\n"

    assert [lesson.text for lesson in lessons_in(text)] == ["real"]


# ---------------------------------------------------------------------------
# Curator wiring: only agent-created skills are pruned
# ---------------------------------------------------------------------------


@pytest.fixture
def curator_env(tmp_path, monkeypatch):
    home = tmp_path / ".alice"
    (home / "skills").mkdir(parents=True)
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setenv("ALICE_HOME", str(home))

    import tools.skill_usage as usage
    importlib.reload(usage)
    import agent.curator as curator
    importlib.reload(curator)
    monkeypatch.setattr(curator, "_load_config", lambda: {"unverified_lesson_sessions": 10})
    yield {"curator": curator, "home": home, "usage": usage}


def _seed_skill(env, name: str, lessons: str, created_by="agent") -> Path:
    d = env["home"] / "skills" / name
    d.mkdir(parents=True, exist_ok=True)
    path = d / "SKILL.md"
    path.write_text(
        f"---\nname: {name}\ndescription: test.\n---\n\n# {name}\n\n## Lessons\n\n{lessons}\n",
        encoding="utf-8",
    )
    data = env["usage"].load_usage()
    record = env["usage"]._empty_record()
    record["created_by"] = created_by
    data[name] = record
    env["usage"].save_usage(data)
    return path


def test_curator_prunes_unverified_lessons(curator_env):
    path = _seed_skill(
        curator_env,
        "learned",
        "- 2026-01-01 [unverified] stale hint\n- 2026-01-01 [verified] confirmed\n",
    )

    counts = curator_env["curator"].prune_lessons(sessions_counter=lambda date: 12)

    assert counts["pruned"] == 1
    text = path.read_text(encoding="utf-8")
    assert "stale hint" not in text
    assert "confirmed" in text


def test_curator_leaves_user_authored_skills_alone(curator_env):
    path = _seed_skill(curator_env, "mine", "- 2026-01-01 [unverified] stale hint\n", created_by=None)

    counts = curator_env["curator"].prune_lessons(sessions_counter=lambda date: 12)

    assert counts["pruned"] == 0
    assert "stale hint" in path.read_text(encoding="utf-8")
