"""``alice batch`` and ``alice review`` subcommand parsers."""

from __future__ import annotations

from typing import Callable


def build_batch_parser(subparsers, *, cmd_batch: Callable) -> None:
    parser = subparsers.add_parser(
        "batch",
        help="Run multiple prompts in parallel isolated git worktrees",
        description=(
            "Each prompt runs in its own git worktree via `alice -z`. "
            "Worktrees are kept for diff review and cleanup with `alice worktree`."
        ),
    )
    parser.add_argument("prompts", nargs="+", help="Prompts to run (one per worktree)")
    parser.add_argument("--workers", type=int, default=2, help="Max concurrent worktrees (1-4)")
    parser.add_argument("--model", default="", help="Model override for child runs")
    parser.add_argument("--dry-run", action="store_true", help="Create worktrees but do not run the agent")
    parser.add_argument("--json", action="store_true", help="Emit JSON results")
    parser.set_defaults(func=cmd_batch)


def build_review_parser(subparsers, *, cmd_review: Callable) -> None:
    parser = subparsers.add_parser(
        "review",
        help="Accept or reject agent-created skills",
        description="Inspect skills proposed by the self-improvement loop before accepting them.",
    )
    subs = parser.add_subparsers(dest="review_command", metavar="<subcommand>")
    subs.add_parser("list", help="List agent-created skills and their state")

    for verb, help_text in (
        ("accept", "Accept (pin) a skill so it is exempt from auto-archive"),
        ("reject", "Archive a skill immediately"),
    ):
        p = subs.add_parser(verb, help=help_text)
        p.add_argument("skill", help="Skill name")
    parser.set_defaults(func=cmd_review)
