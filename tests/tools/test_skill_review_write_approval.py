"""A2.5: the self-improvement fork stages its skill writes for approval."""

import json
from pathlib import Path

import pytest

FRONTMATTER = "---\nname: {name}\ndescription: test skill\n---\n\n# {name}\n\n## Procedure\n\n1. Do it.\n"
BODY = "# Demo\n\nIntro.\n"


@pytest.fixture
def skills_home(tmp_path, monkeypatch):
    home = tmp_path / ".alice"
    (home / "skills").mkdir(parents=True)
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setenv("ALICE_HOME", str(home))
    return home


def _write_skill(home: Path, name: str = "demo") -> Path:
    d = home / "skills" / name
    d.mkdir(parents=True, exist_ok=True)
    path = d / "SKILL.md"
    path.write_text(FRONTMATTER.format(name=name) + BODY, encoding="utf-8")
    return path


def _run_as_review(callable_):
    from tools.skill_provenance import reset_current_write_origin, set_current_write_origin

    token = set_current_write_origin("background_review")
    try:
        return callable_()
    finally:
        reset_current_write_origin(token)


def _add_lesson(path: Path, content: str = "a lesson", evidence: str = "pytest: 3 passed"):
    from tools import skill_manager_tool as smt

    smt._reset_background_review_read_marks()
    smt.mark_background_review_skill_read(path)
    return json.loads(
        smt.skill_manage(
            action="add_lesson", name="demo", content=content, evidence=evidence
        )
    )


def test_review_write_is_staged_and_nothing_lands(skills_home):
    from tools import skill_manager_tool as smt

    path = _write_skill(skills_home)
    res = _run_as_review(lambda: _add_lesson(path))

    assert res.get("staged") is True
    assert res.get("pending_id")
    # The file is untouched until the user approves.
    assert "a lesson" not in path.read_text(encoding="utf-8")

    replay = json.loads(
        smt.apply_skill_pending(
            {
                "action": "add_lesson",
                "name": "demo",
                "content": "a lesson",
                "evidence": "pytest: 3 passed",
            }
        )
    )

    assert replay["success"] is True
    assert "a lesson" in path.read_text(encoding="utf-8")


def test_review_write_approval_can_be_disabled(skills_home):
    (skills_home / "config.yaml").write_text(
        "skills:\n  review_write_approval: false\n", encoding="utf-8"
    )

    path = _write_skill(skills_home)
    res = _run_as_review(lambda: _add_lesson(path))

    assert res["success"] is True
    assert not res.get("staged")
    assert "a lesson" in path.read_text(encoding="utf-8")


def test_foreground_writes_are_not_staged(skills_home):
    from tools.skill_manager_tool import skill_manage

    path = _write_skill(skills_home)
    res = json.loads(skill_manage(action="add_lesson", name="demo", content="foreground lesson"))

    assert res["success"] is True
    assert not res.get("staged")
    assert "foreground lesson" in path.read_text(encoding="utf-8")
