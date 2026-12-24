"""``alice connect`` subcommand parser."""

from __future__ import annotations

from typing import Callable


def build_connect_parser(subparsers, *, cmd_connect: Callable) -> None:
    parser = subparsers.add_parser(
        "connect",
        help="Connect user-authorized third-party APIs via OAuth (e.g. Google Cloud)",
        description=(
            "Authorize Alice to call APIs in your own account with least-privilege "
            "scopes. Tokens stay in ~/.alice/connections/ and are never shown to the model."
        ),
    )
    subs = parser.add_subparsers(dest="connect_command", metavar="<subcommand>")
    subs.add_parser("list", help="List supported connections and their status")

    provider_arg = dict(help="Provider name (currently: google)")

    setup = subs.add_parser("setup", help="Install an OAuth Desktop client_secret.json")
    setup.add_argument("provider", **provider_arg)
    setup.add_argument("--client-secret", default="", help="Path to client_secret.json")

    auth = subs.add_parser("auth-url", help="Generate the OAuth authorization URL")
    auth.add_argument("provider", **provider_arg)
    auth.add_argument(
        "--capabilities",
        nargs="+",
        default=["all"],
        help="Least-privilege capabilities to request (e.g. gmail_read calendar bigquery)",
    )

    exchange = subs.add_parser("exchange", help="Exchange the redirected URL or code for tokens")
    exchange.add_argument("provider", **provider_arg)
    exchange.add_argument("code", help="Redirected URL or authorization code")

    status = subs.add_parser("status", help="Show connection status")
    status.add_argument("provider", **provider_arg)

    revoke = subs.add_parser("revoke", help="Revoke and delete local credentials")
    revoke.add_argument("provider", **provider_arg)

    parser.set_defaults(func=cmd_connect)
