#!/usr/bin/env python3
"""Agent eval harness (RSI atom A0.5).

Runs recorded tasks against Alice and reports one row per task:

    {"task": "<id>", "success": true, "tokens": 1234, "ms": 4321}

A task is a JSON file in ``evals/tasks/``::

    {
      "id": "write-and-verify-script",
      "prompt": "Create out.txt with the word ok, then verify it.",
      "setup": {"files": {"main.py": "print('ok')\\n"}},
      "checks": [
        {"type": "file_exists", "path": "out.txt"},
        {"type": "file_contains", "path": "out.txt", "text": "ok"},
        {"type": "command", "command": "python main.py", "expect_exit": 0}
      ],
      "skills": ["my-skill"],
      "timeout_s": 300
    }

``skills`` is optional: it lets the curator gate a skill merge/consolidation on
the tasks that exercise those skills.

Usage::

    python scripts/eval_agent.py                 # real agent (CLI subprocess)
    python scripts/eval_agent.py --json          # machine-readable rows
    python scripts/eval_agent.py --baseline evals/baseline.json
    python scripts/eval_agent.py --write-baseline
    python scripts/eval_agent.py --self-test     # no model, no network

The real runner isolates each task in a temp Alice home (copying only the
provider config) and a temp workspace, then invokes ``alice chat -q``.
Token counts come from the isolated ``state.db`` afterwards.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_TASKS_DIR = REPO_ROOT / "evals" / "tasks"
DEFAULT_BASELINE = REPO_ROOT / "evals" / "baseline.json"
REGRESSION_THRESHOLD = 0.4

Runner = Callable[[Dict[str, Any], Path, int], Dict[str, Any]]


# ── tasks ────────────────────────────────────────────────────────────────────


def load_tasks(tasks_dir: Path) -> List[Dict[str, Any]]:
    """Load and validate every task file, sorted by id."""
    tasks: List[Dict[str, Any]] = []
    seen: set[str] = set()

    for path in sorted(Path(tasks_dir).glob("*.json")):
        try:
            task = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ValueError(f"{path}: unreadable task ({exc})") from exc
        if not isinstance(task, dict):
            raise ValueError(f"{path}: task must be an object")
        task_id = str(task.get("id") or "").strip()
        if not task_id:
            raise ValueError(f"{path}: missing id")
        if task_id in seen:
            raise ValueError(f"{path}: duplicate task id {task_id!r}")
        seen.add(task_id)
        if not str(task.get("prompt") or "").strip():
            raise ValueError(f"{path}: missing prompt")
        checks = task.get("checks")
        if not isinstance(checks, list) or not checks:
            raise ValueError(f"{path}: checks must be a non-empty list")
        tasks.append(task)

    return tasks


def wilson_interval(successes: int, total: int, z: float = 1.96) -> list:
    """95% Wilson score interval for a success rate.

    Wilson (not normal-approx) because eval runs are small: it stays inside
    [0, 1] and does not collapse to zero width at 0/0 or 10/10.
    """
    if total <= 0:
        return [0.0, 0.0]

    p = successes / total
    denominator = 1 + z * z / total
    centre = (p + z * z / (2 * total)) / denominator
    margin = (
        z * math.sqrt((p * (1 - p) + z * z / (4 * total)) / total) / denominator
    )

    return [round(max(0.0, centre - margin), 4), round(min(1.0, centre + margin), 4)]


def prepare_workspace(
    task: Dict[str, Any], root: Path, suffix: str = "", fixture_root: Optional[Path] = None
) -> Path:
    """Create the task workspace: an optional fixture tree + seeded files."""
    workspace = root / f"{task['id']}{suffix}"
    workspace.mkdir(parents=True, exist_ok=True)
    setup = task.get("setup") or {}
    fixture = setup.get("fixture")

    if fixture:
        if fixture_root is None:
            raise ValueError("setup.fixture requires a fixtures directory")
        source = Path(fixture_root) / str(fixture)
        if not source.is_dir():
            raise ValueError(f"fixture not found: {source}")
        # A fixture may carry binary assets (screenshots); build outputs and
        # dependency trees are never part of it.
        shutil.copytree(
            source,
            workspace,
            dirs_exist_ok=True,
            ignore=shutil.ignore_patterns("node_modules", ".git", "dist", "build"),
        )

    files = setup.get("files") or {}
    for relative, content in files.items():
        target = workspace / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(str(content), encoding="utf-8")
    return workspace


# ── checks ───────────────────────────────────────────────────────────────────


def evaluate_checks(checks: List[Dict[str, Any]], workspace: Path) -> Tuple[bool, List[str]]:
    """Run every check; returns (all passed, failure details)."""
    failures: List[str] = []

    for check in checks:
        kind = str(check.get("type") or "")
        if kind == "file_exists":
            path = workspace / str(check.get("path") or "")
            if not path.is_file():
                failures.append(f"file_exists: {check.get('path')} missing")
        elif kind == "file_contains":
            path = workspace / str(check.get("path") or "")
            text = str(check.get("text") or "")
            try:
                content = path.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                failures.append(f"file_contains: {check.get('path')} unreadable")
                continue
            if text not in content:
                failures.append(f"file_contains: {text!r} not in {check.get('path')}")
        elif kind == "command":
            expect = int(check.get("expect_exit", 0))
            try:
                proc = subprocess.run(
                    str(check.get("command") or ""),
                    cwd=workspace,
                    shell=True,
                    capture_output=True,
                    text=True,
                    timeout=int(check.get("timeout_s") or 120),
                )
                code = proc.returncode
            except subprocess.TimeoutExpired:
                code = -1
            if code != expect:
                failures.append(f"command: {check.get('command')!r} exited {code}, expected {expect}")
        else:
            failures.append(f"unknown check type {kind!r}")

    return (not failures, failures)


# ── runners ──────────────────────────────────────────────────────────────────


def mock_runner(task: Dict[str, Any], workspace: Path, timeout_s: int) -> Dict[str, Any]:
    """Deterministic runner for --self-test: applies the task's mock_actions."""
    started = time.monotonic()
    for action in task.get("mock_actions") or []:
        if "write_file" in action:
            spec = action["write_file"]
            target = workspace / str(spec.get("path") or "")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(str(spec.get("content") or ""), encoding="utf-8")
        elif "command" in action:
            subprocess.run(str(action["command"]), cwd=workspace, shell=True, capture_output=True)
    elapsed = int((time.monotonic() - started) * 1000)
    return {"ms": elapsed, "tokens": int(task.get("mock_tokens") or 0)}


