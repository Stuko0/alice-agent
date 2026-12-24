#!/usr/bin/env python3
"""Offline golden eval harness — deterministic contracts, no LLM or network.

Loads ``evals/offline-golden.json`` and runs each named check with real imports
against an isolated temporary ``ALICE_HOME``. Emits a JSON report and exits
non-zero if any check fails, so CI catches regressions without credentials.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def check_undo_notice() -> None:
    assert "Files were not reverted" in (ROOT / "tui_gateway/server.py").read_text()
    assert "/rollback" in (ROOT / "tui_gateway/server.py").read_text()


def check_strict_worktree_guard() -> None:
    from alice_cli.execution_policy import guard_worktree_policy, resolve_execution_policy

    policy = resolve_execution_policy(
        {"security": {"execution_profile": "strict", "sandbox_backend": "off"}}
    )
    assert policy.require_worktree is True
    assert policy.capabilities_ok({"write"}) is False
    # A non-git temp dir has no worktree info; guard returns None there (nothing
    # to protect), but in a real git checkout on main branch it blocks.
    with tempfile.TemporaryDirectory() as td:
        import subprocess
        subprocess.run(["git", "init", "-q"], cwd=td, check=True)
        reason = guard_worktree_policy(td, "rm -rf x", policy, mutating=True)
        assert reason and "requires an isolated worktree" in reason


def check_bwrap_enforced() -> None:
    import shutil
    from alice_cli.execution_policy import resolve_execution_policy, wrap_local_command

    if not shutil.which("bwrap"):
        return  # CI runner without bwrap: skip OS-level assertion
    policy = resolve_execution_policy(
        {"security": {"execution_profile": "balanced", "sandbox_backend": "auto"}}
    )
    args, warning = wrap_local_command(["bash", "-c", "true"], "/tmp", policy)
    assert args[0] == "bwrap" and warning == ""
    assert "--ro-bind" in args and "--tmpfs" in args


def check_oauth_scopes() -> None:
    from agent.oauth_connections import resolve_scopes

    assert resolve_scopes("google", ["gmail_read", "bigquery"]) == [
        "https://www.googleapis.com/auth/gmail.readonly",
        "https://www.googleapis.com/auth/bigquery",
    ]


def check_provider_catalog_clean() -> None:
    from alice_cli.provider_catalog import provider_catalog
    from providers import list_providers

    cn = ("alibaba", "deepseek", "gmi", "kimi", "minimax", "qwen",
          "stepfun", "xiaomi", "zai", "tencent")
    assert not [d.slug for d in provider_catalog() if any(c in d.slug.lower() for c in cn)]
    assert not [p.name for p in list_providers() if any(c in p.name.lower() for c in cn)]


def check_cron_budgets() -> None:
    from cron.jobs import create_job

    os.environ["ALICE_HOME"] = tempfile.mkdtemp(prefix="alice-eval-cron-")
    job = create_job("check", "1h", max_runtime_seconds=90, max_retries=2, dead_letter=True)
    assert job["max_runtime_seconds"] == 90
    assert job["max_retries"] == 2 and job["dead_letter"] is True


def check_autonomy_off() -> None:
    import alice_cli.config as cfg_mod
    from alice_cli import goals

    os.environ["ALICE_HOME"] = tempfile.mkdtemp(prefix="alice-eval-goals-")
    orig = cfg_mod.load_config
    cfg_mod.load_config = lambda: {"autonomy": {"level": "off"}}
    try:
        assert goals.autonomy_level() == "off"
        try:
            goals.GoalManager("eval-session").set("do something")
            raise AssertionError("autonomy.level=off did not block goal creation")
        except RuntimeError:
            pass
    finally:
        cfg_mod.load_config = orig


def check_parallel_group() -> None:
    src = (ROOT / "tui_gateway/server.py").read_text()
    assert '"parallel_group"' in src
    assert "current_parallel_group" in (ROOT / "agent/tool_executor.py").read_text()


def check_worker_runner() -> None:
    from agent.worker_runner import (
        DelegateWorkerRunner,
        KanbanWorkerRunner,
        WorkerRunner,
        get_worker_runner,
    )

    assert issubclass(DelegateWorkerRunner, WorkerRunner)
    assert issubclass(KanbanWorkerRunner, WorkerRunner)
    assert isinstance(get_worker_runner("delegation"), DelegateWorkerRunner)
    assert isinstance(get_worker_runner("kanban"), KanbanWorkerRunner)


CHECKS = {
    "undo_notice": check_undo_notice,
    "strict_worktree_guard": check_strict_worktree_guard,
    "bwrap_enforced": check_bwrap_enforced,
    "oauth_scopes": check_oauth_scopes,
    "provider_catalog_clean": check_provider_catalog_clean,
    "cron_budgets": check_cron_budgets,
    "autonomy_off": check_autonomy_off,
    "parallel_group": check_parallel_group,
    "worker_runner": check_worker_runner,
}


def main() -> int:
    spec = json.loads((ROOT / "evals/offline-golden.json").read_text(encoding="utf-8"))
    results = []
    for case in spec["cases"]:
        fn = CHECKS.get(case["check"])
        try:
            if fn is None:
                raise KeyError(f"unknown check {case['check']}")
            fn()
            results.append({"id": case["id"], "status": "pass"})
        except Exception as exc:
            results.append({"id": case["id"], "status": "fail", "error": str(exc)})
    passed = sum(1 for r in results if r["status"] == "pass")
    print(json.dumps({"passed": passed, "total": len(results), "results": results}, indent=2))
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
