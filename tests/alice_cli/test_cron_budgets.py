"""Tests for cron budgets and scoped delegation interruption."""

from cron.jobs import create_job


def test_create_job_with_budgets(tmp_path, monkeypatch):
    monkeypatch.setenv("ALICE_HOME", str(tmp_path / "alice"))
    job = create_job(
        "check disk", "1h",
        max_runtime_seconds=120,
        max_retries=3,
        dead_letter=True,
    )
    assert job["max_runtime_seconds"] == 120
    assert job["max_retries"] == 3
    assert job["dead_letter"] is True
    assert job["consecutive_failures"] == 0


def test_interrupt_session_scoped():
    from tools import async_delegation as ad

    import threading

    ad._reset_for_tests()
    called = []
    block = threading.Event()
    ad.dispatch_async_delegation(
        goal="a", context=None, toolsets=[], role="leaf", model="",
        session_key="s1", runner=lambda: (block.wait(2), {})[1],
        interrupt_fn=lambda: (called.append("s1"), block.set()),
    )
    ad.dispatch_async_delegation(
        goal="b", context=None, toolsets=[], role="leaf", model="",
        session_key="s2", runner=lambda: (block.wait(2), {})[1],
        interrupt_fn=lambda: (called.append("s2"), block.set()),
    )
    assert ad.interrupt_session("s1") == 1
    assert called == ["s1"]
    ad.interrupt_all()
