"""``alice wiki`` subcommand parser and handler (profile-local knowledge base)."""

from __future__ import annotations

import argparse
import json
from typing import Any


def cmd_wiki(args: argparse.Namespace) -> None:
    from alice_cli.wiki import build_wiki

    report = build_wiki()
    if getattr(args, "json", False):
        print(json.dumps(report, indent=2, ensure_ascii=False))
        return
    print(f"✦ Wiki built in {report['wiki_dir']}")
    print(f"  Learned skills: {report['learned_skills']} · "
          f"Memory nodes: {report['memory_nodes']} · Edges: {report['edges']}")
    print("  Pages: " + ", ".join(report["pages"]))


def build_wiki_parser(subparsers: Any, *, cmd_wiki_handler: Any = cmd_wiki) -> None:
    p = subparsers.add_parser(
        "wiki",
        help="Build a profile-local wiki from the learning graph",
        description="Generate Markdown + llms.txt + graph.json under $ALICE_HOME/wiki (never published).",
    )
    p.add_argument("--json", action="store_true", default=False,
                   help="Print the build summary as JSON")
    p.set_defaults(func=cmd_wiki_handler)