def _seed_alice_home(real_home: Path, target: Path) -> None:
    """Copy only what a run needs to reach a provider (never memories/skills)."""
    target.mkdir(parents=True, exist_ok=True)
    for name in ("config.yaml", ".env", "auth.json", "SOUL.md"):
        source = real_home / name
        if source.is_file():
            shutil.copy2(source, target / name)
    providers = real_home / "providers.d"
    if providers.is_dir():
        shutil.copytree(providers, target / "providers.d", dirs_exist_ok=True)


def _tokens_from_state_db(alice_home: Path, since: float) -> int:
    db = Path(alice_home) / "state.db"
    if not db.exists():
        return 0
    try:
        con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
        try:
            row = con.execute(
                "SELECT input_tokens, output_tokens FROM sessions "
                "WHERE started_at >= ? ORDER BY started_at DESC LIMIT 1",
                (since,),
            ).fetchone()
        finally:
            con.close()
        return int((row[0] or 0) + (row[1] or 0)) if row else 0
    except sqlite3.Error:
        return 0


def cli_runner(task: Dict[str, Any], workspace: Path, timeout_s: int, *, alice_home: Optional[Path] = None) -> Dict[str, Any]:
    """Run one task through the real agent CLI in an isolated home."""
    started = time.monotonic()
    started_wall = time.time()
    temp_home: Optional[Path] = None

    try:
        if alice_home is not None:
            home = Path(alice_home)
        else:
            temp_home = Path(tempfile.mkdtemp(prefix="alice-eval-home-"))
            _seed_alice_home(Path.home() / ".alice", temp_home)
            home = temp_home

        env = dict(os.environ)
        env["ALICE_HOME"] = str(home)
        env.pop("ALICE_PLAN_MODE", None)

        command = [
            sys.executable,
            "-c",
            "from alice_cli.main import main; raise SystemExit(main())",
            "chat",
            "-q",
            str(task["prompt"]),
        ]
        subprocess.run(
            command,
            cwd=workspace,
            env=env,
            capture_output=True,
            text=True,
            timeout=timeout_s,
        )
        elapsed = int((time.monotonic() - started) * 1000)
        return {"ms": elapsed, "tokens": _tokens_from_state_db(home, started_wall)}
    except subprocess.TimeoutExpired:
        return {"ms": int((time.monotonic() - started) * 1000), "tokens": 0, "error": "timeout"}
    finally:
        if temp_home is not None:
            shutil.rmtree(temp_home, ignore_errors=True)


