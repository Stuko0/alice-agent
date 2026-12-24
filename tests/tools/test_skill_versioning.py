"""A1.1: every skill write records a version (hash, parent, per-version outcomes)."""

import json
from pathlib import Path

import pytest


@pytest.fixture
def skills_home(tmp_path, monkeypatch):
    home = tmp_path / ".alice"
    (home / "skills").mkdir(parents=True)
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setenv("ALICE_HOME", str(home))
    # These modules bind paths at import time; reload so each test sees its own
    # isolated home even though the file shares one process.
    import importlib

    import tools.skill_manager_tool as smt
    import tools.skill_usage as su

    importlib.reload(su)
    importlib.reload(smt)
    return home


def _payload(raw):
    return json.loads(raw)


SKILL_MD = "---\nname: versioned-demo\ndescription: demo skill.\n---\n\n# body\n\none\n"


def test_two_patches_produce_two_versions_with_the_correct_parent(skills_home):
    from tools import skill_usage as su
    from tools.skill_manager_tool import skill_manage

    assert _payload(skill_manage(action="create", name="versioned-demo", content=SKILL_MD))["success"]
    assert _payload(
        skill_manage(action="patch", name="versioned-demo", old_string="body\n\none", new_string="body\n\ntwo")
    )["success"]
    assert _payload(
        skill_manage(action="patch", name="versioned-demo", old_string="body\n\ntwo", new_string="body\n\nthree")
    )["success"]

    record = su.get_record("versioned-demo")
    versions = su.version_summary(record)

    assert [v["action"] for v in versions] == ["create", "patch", "patch"]
    assert versions[0]["parent"] is None
    assert versions[1]["parent"] == versions[0]["hash"]
    assert versions[2]["parent"] == versions[1]["hash"]
    assert len({v["hash"] for v in versions}) == 3
    assert record["current_version"] == versions[-1]["hash"]


def test_a_support_file_write_is_its_own_version(skills_home):
    from tools import skill_usage as su
    from tools.skill_manager_tool import skill_manage

    skill_manage(action="create", name="versioned-demo", content=SKILL_MD)
    skill_manage(action="write_file", name="versioned-demo", file_path="references/api.md", file_content="# api\n")

    versions = su.version_summary(su.get_record("versioned-demo"))

    assert [v["action"] for v in versions] == ["create", "write_file"]
    assert versions[1]["parent"] == versions[0]["hash"]
    assert versions[1]["hash"] != versions[0]["hash"]
