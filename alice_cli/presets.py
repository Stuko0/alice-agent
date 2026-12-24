"""Purpose presets — declarative bundles of skills, toolsets, plugins and MCPs.

A preset answers "what will you use Alice for?" during first-run setup
(`alice setup purpose`, or the purpose step in the desktop onboarding) and
applies an *additive*, *reversible* bundle of capabilities. It never removes
anything the user already configured.

Preset data lives next to this module in ``presets_data/*.yaml`` so it can be
edited, reviewed and extended without touching code. Every field is optional:

    id: personal
    label: Personal assistant
    description: ...
    skills: [...]      # bundled skill names to enable (removed from skills.disabled)
    toolsets: [...]    # CONFIGURABLE_TOOLSETS keys added to platform_toolsets
    plugins: [...]     # plugin registry keys added to plugins.enabled
    mcps: [...]        # optional-mcps catalog names (HTTP manifests only)

Applied bundles are recorded under ``onboarding.applied_presets`` so they can
be inspected and reverted with :func:`revert_preset`.
"""

from __future__ import annotations

import logging
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

logger = logging.getLogger(__name__)

_PRESETS_DIR = Path(__file__).resolve().parent / "presets_data"

_VALID_TOOLSETS_CACHE: Optional[set] = None


@dataclass(frozen=True)
class PurposePreset:
    id: str
    label: str
    description: str = ""
    skills: tuple[str, ...] = ()
    toolsets: tuple[str, ...] = ()
    plugins: tuple[str, ...] = ()
    mcps: tuple[str, ...] = ()

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "label": self.label,
            "description": self.description,
            "skills": list(self.skills),
            "toolsets": list(self.toolsets),
            "plugins": list(self.plugins),
            "mcps": list(self.mcps),
        }


def _as_tuple(value: Any) -> tuple:
    if isinstance(value, (list, tuple)):
        return tuple(str(v) for v in value if v)
    return ()


def _parse_preset(raw: Dict[str, Any]) -> Optional[PurposePreset]:
    if not isinstance(raw, dict):
        return None
    pid = str(raw.get("id") or "").strip()
    if not pid:
        return None
    return PurposePreset(
        id=pid,
        label=str(raw.get("label") or pid),
        description=str(raw.get("description") or ""),
        skills=_as_tuple(raw.get("skills")),
        toolsets=_as_tuple(raw.get("toolsets")),
        plugins=_as_tuple(raw.get("plugins")),
        mcps=_as_tuple(raw.get("mcps")),
    )


def load_presets() -> Dict[str, PurposePreset]:
    """Load and cache presets from ``presets_data/*.yaml``."""
    result: Dict[str, PurposePreset] = {}
    if not _PRESETS_DIR.is_dir():
        return result
    try:
        import yaml
    except Exception:  # pragma: no cover - PyYAML is a core dependency
        return result
    for path in sorted(_PRESETS_DIR.glob("*.yaml")):
        try:
            raw = yaml.safe_load(path.read_text(encoding="utf-8"))
            preset = _parse_preset(raw)
        except Exception as exc:
            logger.warning("Skipping unreadable preset %s: %s", path, exc)
            continue
        if preset is not None:
            result[preset.id] = preset
    return result


def list_presets() -> List[PurposePreset]:
    return list(load_presets().values())


def get_preset(preset_id: str) -> Optional[PurposePreset]:
    return load_presets().get(str(preset_id).strip().lower())


# ---------------------------------------------------------------------------
# Free-text intent -> preset suggestion (confirmation is always explicit)
# ---------------------------------------------------------------------------

