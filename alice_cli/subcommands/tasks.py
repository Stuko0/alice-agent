"""``alice tasks`` subcommand parser."""

from __future__ import annotations

from typing import Callable


def build_tasks_parser(subparsers, *, cmd_tasks: Callable) -> None:
    parser = subparsers.add_parser(
        "tasks",
        help="Inspect and control background processes and subagents",
        description=(
            "Unified view of terminal background processes (including those "
            "recovered from a gateway restart) and async delegations."
        ),
    )
    subs = parser.add_subparsers(dest="tasks_command", metavar="<subcommand>")
    subs.add_parser("list", help="List background tasks")

    logs = subs.add_parser("logs", help="Print a process's output buffer")
    logs.add_argument("task_id", help="Process session ID")

    kill = subs.add_parser("kill", help="Stop a process or subagent")
    kill.add_argument("task_id", help="Task ID")

    subs.add_parser("clear", help="Clear the stale process checkpoint")
    parser.set_defaults(func=cmd_tasks)
