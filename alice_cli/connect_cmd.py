"""``alice connect`` — manage user-authorized OAuth connections.

CLI-only: adds zero surface to the model's tool schema. The Google connector
reuses the OAuth Desktop client from Google Cloud Console and the same
localhost:1 / manual-code flow as the ``google-workspace`` skill, extended to
capability-scoped Cloud APIs (BigQuery, Cloud Run, Logging, Storage, ...).
"""

from __future__ import annotations

import sys
from typing import Any

from agent.oauth_connections import PROVIDERS, ConnectionStore


def cmd_connect(args: Any) -> int:
    sub = getattr(args, "connect_command", None) or "list"
    provider = getattr(args, "provider", "") or "google"

    if sub == "list":
        for name, spec in PROVIDERS.items():
            store = ConnectionStore(name)
            st = store.status()
            mark = "✓" if st["authorized"] else "○"
            print(f"{mark} {name:<12} client={'yes' if st['client_configured'] else 'no':<4} "
                  f"authorized={'yes' if st['authorized'] else 'no'}")
            print(f"    capabilities: {', '.join(sorted(spec['capabilities']))}, all")
        return 0

    if provider not in PROVIDERS:
        print(f"Unknown provider: {provider}. Supported: {', '.join(PROVIDERS)}", file=sys.stderr)
        return 2

    store = ConnectionStore(provider)
    try:
        if sub == "setup":
            secret = getattr(args, "client_secret", "")
            if not secret:
                print(f"Create a Desktop OAuth client at {store.spec['console_url']}, "
                      "then run `alice connect setup <provider> --client-secret PATH`.")
                return 1
            info = store.configure_client_secret(secret)
            print(f"✓ Client configured for {provider} ({info['client_id']})")
            return 0

        if sub == "auth-url":
            result = store.authorization_url(getattr(args, "capabilities", None) or ["all"])
            print("Open this URL in your browser and authorize Alice:")
            print(result["auth_url"])
            print("After approval, paste the redirected URL or code into:")
            print(f"  alice connect exchange {provider} '<URL_OR_CODE>'")
            return 0

        if sub == "exchange":
            info = store.exchange_code(getattr(args, "code", ""))
            print(f"✓ Authorized {provider}: {len(info['scopes'])} scope(s)")
            return 0

        if sub == "status":
            info = store.status()
            print(f"Provider:  {info['provider']}")
            print(f"Client:    {'configured' if info['client_configured'] else 'missing'}")
            print(f"Authorized:{'yes' if info['authorized'] else 'no'}")
            print(f"Scopes:    {len(info['scopes'])}")
            if info["expired"]:
                print("Token:     expired (will refresh on use)")
            return 0

        if sub == "revoke":
            store.revoke()
            print(f"✓ Revoked local credentials for {provider}")
            return 0
    except Exception as exc:
        print(f"✗ {exc}", file=sys.stderr)
        return 1

    print(f"unknown connect subcommand: {sub}", file=sys.stderr)
    return 2
