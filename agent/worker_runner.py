"""Shared worker-spawning contract for concurrent agent execution.

Kanban dispatch (``alice_cli.kanban_db._default_spawn``) and async delegation
(``tools.async_delegation``) historically had two unrelated spawn/cancel paths.
This ABC gives both one interface so callers and future orchestrators can
dispatch, interrupt, and inspect workers uniformly without special-casing
either subsystem. Prompt caching is unaffected: workers run in isolated
contexts/processes.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, Callable, Dict, List, Optional


class WorkerRunner(ABC):
    """Uniform contract for spawning and cancelling background workers."""

    kind: str = "base"

    @abstractmethod
    def dispatch(self, **kwargs: Any) -> Dict[str, Any]:
        """Spawn a worker; return a handle dict with at least ``id`` and ``status``."""

    @abstractmethod
    def interrupt(self, worker_id: str, reason: str = "stopped") -> bool:
        """Signal one worker to stop. Return True if a signal was delivered."""

    @abstractmethod
    def list_active(self) -> List[Dict[str, Any]]:
        """Return active workers as dicts with ``id``, ``kind`` and ``status``."""


class DelegateWorkerRunner(WorkerRunner):
    """Adapter over ``tools.async_delegation`` (in-process child agents)."""

    kind = "delegation"

    def dispatch(self, **kwargs: Any) -> Dict[str, Any]:
        from tools.async_delegation import dispatch_async_delegation

        return dispatch_async_delegation(
            goal=kwargs["goal"],
            context=kwargs.get("context"),
            toolsets=kwargs.get("toolsets"),
            role=kwargs.get("role", "leaf"),
            model=kwargs.get("model") or "",
            session_key=kwargs.get("session_key") or "",
            runner=kwargs["runner"],
            interrupt_fn=kwargs.get("interrupt_fn"),
        )

    def interrupt(self, worker_id: str, reason: str = "stopped") -> bool:
        from tools.delegate_tool import interrupt_subagent

        return bool(interrupt_subagent(worker_id))

    def list_active(self) -> List[Dict[str, Any]]:
        from tools.async_delegation import list_async_delegations

        return [
            {"id": d.get("delegation_id", ""), "kind": self.kind,
             "status": d.get("status", ""), "session_key": d.get("session_key", "")}
            for d in list_async_delegations()
            if d.get("status") == "running"
        ]


class KanbanWorkerRunner(WorkerRunner):
    """Adapter over ``alice_cli.kanban_db._default_spawn`` (profile subprocesses)."""

    kind = "kanban"

    def dispatch(self, **kwargs: Any) -> Dict[str, Any]:
        from alice_cli.kanban_db import _default_spawn

        task = kwargs["task"]
        pid = _default_spawn(
            task, kwargs.get("workspace") or "", board=kwargs.get("board")
        )
        return {
            "id": task.id,
            "kind": self.kind,
            "status": "running" if pid else "failed",
            "pid": pid,
        }

    def interrupt(self, worker_id: str, reason: str = "stopped") -> bool:
        import os
        import signal

        from alice_cli.kanban_db import connect, get_task, kanban_db_path

        conn = connect(kanban_db_path())
        try:
            task = get_task(conn, worker_id)
        finally:
            conn.close()
        pid = getattr(task, "pid", None) if task else None
        if not pid:
            return False
        try:
            os.kill(int(pid), signal.SIGTERM)
            return True
        except (OSError, ValueError, TypeError):
            return False

    def list_active(self) -> List[Dict[str, Any]]:
        from alice_cli.kanban_db import connect, kanban_db_path

        conn = connect(kanban_db_path())
        try:
            rows = conn.execute(
                "SELECT task_id AS id, pid FROM task_runs WHERE status = 'running'"
            ).fetchall()
            return [
                {"id": r["id"], "kind": self.kind, "status": "running", "pid": r["pid"]}
                for r in rows
            ]
        except Exception:
            return []
        finally:
            conn.close()


def get_worker_runner(kind: str) -> WorkerRunner:
    runners = {"delegation": DelegateWorkerRunner, "kanban": KanbanWorkerRunner}
    if kind not in runners:
        raise ValueError(f"Unknown worker runner: {kind}. Valid: {', '.join(runners)}")
    return runners[kind]()