_KEYWORDS: Dict[str, tuple] = {
    "developer": (
        "dev", "code", "program", "python", "javascript", "typescript", "git",
        "github", "gitlab", "bug", "debug", "test", "api", "software", "repo",
        "desarroll", "programar", "codigo", "código", "repositorio",
    ),
    "researcher": (
        "research", "paper", "study", "academic", "science", "literature",
        "investig", "paper", "articulo", "artículo", "academico", "académico",
    ),
    "creative": (
        "art", "design", "music", "video", "image", "draw", "creative",
        "story", "writing", "diseño", "musica", "música", "imagen", "creativ",
    ),
    "office": (
        "work", "office", "meeting", "email", "business", "finance", "report",
        "spreadsheet", "oficina", "trabajo", "reunion", "reunión", "empresa",
        "correo", "finanz",
    ),
    "home": (
        "home", "house", "smart home", "lights", "automation", "routine",
        "hogar", "casa", "luces", "rutina", "domotica", "domótica",
    ),
    "learning": (
        "learn", "study", "teacher", "student", "explain", "school", "course",
        "estudiar", "aprender", "profesor", "clase", "curso", "enseñar",
    ),
    "personal": (
        "personal", "everyday", "reminder", "notes", "assistant", "life",
        "diario", "asistente", "recordatorio", "notas", "vida", "cotidiano",
    ),
}


def suggest_presets(text: str) -> List[PurposePreset]:
    """Return presets matching free-text intent, best match first.

    Deterministic keyword scoring — never lets an LLM write config. The UI
    always shows the suggestions for explicit confirmation.
    """
    if not text:
        return []
    lowered = str(text).lower()
    scores: Dict[str, int] = {}
    for pid, words in _KEYWORDS.items():
        score = 0
        for word in words:
            if re.search(r"(?<!\w)" + re.escape(word), lowered):
                score += 1
        if score:
            scores[pid] = score
    presets = load_presets()
    ranked = sorted(scores.items(), key=lambda kv: (-kv[1], kv[0]))
    return [presets[pid] for pid, _ in ranked if pid in presets]


# ---------------------------------------------------------------------------
# Apply / revert
# ---------------------------------------------------------------------------

def _valid_toolsets() -> set:
    global _VALID_TOOLSETS_CACHE
    if _VALID_TOOLSETS_CACHE is None:
        try:
            from alice_cli.tools_config import CONFIGURABLE_TOOLSETS
            _VALID_TOOLSETS_CACHE = {key for key, _, _ in CONFIGURABLE_TOOLSETS}
        except Exception:
            _VALID_TOOLSETS_CACHE = set()
    return _VALID_TOOLSETS_CACHE


def _mcp_server_config(name: str) -> Optional[dict]:
    """Build an ``mcp_servers`` entry for an HTTP catalog manifest.

    Stdio manifests need a git install/bootstrap step and are intentionally
    skipped here; the CLI can still tell the user to run ``alice mcp install``.
    """
    try:
        from alice_cli import mcp_catalog
        entry = mcp_catalog.get_entry(name)
        if entry is None:
            return None
        if getattr(entry.transport, "type", "") != "http":
            return None
        return mcp_catalog._build_server_config(entry, None)
    except Exception as exc:
        logger.debug("Preset MCP %s unavailable: %s", name, exc)
        return None


def _record(config: dict) -> dict:
    onboarding = config.setdefault("onboarding", {})
    if not isinstance(onboarding.get("applied_presets"), dict):
        onboarding["applied_presets"] = {}
    return onboarding["applied_presets"]


