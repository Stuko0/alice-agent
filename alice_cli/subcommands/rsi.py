"""``alice rsi`` subcommand parser."""

from __future__ import annotations

from typing import Callable


def build_rsi_parser(subparsers) -> None:
    """Attach the ``rsi`` subcommand to ``subparsers``."""
    parser = subparsers.add_parser(
        "rsi",
        help="Self-improvement dashboard (skill effectiveness, trend, catalog cost)",
        description=(
            "Show how Alice's learning loop is doing: library size, skill-catalog "
            "prompt cost, per-skill effectiveness and task-success trend."
        ),
    )
    parser.add_argument("--json", action="store_true", help="Machine-readable output")
    parser.set_defaults(func=cmd_rsi)


def cmd_rsi(args) -> int:
    import json

    from agent.rsi_dashboard import build_rsi_dashboard, format_rsi_dashboard
    from agent.utility_store import read_turn_utility
    from tools.skill_usage import load_usage

    catalog_chars = 0
    try:
        from agent.prompt_builder import build_skills_system_prompt

        catalog_chars = len(build_skills_system_prompt())
    except Exception:  # noqa: BLE001 - catalog cost is optional context
        catalog_chars = 0

    data = build_rsi_dashboard(
        usage=load_usage(),
        turn_records=read_turn_utility(),
        catalog_chars=catalog_chars,
    )

    if getattr(args, "json", False):
        print(json.dumps(data, indent=2, ensure_ascii=False))
    else:
        print(format_rsi_dashboard(data))

    return 0