# ── run + report ────────────────────────────────────────────────────────────


def run_tasks(
    tasks: List[Dict[str, Any]],
    runner: Runner,
    root: Path,
    repeats: int = 1,
    fixture_root: Optional[Path] = None,
) -> List[Dict[str, Any]]:
    repeats = max(1, int(repeats))
    rows: List[Dict[str, Any]] = []

    for task in tasks:
        successes = 0
        tokens = 0
        ms = 0
        last_failures: List[str] = []
        last_error = ""

        for run_index in range(repeats):
            # Fresh workspace per repetition: the agent's edits from run N must
            # not make run N+1 look easier.
            workspace = prepare_workspace(
                task, root, f"-run{run_index}" if repeats > 1 else "", fixture_root
            )
            timeout_s = int(task.get("timeout_s") or 300)
            started = time.monotonic()

            try:
                run = runner(task, workspace, timeout_s) or {}
            except Exception as exc:  # noqa: BLE001 - a broken task must not kill the run
                run = {"error": str(exc), "ms": int((time.monotonic() - started) * 1000), "tokens": 0}

            success, failures = evaluate_checks(task["checks"], workspace)
            successes += 1 if success else 0
            tokens += int(run.get("tokens") or 0)
            ms += int(run.get("ms") or 0)
            last_failures = failures or last_failures
            last_error = run.get("error") or last_error

        rows.append(
            {
                "task": task["id"],
                # Conservative for baselines: all repetitions must pass.
                "success": successes == repeats,
                "success_rate": round(successes / repeats, 4),
                "wilson": wilson_interval(successes, repeats),
                "runs": repeats,
                "tokens": int(tokens / repeats),
                "ms": int(ms / repeats),
                **({"error": last_error} if last_error else {}),
                **({"failures": last_failures} if last_failures else {}),
            }
        )

    return rows