def apply_presets(
    config: dict,
    preset_ids: Iterable[str],
    *,
    platform: str = "cli",
    skills_disabled: bool = True,
) -> Dict[str, Any]:
    """Apply presets to *config* in place (additive only).

    Returns a summary ``{"applied": {id: {...changes...}}, "unknown": [...]}``.
    """
    applied: Dict[str, Any] = {}
    unknown: List[str] = []
    valid_toolsets = _valid_toolsets()
    records = _record(config)

    for pid in preset_ids:
        preset = get_preset(pid)
        if preset is None:
            unknown.append(str(pid))
            continue

        changes: Dict[str, List[str]] = {
            "toolsets": [],
            "skills": [],
            "plugins": [],
            "mcps": [],
        }

        # Toolsets — union into the platform's list. Seed with the platform's
        # default composite toolset when unset so the preset stays additive
        # (an explicit list is authoritative in tools_config).
        if preset.toolsets:
            platform_toolsets = config.setdefault("platform_toolsets", {})
            current = platform_toolsets.get(platform)
            if not isinstance(current, list):
                default_ts = f"alice-{platform}"
                try:
                    from alice_cli.tools_config import PLATFORMS
                    default_ts = (PLATFORMS.get(platform) or {}).get("default_toolset") or default_ts
                except Exception:
                    pass
                current = [default_ts]
            for ts in preset.toolsets:
                if ts in valid_toolsets and ts not in current:
                    current.append(ts)
                    changes["toolsets"].append(ts)
            platform_toolsets[platform] = current

        # Skills — remove from disabled lists so they become visible.
        if preset.skills and skills_disabled:
            skills_cfg = config.setdefault("skills", {})
            disabled = set(skills_cfg.get("disabled") or [])
            platform_disabled = skills_cfg.setdefault("platform_disabled", {})
            plat_disabled = set(platform_disabled.get(platform) or [])
            for skill in preset.skills:
                removed = False
                if skill in disabled:
                    disabled.discard(skill)
                    removed = True
                if skill in plat_disabled:
                    plat_disabled.discard(skill)
                    removed = True
                if removed:
                    changes["skills"].append(skill)
            skills_cfg["disabled"] = sorted(disabled)
            if plat_disabled:
                platform_disabled[platform] = sorted(plat_disabled)
            else:
                platform_disabled.pop(platform, None)
            if not platform_disabled:
                skills_cfg.pop("platform_disabled", None)

        # Plugins — union into plugins.enabled.
        if preset.plugins:
            plugins_cfg = config.setdefault("plugins", {})
            enabled = plugins_cfg.get("enabled")
            if not isinstance(enabled, list):
                enabled = []
            for plugin_key in preset.plugins:
                if plugin_key not in enabled:
                    enabled.append(plugin_key)
                    changes["plugins"].append(plugin_key)
            plugins_cfg["enabled"] = enabled

        # MCPs — add HTTP manifests not already configured.
        if preset.mcps:
            servers = config.setdefault("mcp_servers", {})
            for name in preset.mcps:
                if name in servers:
                    continue
                server_cfg = _mcp_server_config(name)
                if server_cfg is not None:
                    servers[name] = server_cfg
                    changes["mcps"].append(name)
            if not servers:
                config.pop("mcp_servers", None)

        records[preset.id] = {
            "applied_at": int(time.time()),
            "platform": platform,
            "added_toolsets": changes["toolsets"],
            "enabled_skills": changes["skills"],
            "added_plugins": changes["plugins"],
            "added_mcps": changes["mcps"],
        }
        applied[preset.id] = changes

    return {"applied": applied, "unknown": unknown}


def revert_preset(config: dict, preset_id: str, *, platform: Optional[str] = None) -> bool:
    """Undo a previously applied preset. Returns True when something changed."""
    records = _record(config)
    record = records.pop(str(preset_id), None)
    if not record:
        return False
    plat = platform or record.get("platform") or "cli"

    platform_toolsets = config.get("platform_toolsets") or {}
    current = platform_toolsets.get(plat)
    if isinstance(current, list):
        removed = set(record.get("added_toolsets") or [])
        platform_toolsets[plat] = [ts for ts in current if ts not in removed]

    skills_cfg = config.setdefault("skills", {})
    disabled = set(skills_cfg.get("disabled") or [])
    for skill in record.get("enabled_skills") or []:
        disabled.add(skill)
    skills_cfg["disabled"] = sorted(disabled)

    plugins_cfg = config.setdefault("plugins", {})
    enabled = plugins_cfg.get("enabled")
    if isinstance(enabled, list):
        removed_plugins = set(record.get("added_plugins") or [])
        plugins_cfg["enabled"] = [p for p in enabled if p not in removed_plugins]

    servers = config.get("mcp_servers")
    if isinstance(servers, dict):
        for name in record.get("added_mcps") or []:
            servers.pop(name, None)
        if not servers:
            config.pop("mcp_servers", None)

    return True


def applied_presets(config: dict) -> Dict[str, Any]:
    onboarding = config.get("onboarding") or {}
    records = onboarding.get("applied_presets")
    return records if isinstance(records, dict) else {}
