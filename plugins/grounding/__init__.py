"""Grounding provider plugins for computer use.

A grounding provider turns a screenshot + natural-language target into pixel
coordinates.  This is the piece open CUA projects (OpenCUA, UI-TARS,
OmniParser) contribute; Alice keeps the turn loop and input backend generic.

Providers live in ``plugins/grounding/<name>/`` with an ``__init__.py`` that
defines a :class:`GroundingProvider` subclass named ``Provider``.  Selection
is via ``computer_use.grounding.provider`` in config.yaml (default:
``openai_compatible``).  Only one provider is active at a time.
"""

from __future__ import annotations

import importlib
import logging
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from abc import ABC, abstractmethod

logger = logging.getLogger(__name__)

_PLUGIN_DIR = Path(__file__).parent
_PROVIDER_CACHE: Dict[str, "GroundingProvider"] = {}


class GroundingProvider(ABC):
    """Turn a screenshot and a target description into pixel coordinates."""

    name: str = ""
    description: str = ""

    @abstractmethod
    def is_available(self) -> bool:
        """True when configuration/endpoint are complete."""

    @abstractmethod
    def ground(
        self, target: str, png_b64: str, *, width: int, height: int
    ) -> Optional[Dict[str, Any]]:
        """Return ``{"x", "y", "normalized", "label", "model"}`` or None."""


def _config() -> Dict[str, Any]:
    try:
        from alice_cli.config import load_config_readonly

        cu = (load_config_readonly() or {}).get("computer_use") or {}
        return cu.get("grounding") or {}
    except Exception:
        return {}


def discover_grounding_providers() -> List[Tuple[str, str, bool]]:
    """List available providers without instantiating them."""
    out: List[Tuple[str, str, bool]] = []
    if not _PLUGIN_DIR.is_dir():
        return out
    for child in sorted(_PLUGIN_DIR.iterdir()):
        if not child.is_dir() or child.name.startswith(("_", ".")):
            continue
        if not (child / "__init__.py").exists():
            continue
        desc = ""
        manifest = child / "plugin.yaml"
        if manifest.exists():
            try:
                import yaml

                meta = yaml.safe_load(manifest.read_text(encoding="utf-8-sig")) or {}
                desc = str(meta.get("description") or "")
            except Exception:
                pass
        out.append((child.name, desc, True))
    return out


def get_grounding_provider(name: Optional[str] = None) -> Optional[GroundingProvider]:
    """Load a provider by name, or the configured one (cached by name)."""
    if name is None:
        name = str(_config().get("provider") or "openai_compatible")
    if name in _PROVIDER_CACHE:
        return _PROVIDER_CACHE[name]
    module_path = _PLUGIN_DIR / name / "__init__.py"
    if not module_path.exists():
        logger.debug("No grounding provider plugin %r", name)
        return None
    try:
        module = importlib.import_module(f"plugins.grounding.{name}")
        provider = module.Provider()
        _PROVIDER_CACHE[name] = provider
        return provider
    except Exception as exc:
        logger.debug("Failed to load grounding provider %r: %s", name, exc)
        return None


def available() -> bool:
    provider = get_grounding_provider()
    return bool(provider and provider.is_available())


def ground(
    target: str, png_b64: str, *, width: int, height: int
) -> Optional[Dict[str, Any]]:
    """Convenience wrapper used by the computer_use tool."""
    provider = get_grounding_provider()
    if provider is None or not provider.is_available():
        return None
    return provider.ground(target, png_b64, width=width, height=height)
