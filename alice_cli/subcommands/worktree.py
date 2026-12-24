"""``alice worktree`` subcommand parser."""

from __future__ import annotations

from typing import Callable


def build_worktree_parser(subparsers, *, cmd_worktree: Callable) -> None:
    parser = subparsers.add_parser(
        "worktree",
        help="Create and manage isolated git worktrees for Alice tasks",
        description=(
            "Work in an isolated checkout so the agent never edits your main "
            "working tree. Use `alice worktree start`, cd into the printed "
            "path, and `alice worktree finish` when done."
        ),
    )
    subs = parser.add_subparsers(dest="worktree_command", metavar="<subcommand>")

    subs.add_parser("start", help="Create a fresh worktree and branch")
    subs.add_parser("list", help="List worktrees and mark the active one")

    finish = subs.add_parser("finish", help="Remove the active worktree")
    finish.add_argument(
        "--force",
        action="store_true",
        help="Discard uncommitted changes in the worktree",
    )

    subs.add_parser("prune", help="Prune stale worktrees older than 24h")

    parser.set_defaults(func=cmd_worktree)
