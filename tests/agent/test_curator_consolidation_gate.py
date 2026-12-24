"""A1.4: consolidation is on by default and a merge that lowers the eval is discarded."""

import importlib
import json
import shutil
from pathlib import Path

import pytest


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
    import agent.curator_backup as backup
    importlib.reload(backup)
    monkeypatch.setattr(backup, "is_enabled", lambda: True)
    monkeypatch.setattr(backup, "get_keep", lambda: 5)
    yield {"backup": backup, "curator": curator, "home": home}
    shutil.rmtree(home / "skills" / ".curator_backups", ignore_errors=True)


def _write_skill(skills: Path, name: str, body: str = "shared procedure") -> Path:
    d = skills / name
    d.mkdir(parents=True, exist_ok=True)
    (d / "SKILL.md").write_text(
        f"---\nname: {name}\ndescription: {name} skill.\n---\n\n# {name}\n\n{body}\n",
        encoding="utf-8",
    )
    return d


def test_consolidation_is_on_by_default(curator_env):
    assert curator_env["curator"].DEFAULT_CONSOLIDATE is True


def test_merge_is_kept_when_the_eval_does_not_drop(curator_env):
    returns = iter([3, 3])
    merged = []

    meta = curator_env["curator"].run_consolidation_with_eval(
        lambda: merged.append(True) or {"summary": "merged"},
        eval_runner=lambda ids: next(returns),
        rollback=lambda: True,
        task_ids=["t1"],
    )

    assert merged == [True]
    assert meta["eval_gate"] == {"accepted": True, "evaluated": True, "before": 3, "after": 3}


def test_merge_is_rolled_back_when_the_eval_drops(curator_env):
    # Before: 3 passing tasks. After the merge: 2. The merge must be discarded.
    returns = iter([3, 2])
    rolled_back = []

    meta = curator_env["curator"].run_consolidation_with_eval(
        lambda: {"summary": "merged"},
        eval_runner=lambda ids: next(returns),
        rollback=lambda: rolled_back.append(True) or True,
        task_ids=["t1"],
    )

    assert meta["eval_gate"]["accepted"] is False
    assert meta["eval_gate"]["rolled_back"] is True
    assert rolled_back == [True]


def test_without_eval_tasks_the_merge_is_unevaluated_not_blocked(curator_env):
    meta = curator_env["curator"].run_consolidation_with_eval(
        lambda: {"summary": "merged"},
        eval_runner=None,
        rollback=None,
        task_ids=[],
    )

    assert meta["eval_gate"] == {"accepted": True, "evaluated": False}


def test_eval_task_discovery_reads_the_skills_field(curator_env, tmp_path):
    tasks = tmp_path / "tasks"
    tasks.mkdir()
    (tasks / "a.json").write_text(json.dumps({"id": "t-alpha", "skills": ["alpha"]}))
    (tasks / "b.json").write_text(json.dumps({"id": "t-beta", "skills": ["beta"]}))
    (tasks / "c.json").write_text(json.dumps({"id": "t-broken"}))
    (tasks / "d.json").write_text("{not json")

    found = curator_env["curator"].eval_task_ids_for_skills({"alpha"}, tasks_dir=tasks)

    assert found == ["t-alpha"]


def test_rejected_merge_restores_synthetic_overlapping_skills(curator_env):
    """End-to-end with the real snapshot/rollback over two overlapping skills."""
    curator = curator_env["curator"]
    backup = curator_env["backup"]
    skills = curator_env["home"] / "skills"

    _write_skill(skills, "alpha", "step one")
    _write_skill(skills, "beta", "step one")

    snapshot = backup.snapshot_skills(reason="test")
    assert snapshot is not None

    def merge():
        # The LLM pass would fold beta into alpha and delete beta.
        (skills / "alpha" / "SKILL.md").write_text(
            "---\nname: alpha\ndescription: merged skill.\n---\n\n# alpha\n\nstep one\n",
            encoding="utf-8",
        )
        shutil.rmtree(skills / "beta")
        return {"summary": "merged beta into alpha"}

    returns = iter([2, 1])
    meta = curator.run_consolidation_with_eval(
        merge,
        eval_runner=lambda ids: next(returns),
        rollback=lambda: backup.rollback(snapshot.name)[0],
        task_ids=["t1"],
    )

    assert meta["eval_gate"]["accepted"] is False
    assert meta["eval_gate"]["rolled_back"] is True
    assert (skills / "beta" / "SKILL.md").exists()
    assert "merged skill" not in (skills / "alpha" / "SKILL.md").read_text()
