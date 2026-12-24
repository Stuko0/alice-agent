"""Compatibility shim for the grounding plugin.

The implementation lives in ``plugins/grounding/<name>/`` so alternative
providers (OpenCUA, UI-TARS, OmniParser-based) can be added without touching
the core tool.  Core code calls these three functions; they delegate to the
configured plugin.
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from plugins.grounding import available, discover_grounding_providers, ground  # noqa: F401


def grounding_config() -> Dict[str, str]:
    """Return the legacy flat config view for callers that inspect it."""
    from alice_cli.config import load_config_readonly

    cfg = (load_config_readonly() or {}).get("computer_use", {}).get("grounding") or {}
    return {
        "model": str(cfg.get("model") or ""),
        "base_url": str(cfg.get("base_url") or ""),
        "api_key_env": str(cfg.get("api_key_env") or ""),
        "provider": str(cfg.get("provider") or "openai_compatible"),
    }
