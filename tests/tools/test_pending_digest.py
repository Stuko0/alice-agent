"""A9.3: staged writes surface in a digest and disappear after approval."""

import pytest

from alice_cli.pending_digest import format_pending_digest
from tools import write_approval as wa


@pytest.fixture(autouse=True)
def _home(tmp_path, monkeypatch):
    monkeypatch.setenv("ALICE_HOME", str(tmp_path))
    return tmp_path


def test_empty_digest_formats_to_none():
    assert wa.pending_digest()["total"] == 0
    assert format_pending_digest(wa.pending_digest()) is None


def test_staged_write_appears_and_disappears_after_approval():
    record = wa.stage_write(
        wa.SKILLS,
        {"action": "add_lesson", "name": "demo", "content": "x"},
        summary="add lesson to demo",
        origin="background_review",
    )

    digest = wa.pending_digest()

    assert digest["total"] == 1
    assert digest["by_subsystem"] == {"skills": 1, "memory": 0}

    text = format_pending_digest(digest)

    assert "1 skill write" in text
    assert "add lesson to demo" in text
    assert "/skills pending" in text

    # Approval applies then discards the record; the badge must drop it.
    assert wa.discard_pending(wa.SKILLS, record["id"]) is True
    assert format_pending_digest(wa.pending_digest()) is None


def test_both_subsystems_are_summarized():
    wa.stage_write(wa.SKILLS, {"action": "patch", "name": "s"}, summary="patch s", origin="background_review")
    wa.stage_write(wa.MEMORY, {"action": "add", "content": "m"}, summary="remember m", origin="foreground")

    text = format_pending_digest(wa.pending_digest())

    assert "2 write(s)" in text
    assert "1 skill write, 1 memory write" in text
    assert "/memory pending" in text


def test_items_are_limited():
    for index in range(5):
        wa.stage_write(
            wa.SKILLS,
            {"action": "patch", "name": f"s{index}"},
            summary=f"patch {index}",
            origin="background_review",
        )

    text = format_pending_digest(wa.pending_digest(limit=1), limit=1)

    assert text.count("•") == 1
