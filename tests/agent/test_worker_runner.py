"""Tests for the unified WorkerRunner ABC and parallel-group metadata."""

from agent.worker_runner import (
    DelegateWorkerRunner,
    KanbanWorkerRunner,
    WorkerRunner,
    get_worker_runner,
)


def test_worker_runner_contract():
    assert issubclass(DelegateWorkerRunner, WorkerRunner)
    assert issubclass(KanbanWorkerRunner, WorkerRunner)
    assert isinstance(get_worker_runner("delegation"), DelegateWorkerRunner)
    assert isinstance(get_worker_runner("kanban"), KanbanWorkerRunner)


def test_delegate_runner_dispatch_and_list():
    import threading

    from tools import async_delegation as ad

    ad._reset_for_tests()
    block = threading.Event()
    runner = get_worker_runner("delegation")
    handle = runner.dispatch(
        goal="g", context=None, toolsets=[], role="leaf", model="",
        session_key="s1", runner=lambda: (block.wait(2), {})[1],
    )
    assert handle["status"] in {"dispatched", "running"}
    assert any(w["id"] == handle["delegation_id"] for w in runner.list_active())
    block.set()


def test_parallel_group_contextvar():
    from agent.tool_executor import _parallel_group_var, current_parallel_group

    assert current_parallel_group() == ""
    token = _parallel_group_var.set("abcd1234")
    try:
        assert current_parallel_group() == "abcd1234"
    finally:
        _parallel_group_var.reset(token)
