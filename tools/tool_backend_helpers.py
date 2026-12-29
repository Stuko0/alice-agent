"""Shared helpers for tool backend selection."""

from __future__ import annotations

import os

from utils import is_truthy_value


_DEFAULT_BROWSER_PROVIDER = "local"


def managed_tool_gateway_enabled(*, force_fresh: bool = False) -> bool:
    """Return False — the managed tool gateway was retired with its provider.

    Kept as a stable helper so direct backends and their callers can gate
    managed-mode branches without special-casing the removed integration.
    """
    return False


def managed_tool_gateway_unavailable_message(
    capability: str = "the managed tool gateway",
    *,
    force_fresh: bool = False,
) -> str:
    """Return generic guidance for an unavailable managed tool gateway."""
    return (
        f"{capability} is unavailable. Configure a direct provider instead."
    )


def normalize_browser_cloud_provider(value: object | None) -> str:
    """Return a normalized browser provider key."""
    provider = str(value or _DEFAULT_BROWSER_PROVIDER).strip().lower()
    return provider or _DEFAULT_BROWSER_PROVIDER


def resolve_openai_audio_api_key() -> str:
    """Prefer the voice-tools key, but fall back to the normal OpenAI key."""
    return (
        os.getenv("VOICE_TOOLS_OPENAI_KEY", "")
        or os.getenv("OPENAI_API_KEY", "")
    ).strip()


def prefers_gateway(config_section: str) -> bool:
    """Return True when the user opted into the Tool Gateway for this tool.

    Reads ``<section>.use_gateway`` from config.yaml.  Never raises.
    """
    try:
        from alice_cli.config import load_config
        section = (load_config() or {}).get(config_section)
        if isinstance(section, dict):
            return is_truthy_value(section.get("use_gateway"), default=False)
    except Exception:
        pass
    return False


def fal_key_is_configured() -> bool:
    """Return True when FAL_KEY is set to a non-whitespace value.

    Consults both ``os.environ`` and ``~/.alice/.env`` (via
    ``alice_cli.config.get_env_value`` when available) so tool-side
    checks and CLI setup-time checks agree.  A whitespace-only value
    is treated as unset everywhere.
    """
    value = os.getenv("FAL_KEY")
    if value is None:
        # Fall back to the .env file for CLI paths that may run before
        # dotenv is loaded into os.environ.
        try:
            from alice_cli.config import get_env_value

            value = get_env_value("FAL_KEY")
        except Exception:
            value = None
    return bool(value and value.strip())