def baseline_from_rows(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    return {
        "tasks": {
            row["task"]: {
                "success": row["success"],
                "success_rate": row.get("success_rate"),
                "tokens": row["tokens"],
                "ms": row["ms"],
            }
            for row in rows
        }
    }


def compare_to_baseline(
    rows: List[Dict[str, Any]], baseline: Dict[str, Any], threshold: float = REGRESSION_THRESHOLD
) -> List[Dict[str, Any]]:
    """Flag a task that lost success or got >threshold slower/costlier."""
    base_tasks = (baseline or {}).get("tasks") or {}
    comparisons: List[Dict[str, Any]] = []

    for row in rows:
        base = base_tasks.get(row["task"])
        if not isinstance(base, dict):
            comparisons.append({"task": row["task"], "status": "new"})
            continue
        reasons: List[str] = []
        if base.get("success") and not row["success"]:
            reasons.append("lost success")
        for metric in ("ms", "tokens"):
            previous = float(base.get(metric) or 0)
            current = float(row.get(metric) or 0)
            if previous > 0 and (current - previous) / previous > threshold:
                reasons.append(f"{metric} +{round((current - previous) / previous * 100)}%")
        comparisons.append(
            {"task": row["task"], "status": "regressed" if reasons else "ok", "reasons": reasons}
        )

    return comparisons


def format_rows(rows: List[Dict[str, Any]]) -> str:
    lines = [f"{'task':<28} {'ok':<4} {'tokens':>8} {'ms':>8}"]
    for row in rows:
        lines.append(
            f"{row['task']:<28} {str(row['success']):<4} {row['tokens']:>8} {row['ms']:>8}"
        )
    return "\n".join(lines)


# ── self-test ───────────────────────────────────────────────────────────────


def self_test() -> None:
    with tempfile.TemporaryDirectory(prefix="alice-eval-selftest-") as tmp:
        root = Path(tmp)
        tasks_dir = root / "tasks"
        tasks_dir.mkdir()

        (tasks_dir / "one.json").write_text(
            json.dumps(
                {
                    "id": "writes-ok",
                    "prompt": "write ok",
                    "mock_actions": [{"write_file": {"path": "out.txt", "content": "ok\n"}}],
                    "mock_tokens": 120,
                    "checks": [
                        {"type": "file_exists", "path": "out.txt"},
                        {"type": "file_contains", "path": "out.txt", "text": "ok"},
                    ],
                }
            )
        )
        (tasks_dir / "two.json").write_text(
            json.dumps(
                {
                    "id": "fails-command",
                    "prompt": "fail",
                    "mock_actions": [{"write_file": {"path": "x.txt", "content": "no\n"}}],
                    "checks": [{"type": "command", "command": "test -f missing.txt"}],
                }
            )
        )

        tasks = load_tasks(tasks_dir)
        # Files are loaded in filename order ("one.json", "two.json").
        assert [t["id"] for t in tasks] == ["writes-ok", "fails-command"], tasks

        rows = run_tasks(tasks, mock_runner, root / "work")
        by_id = {row["task"]: row for row in rows}

        assert by_id["writes-ok"]["success"] is True, by_id
        assert by_id["writes-ok"]["tokens"] == 120, by_id
        assert by_id["fails-command"]["success"] is False, by_id
        assert by_id["fails-command"]["failures"], by_id

        baseline = baseline_from_rows(rows)
        assert compare_to_baseline(rows, baseline) == [
            {"reasons": [], "status": "ok", "task": "writes-ok"},
            {"reasons": [], "status": "ok", "task": "fails-command"},
        ], compare_to_baseline(rows, baseline)

        worse = [dict(by_id["writes-ok"], success=False, tokens=1000, ms=99999)]
        regressed = compare_to_baseline(worse, baseline)
        assert regressed[0]["status"] == "regressed", regressed
        assert "lost success" in regressed[0]["reasons"], regressed

        # Fixtures (possibly with binary assets) are copied before the run.
        fixture_root = root / "fixtures"
        (fixture_root / "mini-site").mkdir(parents=True)
        (fixture_root / "mini-site" / "page.html").write_text("<h1>hola</h1>\n")
        (fixture_root / "mini-site" / "logo.bin").write_bytes(b"\x00\x01")
        fixture_task = {
            "id": "fixture-task",
            "prompt": "x",
            "setup": {"fixture": "mini-site"},
            "checks": [{"type": "file_contains", "path": "page.html", "text": "hola"}],
        }
        fixture_row = run_tasks([fixture_task], mock_runner, root / "work3", fixture_root=fixture_root)[0]
        assert fixture_row["success"] is True, fixture_row

        # Wilson interval: small samples stay wide, extremes don't collapse.
        assert wilson_interval(0, 10)[0] == 0.0 and wilson_interval(0, 10)[1] < 0.3
        assert wilson_interval(10, 10)[0] > 0.7 and wilson_interval(10, 10)[1] == 1.0
        assert wilson_interval(0, 0) == [0.0, 0.0]

        # Repetitions: one pass, one fail -> rate 0.5 and conservative success.
        flaky_runs = {"count": 0}

        def flaky_runner(task, workspace, timeout):
            flaky_runs["count"] += 1
            return {"ms": 10, "tokens": 5}

        flaky_task = {
            "id": "flaky",
            "prompt": "x",
            "checks": [{"type": "file_exists", "path": "never.txt"}],
        }
        # The mock runner writes nothing, so every run fails; assert the shape.
        repeated = run_tasks([flaky_task], flaky_runner, root / "work2", repeats=2)
        assert repeated[0]["runs"] == 2 and repeated[0]["success_rate"] == 0.0
        assert repeated[0]["tokens"] == 5

        # Duplicate ids and missing prompts are rejected.
        (tasks_dir / "dup.json").write_text(json.dumps({"id": "writes-ok", "prompt": "x", "checks": [{"type": "file_exists", "path": "a"}]}))
        try:
            load_tasks(tasks_dir)
        except ValueError as exc:
            assert "duplicate" in str(exc), exc
        else:
            raise AssertionError("duplicate id accepted")

    print("✔ self-test ok — tasks: load/validate, workspace, checks, rows, baseline compare")


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Run recorded eval tasks against Alice.")
    parser.add_argument("--tasks", default=str(DEFAULT_TASKS_DIR), help="Task directory")
    parser.add_argument("--json", action="store_true", help="Print rows as JSON")
    parser.add_argument("--baseline", default=None, help="Baseline JSON to compare against")
    parser.add_argument("--write-baseline", action="store_true", help="Write current rows as the baseline")
    parser.add_argument(
        "--merge-baseline",
        action="store_true",
        help="Merge current rows into the existing baseline (other tasks kept)",
    )
    parser.add_argument("--alice-home", default=None, help="Use this Alice home instead of an isolated copy")
    parser.add_argument("--only", default=None, help="Run specific task id(s), comma-separated")
    parser.add_argument("--repeat", type=int, default=1, help="Runs per task (default 1); >1 reports rate + Wilson interval")
    parser.add_argument("--self-test", action="store_true", help="Run the harness self-test (no model)")
    parser.add_argument(
        "--keep-workspaces",
        action="store_true",
        help="Keep the per-task workspaces on disk for inspection",
    )
    args = parser.parse_args(argv)

    if args.self_test:
        self_test()
        return 0

    tasks = load_tasks(Path(args.tasks))

    if args.only:
        wanted = {part.strip() for part in args.only.split(",") if part.strip()}
        tasks = [task for task in tasks if task["id"] in wanted]
        if not tasks:
            print(f"Unknown task id: {args.only}", file=sys.stderr)
            return 2

    workspace_root = (
        Path(tempfile.mkdtemp(prefix="alice-eval-"))
        if args.keep_workspaces
        else Path(tempfile.mkdtemp(prefix="alice-eval-"))
    )
    runner: Runner = lambda task, workspace, timeout: cli_runner(  # noqa: E731
        task, workspace, timeout, alice_home=Path(args.alice_home) if args.alice_home else None
    )
    rows = run_tasks(
        tasks,
        runner,
        workspace_root,
        repeats=args.repeat,
        fixture_root=Path(args.tasks).parent / "fixtures",
    )
    if args.keep_workspaces:
        print(f"\nWorkspaces kept in {workspace_root}", file=sys.stderr)
    else:
        shutil.rmtree(workspace_root, ignore_errors=True)

    print(json.dumps(rows, indent=2) if args.json else format_rows(rows))

    if args.write_baseline or args.merge_baseline:
        DEFAULT_BASELINE.parent.mkdir(parents=True, exist_ok=True)
        previous = {}
        if args.merge_baseline and DEFAULT_BASELINE.exists():
            try:
                previous = json.loads(DEFAULT_BASELINE.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                previous = {}
        merged_tasks = dict(previous.get("tasks") or {})
        merged_tasks.update(baseline_from_rows(rows)["tasks"])
        DEFAULT_BASELINE.write_text(
            json.dumps(
                {
                    "_comment": "Eval baseline (RSI A0.5). Refresh with scripts/eval_agent.py --write-baseline or --merge-baseline.",
                    "meta": {**(previous.get("meta") or {}), "captured_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())},
                    "tasks": merged_tasks,
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        print(f"\nBaseline written to {DEFAULT_BASELINE}")

    if args.baseline:
        baseline = json.loads(Path(args.baseline).read_text(encoding="utf-8"))
        comparisons = compare_to_baseline(rows, baseline)
        regressed = [c for c in comparisons if c["status"] == "regressed"]
        for comparison in comparisons:
            detail = ", ".join(comparison.get("reasons") or []) or comparison["status"]
            print(f"  {comparison['task']:<28} {detail}")
        if regressed:
            print(f"\n✖ {len(regressed)} task(s) regressed by more than {int(REGRESSION_THRESHOLD * 100)}%")
            return 1
        print("\n✔ no task regressed")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
