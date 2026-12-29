"""Template: env-only secret resolution (stdlib only, never logs values)."""

from __future__ import annotations

import os
from pathlib import Path


class MissingSecret(RuntimeError):
    """Raised when a required secret is absent."""


def load_dotenv(path: str | Path | None = None) -> None:
    """Populate os.environ from a local .env without overriding existing keys."""
    env_path = Path(path) if path else Path.cwd() / ".env"
    if not env_path.is_file():
        return
    for line in env_path.read_text(encoding="utf-8", errors="replace").splitlines():
        raw = line.strip()
        if not raw or raw.startswith("#") or "=" not in raw:
            continue
        key, value = raw.split("=", 1)
        key = key.strip()
        if key and key not in os.environ:
            os.environ[key] = value.strip().strip('"').strip("'")


def require_secret(name: str) -> str:
    if not name.isidentifier():
        raise ValueError("Invalid secret name")
    value = os.getenv(name, "").strip()
    if not value:
        raise MissingSecret(f"Secret {name} is not configured")
    return value
