"""``alice purpose`` subcommand — inspect and apply purpose presets.

Purpose presets are additive bundles of skills, toolsets, plugins and MCP
servers. They are usually selected during first-run setup (``alice setup
purpose``); this subcommand exposes the same engine non-interactively and
lets you inspect or revert what was applied.
"""

from __future__ import annotations

import sys
from typing import Callable


def build_purpose_parser(subparsers) -> None:
    parser = subparsers.add_parser(
        "purpose",
        help="Show or apply purpose presets (skills/toolsets/plugins/MCPs)",
        description=(
            "List available purpose presets, apply one (additive only), or "
            "revert a previously applied preset."
        ),
    )
    parser.add_argument(
        "preset",
        nargs="?",
        help="Preset id to apply (see 'alice purpose --list')",
    )
    parser.add_argument(
        "--list", action="store_true", help="List available presets"
    )
    parser.add_argument(
        "--suggest",
        metavar="TEXT",
        help="Suggest presets for a free-text description (no changes)",
    )
    parser.add_argument(
        "--apply",
        metavar="ID[,ID...]",
        help="Apply one or more presets (comma-separated)",
    )
    parser.add_argument(
        "--revert",
        metavar="ID",
        help="Revert a previously applied preset",
    )
    parser.set_defaults(func=cmd_purpose)


def _print_presets(presets) -> None:
    for preset in presets:
        print(f"  {preset.id:<12} {preset.label} — {preset.description}")
        bits = []
        if preset.skills:
            bits.append(f"skills: {len(preset.skills)}")
        if preset.toolsets:
            bits.append(f"toolsets: {len(preset.toolsets)}")
        if preset.plugins:
            bits.append(f"plugins: {len(preset.plugins)}")
        if preset.mcps:
            bits.append(f"mcps: {len(preset.mcps)}")
        if bits:
            print(f"  {'':<12} {', '.join(bits)}")


def cmd_purpose(args) -> int:
    from alice_cli.presets import (
        applied_presets,
        apply_presets,
        get_preset,
        list_presets,
        revert_preset,
        suggest_presets,
    )
    from alice_cli.config import load_config, save_config

    presets = list_presets()

    if args.suggest is not None:
        matches = suggest_presets(args.suggest)
        if not matches:
            print("No matching presets. Try 'alice purpose --list'.")
            return 1
        print("Suggested presets:")
        _print_presets(matches)
        return 0

    if args.apply or args.preset:
        raw = args.apply or args.preset
        ids = [p.strip().lower() for p in str(raw).split(",") if p.strip()]
        unknown = [pid for pid in ids if get_preset(pid) is None]
        if unknown:
            print(f"Unknown preset(s): {', '.join(unknown)}")
            print("Run 'alice purpose --list' to see available presets.")
            return 1
        config = load_config()
        summary = apply_presets(config, ids, platform="cli")
        save_config(config)
        for pid, changes in summary["applied"].items():
            preset = get_preset(pid)
            label = preset.label if preset else pid
            total = sum(len(v) for v in changes.values())
            print(f"Applied '{label}' — {total} change(s).")
        return 0

    if args.revert:
        config = load_config()
        ok = revert_preset(config, args.revert.strip().lower())
        if not ok:
            print(f"Preset '{args.revert}' was not applied.")
            return 1
        save_config(config)
        print(f"Reverted preset '{args.revert}'.")
        return 0

    # Default / --list: show presets and what's currently applied.
    print("Available purpose presets:")
    _print_presets(presets)
    config = load_config()
    applied = applied_presets(config)
    if applied:
        print()
        print("Currently applied:")
        for pid in applied:
            print(f"  {pid}")
        print()
        print("Revert one with: alice purpose --revert <id>")
    return 0
