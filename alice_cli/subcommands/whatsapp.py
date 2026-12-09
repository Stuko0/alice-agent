"""``alice whatsapp`` subcommand parser.

Extracted verbatim from ``alice_cli/main.py:main()`` (god-file Phase 2).
Handler injected to avoid importing ``main``.
"""

from __future__ import annotations

from typing import Callable


def build_whatsapp_parser(subparsers, *, cmd_whatsapp: Callable) -> None:
    """Attach the ``whatsapp`` subcommand to ``subparsers``."""
    # =========================================================================
    # whatsapp command
    # =========================================================================
    whatsapp_parser = subparsers.add_parser(
        "whatsapp",
        help="Set up WhatsApp integration or check its live status",
        description=(
            "Configure WhatsApp and pair via QR code, or inspect the running "
            "Baileys bridge with `alice whatsapp status`."
        ),
    )
    whatsapp_parser.add_argument(
        "action",
        nargs="?",
        choices=("setup", "status"),
        default="setup",
        help="setup (default) runs the pairing wizard; status prints bridge health",
    )
    whatsapp_parser.add_argument(
        "--json",
        action="store_true",
        help="Machine-readable output for `status`",
    )
    whatsapp_parser.set_defaults(func=cmd_whatsapp)
