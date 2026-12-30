"""Dashboard API routes: mcp (extracted from web_server.py with injected ctx)."""

from __future__ import annotations

from contextlib import asynccontextmanager, contextmanager
import asyncio
import base64
import binascii
from dataclasses import dataclass
from datetime import datetime, timezone
import hmac
import importlib.util
import json
import logging
import mimetypes
import os
import re
import uuid
import secrets
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import zipfile
from alice_cli._subprocess_compat import windows_detach_flags, windows_hide_flags
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
import yaml
from alice_cli import __version__, __release_date__
from alice_cli.config import (
    cfg_get,
    DEFAULT_CONFIG,
    OPTIONAL_ENV_VARS,
    clear_model_endpoint_credentials,
    get_config_path,
    get_env_path,
    get_alice_home,
    load_config,
    load_env,
    read_raw_config,
    save_config,
    save_env_value,
    remove_env_value,
    check_config_version,
    detect_install_method,
    format_docker_update_message,
    recommended_update_command_for_method,
    redact_key,
    write_platform_config_field,
    _deep_merge,
)
from alice_cli.memory_providers import (
    MemoryProvider,
    ProviderField,
    get_memory_provider,
)
from gateway.status import (
    derive_gateway_busy,
    derive_gateway_drainable,
    get_running_pid,
    get_runtime_status_running_pid,
    parse_active_agents,
    read_runtime_status,
)
from utils import env_var_enabled
from fastapi import (
        FastAPI, File, Form, HTTPException, Request, UploadFile,
        WebSocket, WebSocketDisconnect,
    )
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from tools.lazy_deps import ensure as _lazy_ensure
from fastapi import (
            FastAPI, File, Form, HTTPException, Request, UploadFile,
            WebSocket, WebSocketDisconnect,
        )
from alice_cli.memory_oauth import router as _memory_oauth_router
from alice_cli.dashboard_auth.public_paths import (
    PUBLIC_API_PATHS as _PUBLIC_API_PATHS,
)
from alice_cli import web_git as _web_git
import asyncio as _asyncio
from agent.anthropic_adapter import (
        _OAUTH_CLIENT_ID as _ANTHROPIC_OAUTH_CLIENT_ID,
        _OAUTH_TOKEN_URL as _ANTHROPIC_OAUTH_TOKEN_URL,
        _OAUTH_TOKEN_URLS as _ANTHROPIC_OAUTH_TOKEN_URLS,
        _OAUTH_REDIRECT_URI as _ANTHROPIC_OAUTH_REDIRECT_URI,
        _OAUTH_SCOPES as _ANTHROPIC_OAUTH_SCOPES,
        _generate_pkce as _generate_pkce_pair,
    )
from alice_cli.dashboard_auth.routes import router as _dashboard_auth_router
from alice_cli.web_routes import RouteDeps, register_ops_routes, safe_call

from alice_cli.web_routes import ServerContext
from alice_cli.web_routes.models import AudioTranscriptionRequest, AutomationBlueprintInstantiate, BackupRequest, BulkDeleteSessions, ConfigUpdate, CredentialPoolAdd, CronJobCreate, CronJobUpdate, EnvVarDelete, EnvVarReveal, EnvVarUpdate, FontSetBody, FsWriteText, GitBranchSwitchBody, GitCommitBody, GitFileBody, GitPathBody, GitWorktreeAddBody, GitWorktreeRemoveBody, HookCreate, HookDelete, ImportRequest, MCPCatalogInstall, MCPEnabledToggle, MCPServerCreate, ManagedDirectoryCreate, ManagedFileDelete, ManagedFileUpload, MemoryProviderConfigUpdate, MemoryProviderSelect, MemoryReset, MessagingPlatformUpdate, MoaConfigPayload, MoaModelSlot, MoaPresetPayload, ModelAddPayload, ModelAssignment, OAuthSubmitBody, PairingApprove, PairingRevoke, ProfileActiveUpdate, ProfileCreate, ProfileDescribeAuto, ProfileDescriptionUpdate, ProfileModelUpdate, ProfileRename, ProfileSoulUpdate, RawConfigUpdate, SessionPrune, SessionRename, SkillContentUpdate, SkillCreate, SkillInstallRequest, SkillToggle, SkillUninstallRequest, SkillsUpdateRequest, TTSSpeakRequest, TelegramOnboardingApply, TelegramOnboardingStart, ThemeSetBody, ToolsetEnvUpdate, ToolsetPostSetup, ToolsetProviderSelect, ToolsetToggle, WebhookCreate, WebhookEnabledToggle, _AgentPluginInstallBody, _PluginProvidersPutBody, _PluginVisibilityBody


def register(app: FastAPI, ctx: ServerContext) -> None:
    @app.get("/api/mcp/servers")
    async def list_mcp_servers(profile: Optional[str] = None):
        from alice_cli.mcp_config import _get_mcp_servers

        with ctx._profile_scope(profile):
            servers = _get_mcp_servers()
        return {
            "servers": [
                ctx._mcp_server_summary(name, cfg) for name, cfg in sorted(servers.items())
            ]
        }

    @app.post("/api/mcp/servers")
    async def add_mcp_server(body: MCPServerCreate, profile: Optional[str] = None):
        from alice_cli.mcp_config import _get_mcp_servers, _save_mcp_server

        name = (body.name or "").strip()
        if not name:
            raise ctx.HTTPException(status_code=400, detail="Server name is required")
        with ctx._profile_scope(body.profile or profile):
            existing = _get_mcp_servers()
        if name in existing:
            raise ctx.HTTPException(status_code=409, detail=f"Server '{name}' already exists")
        if not body.url and not body.command:
            raise ctx.HTTPException(
                status_code=400,
                detail="Provide either a URL (HTTP/SSE server) or a command (stdio server)",
            )

        server_config: Dict[str, Any] = {}
        if body.url:
            server_config["url"] = body.url.strip()
        if body.command:
            server_config["command"] = body.command.strip()
            if body.args:
                server_config["args"] = list(body.args)
        if body.env:
            server_config["env"] = dict(body.env)
        if body.auth:
            server_config["auth"] = body.auth

        try:
            with ctx._profile_scope(body.profile or profile):
                if not _save_mcp_server(name, server_config):
                    raise ctx.HTTPException(
                        status_code=400,
                        detail=f"Server '{name}' rejected: suspicious command/args configuration",
                    )
        except ctx.HTTPException:
            raise
        except Exception as exc:
            ctx._log.exception("POST /api/mcp/servers failed")
            raise ctx.HTTPException(status_code=400, detail=str(exc)) from exc

        return ctx._mcp_server_summary(name, server_config)

    @app.delete("/api/mcp/servers/{name}")
    async def remove_mcp_server(name: str, profile: Optional[str] = None):
        from alice_cli.mcp_config import _remove_mcp_server

        with ctx._profile_scope(profile):
            removed = _remove_mcp_server(name)
        if not removed:
            raise ctx.HTTPException(status_code=404, detail=f"Server '{name}' not found")
        return {"ok": True}

    @app.post("/api/mcp/servers/{name}/test")
    async def test_mcp_server(name: str, profile: Optional[str] = None):
        """Connect to the server, list its tools, disconnect.  Returns tool list."""
        from alice_cli.mcp_config import _get_mcp_servers, _probe_single_server

        with ctx._profile_scope(profile):
            servers = _get_mcp_servers()
        if name not in servers:
            raise ctx.HTTPException(status_code=404, detail=f"Server '{name}' not found")

        def _probe_scoped():
            # Re-enter the scope INSIDE the worker thread so call-time
            # resolution during the probe — env-placeholder expansion in
            # _resolve_mcp_server_config reading the profile's .env — sees the
            # selected profile, matching the config the server was saved into.
            # (asyncio.to_thread copies contextvars, but entering explicitly
            # keeps the lock-protected SKILLS_DIR swap balanced per-thread.)
            # The probe's dedicated MCP event-loop thread is covered too:
            # _run_on_mcp_loop wraps scheduled coroutines with the caller's
            # ALICE_HOME override (see mcp_tool._wrap_with_home_override), so
            # OAuth token stores resolve against the selected profile as well.
            with ctx._profile_scope(profile):
                return _probe_single_server(name, servers[name])

        try:
            # Probe blocks on a dedicated MCP event loop — run in a thread so the
            # FastAPI event loop is never blocked.
            tools = await ctx.asyncio.to_thread(_probe_scoped)
        except Exception as exc:
            return {
                "ok": False,
                "error": str(exc),
                "tools": [],
            }
        return {
            "ok": True,
            "tools": [{"name": t, "description": d} for t, d in tools],
        }

    @app.put("/api/mcp/servers/{name}/enabled")
    async def set_mcp_server_enabled(
        name: str, body: MCPEnabledToggle, profile: Optional[str] = None
    ):
        """Enable or disable an MCP server (takes effect on next session/gateway).

        Toggles the ``enabled`` key on the server's config.yaml entry — the same
        flag the agent reads at startup.  Disabled servers stay in config so they
        can be re-enabled without re-entering their settings.
        """
        with ctx._profile_scope(body.profile or profile):
            cfg = ctx.load_config()
            servers = cfg.get("mcp_servers")
            if not isinstance(servers, dict) or name not in servers:
                raise ctx.HTTPException(status_code=404, detail=f"Server '{name}' not found")
            if not isinstance(servers[name], dict):
                raise ctx.HTTPException(status_code=400, detail="Malformed server config")
            servers[name]["enabled"] = bool(body.enabled)
            ctx.save_config(cfg)
        return {"ok": True, "name": name, "enabled": bool(body.enabled)}

    @app.get("/api/mcp/catalog")
    async def list_mcp_catalog(profile: Optional[str] = None):
        """Browse the Alice MCP catalog (the optional-mcps/ manifests).

        Each entry reports whether it's already installed and enabled so the UI
        can show install / enabled state inline.  This is the same catalog
        `alice mcp catalog` / `alice mcp install` read.  ``profile`` scopes
        the installed/enabled annotations (the catalog itself is repo-shipped
        and identical for every profile).
        """
        try:
            from alice_cli import mcp_catalog
        except Exception as exc:
            ctx._log.exception("mcp_catalog import failed")
            raise ctx.HTTPException(status_code=500, detail=f"Catalog unavailable: {exc}")

        entries = []
        try:
            with ctx._profile_scope(profile):
                catalog_entries = list(mcp_catalog.list_catalog())
                installed_state = {
                    e.name: (mcp_catalog.is_installed(e.name), mcp_catalog.is_enabled(e.name))
                    for e in catalog_entries
                }
            for entry in catalog_entries:
                auth = entry.auth
                transport = entry.transport
                install = entry.install
                entries.append({
                    "name": entry.name,
                    "description": entry.description,
                    "source": entry.source,
                    "transport": transport.type,
                    "auth_type": getattr(auth, "type", "none"),
                    # Env vars the user must supply (names + prompts only, never values).
                    "required_env": [
                        {"name": e.name, "prompt": e.prompt, "required": e.required}
                        for e in getattr(auth, "env", []) or []
                    ],
                    # Transport details so the UI can show exactly what connects/runs.
                    # The trust model (docs: user-guide/features/mcp) tells users to
                    # inspect command/args/url and the install bootstrap before
                    # installing — surface them rather than hiding them in the repo.
                    "command": transport.command,
                    "args": list(transport.args or []),
                    "url": transport.url,
                    # Git bootstrap (present only for entries that clone + build).
                    "install_url": install.url if install else None,
                    "install_ref": install.ref if install else None,
                    "bootstrap": list(install.bootstrap) if install else [],
                    # Default tool pre-selection hint and post-install guidance.
                    "default_enabled": list(entry.tools.default_enabled)
                    if entry.tools.default_enabled is not None
                    else None,
                    "post_install": entry.post_install or "",
                    "needs_install": entry.install is not None,
                    "installed": installed_state.get(entry.name, (False, False))[0],
                    "enabled": installed_state.get(entry.name, (False, False))[1],
                })
        except ctx.HTTPException:
            # Unknown/invalid profile → 404, not a silently-empty catalog.
            raise
        except Exception:
            ctx._log.exception("list_mcp_catalog failed")

        diagnostics = []
        try:
            diagnostics = [
                {"name": n, "kind": k, "message": m}
                for (n, k, m) in mcp_catalog.catalog_diagnostics()
            ]
        except Exception:
            pass

        return {"entries": entries, "diagnostics": diagnostics}

    @app.post("/api/mcp/catalog/install")
    async def install_mcp_catalog_entry(body: MCPCatalogInstall, profile: Optional[str] = None):
        """Install a catalog MCP into config.yaml.

        For HTTP/stdio entries with required env vars, those are written to .env
        via the standard env path so the agent can read them at session start.
        Entries that need a git bootstrap (``needs_install``) are installed via
        the CLI action path because the clone can take time.
        """
        from alice_cli import mcp_catalog

        name = (body.name or "").strip()
        entry = mcp_catalog.get_entry(name)
        if entry is None:
            raise ctx.HTTPException(status_code=404, detail=f"No catalog entry '{name}'")

        # Persist any supplied env vars first (catalog entries declare which names
        # they need; we only write the ones the user provided).
        effective_profile = body.profile or profile
        if body.env:
            with ctx._profile_scope(effective_profile):
                for k, v in body.env.items():
                    if v:
                        ctx.save_env_value(k, v)

        # Git-bootstrap entries can take a while to clone — run via the background
        # action path so the request returns immediately and the UI can tail logs.
        # The -p subprocess rebinds ALICE_HOME-derived paths in the child.
        if entry.install is not None:
            try:
                proc = ctx._spawn_alice_action(
                    ctx._profile_cli_args(effective_profile) + ["mcp", "install", name],
                    "mcp-install",
                )
            except ctx.HTTPException:
                raise
            except Exception as exc:
                raise ctx.HTTPException(status_code=500, detail=f"Install failed: {exc}")
            return {"ok": True, "name": name, "background": True, "action": "mcp-install"}

        # No git step — install synchronously via the catalog API. install_entry
        # routes through load_config/save_config + save_env_value, all call-time
        # resolvers, so the context override scopes it. Wrap the to_thread body
        # in the scope INSIDE the thread (contextvars don't propagate into
        # to_thread the other way around — asyncio.to_thread copies context, so
        # setting it here works; keep it explicit for clarity).
        def _install_scoped():
            with ctx._profile_scope(effective_profile):
                mcp_catalog.install_entry(entry, enable=body.enable)

        try:
            await ctx.asyncio.to_thread(_install_scoped)
        except ctx.HTTPException:
            raise
        except Exception as exc:
            ctx._log.exception("install_mcp_catalog_entry failed")
            raise ctx.HTTPException(status_code=400, detail=str(exc))
        return {"ok": True, "name": name, "background": False}

    @app.get("/api/tools/toolsets")
    async def get_toolsets(profile: Optional[str] = None):
        from alice_cli.tools_config import (
            _get_effective_configurable_toolsets,
            _get_platform_tools,
            _toolset_has_keys,
            gui_toolset_label,
        )
        from toolsets import resolve_toolset

        with ctx._profile_scope(profile):
            config = ctx.load_config()
            enabled_toolsets = _get_platform_tools(
                config,
                "cli",
                include_default_mcp_servers=False,
            )
        result = []
        for name, label, desc in _get_effective_configurable_toolsets():
            try:
                tools = sorted(set(resolve_toolset(name)))
            except Exception:
                tools = []
            is_enabled = name in enabled_toolsets
            result.append({
                "name": name,
                "label": gui_toolset_label(label),
                "description": desc,
                "enabled": is_enabled,
                "available": is_enabled,
                "configured": _toolset_has_keys(name, config),
                "tools": tools,
            })
        return result

    @app.put("/api/tools/toolsets/{name}")
    async def toggle_toolset(name: str, body: ToolsetToggle, profile: Optional[str] = None):
        """Enable/disable a configurable toolset for the desktop (cli) platform.

        Persists to ``platform_toolsets.cli`` via the same ``_save_platform_tools``
        helper the CLI ``alice tools`` picker uses, so the GUI and CLI stay in
        lockstep. Scoped to ``body.profile`` when provided. Returns 400 for
        unknown toolset keys.
        """
        from alice_cli.tools_config import (
            _get_effective_configurable_toolsets,
            _get_platform_tools,
            _save_platform_tools,
        )

        valid = {ts_key for ts_key, _, _ in _get_effective_configurable_toolsets()}
        if name not in valid:
            raise ctx.HTTPException(status_code=400, detail=f"Unknown toolset: {name}")

        with ctx._profile_scope(body.profile or profile):
            config = ctx.load_config()
            enabled = set(
                _get_platform_tools(config, "cli", include_default_mcp_servers=False)
            )
            if body.enabled:
                enabled.add(name)
            else:
                enabled.discard(name)
            _save_platform_tools(config, "cli", enabled)
        return {"ok": True, "name": name, "enabled": body.enabled}

    @app.get("/api/tools/toolsets/{name}/config")
    async def get_toolset_config(name: str, profile: Optional[str] = None):
        """Return the provider matrix + key status for a toolset's config panel.

        Surfaces the same provider rows the CLI ``alice tools`` picker shows
        (via ``_visible_providers``), each with its ``env_vars`` annotated with
        current ``is_set`` state so the GUI can render provider selection + key
        entry. Toolsets without a ``TOOL_CATEGORIES`` entry return an empty
        provider list and ``has_category: false``. Returns 400 for unknown keys.
        """
        from alice_cli.tools_config import (
            TOOL_CATEGORIES,
            _get_effective_configurable_toolsets,
            _is_provider_active,
            _visible_providers,
        )
        from alice_cli.config import get_env_value

        valid = {ts_key for ts_key, _, _ in _get_effective_configurable_toolsets()}
        if name not in valid:
            raise ctx.HTTPException(status_code=400, detail=f"Unknown toolset: {name}")

        with ctx._profile_scope(profile):
            config = ctx.load_config()
            cat = TOOL_CATEGORIES.get(name)
            providers = []
            active_provider = None
            if cat:
                for prov in _visible_providers(cat, config, force_fresh=True):
                    env_vars = [
                        {
                            "key": e["key"],
                            "prompt": e.get("prompt", e["key"]),
                            "url": e.get("url"),
                            "default": e.get("default"),
                            "is_set": bool(get_env_value(e["key"])),
                        }
                        for e in prov.get("env_vars", [])
                    ]
                    # Surface the same active-provider determination the CLI picker
                    # uses (``_is_provider_active``) so the GUI highlights the provider
                    # actually written to config (e.g. web.backend), not just the first
                    # keyless one in the list.
                    is_active = _is_provider_active(prov, config, force_fresh=True)
                    if is_active and active_provider is None:
                        active_provider = prov["name"]
                    providers.append({
                        "name": prov["name"],
                        "badge": prov.get("badge", ""),
                        "tag": prov.get("tag", ""),
                        "env_vars": env_vars,
                        "post_setup": prov.get("post_setup"),
                        "is_active": is_active,
                    })
        return {
            "name": name,
            "has_category": cat is not None,
            "providers": providers,
            "active_provider": active_provider,
        }

    @app.put("/api/tools/toolsets/{name}/provider")
    async def select_toolset_provider(
        name: str, body: ToolsetProviderSelect, profile: Optional[str] = None
    ):
        """Persist a provider selection for a toolset (no key prompting).

        Delegates to ``apply_provider_selection`` — the shared, non-interactive
        core extracted from the CLI configurator — so the GUI and ``alice tools``
        write identical config keys (``web.backend``, ``tts.provider``, etc.).
        API keys and post-setup flows are handled by separate endpoints. Returns
        400 for unknown toolset or provider names.
        """
        from alice_cli.tools_config import (
            apply_provider_selection,
            _get_effective_configurable_toolsets,
        )

        valid = {ts_key for ts_key, _, _ in _get_effective_configurable_toolsets()}
        if name not in valid:
            raise ctx.HTTPException(status_code=400, detail=f"Unknown toolset: {name}")

        with ctx._profile_scope(body.profile or profile):
            config = ctx.load_config()
            try:
                apply_provider_selection(name, body.provider, config)
            except KeyError as exc:
                raise ctx.HTTPException(status_code=400, detail=str(exc).strip('"'))
            ctx.save_config(config)
        return {"ok": True, "name": name, "provider": body.provider}

    @app.put("/api/tools/toolsets/{name}/env")
    async def save_toolset_env(name: str, body: ToolsetEnvUpdate, profile: Optional[str] = None):
        """Persist API keys for a toolset's provider env vars.

        Writes each ``key: value`` to ``~/.alice/.env`` via ``save_env_value`` —
        the same store ``alice tools`` writes when it prompts for keys. Keys are
        validated against the env-var allowlist for the toolset's category (the
        union of every visible provider's ``env_vars``), so the GUI can't write an
        arbitrary env var through this endpoint. A blank value is treated as
        "leave unchanged" and skipped. Returns the saved/skipped key lists and the
        refreshed ``is_set`` status. Returns 400 for unknown toolset or env keys.
        """
        from alice_cli.tools_config import (
            TOOL_CATEGORIES,
            _get_effective_configurable_toolsets,
            _visible_providers,
        )
        from alice_cli.config import get_env_value, save_env_value

        valid_ts = {ts_key for ts_key, _, _ in _get_effective_configurable_toolsets()}
        if name not in valid_ts:
            raise ctx.HTTPException(status_code=400, detail=f"Unknown toolset: {name}")

        with ctx._profile_scope(body.profile or profile):
            config = ctx.load_config()
            cat = TOOL_CATEGORIES.get(name)
            allowed: set[str] = set()
            if cat:
                for prov in _visible_providers(cat, config, force_fresh=True):
                    for e in prov.get("env_vars", []):
                        allowed.add(e["key"])

            unknown = [k for k in body.env if k not in allowed]
            if unknown:
                raise ctx.HTTPException(
                    status_code=400,
                    detail=f"Unknown env var(s) for toolset {name}: {', '.join(sorted(unknown))}",
                )

            saved: List[str] = []
            skipped: List[str] = []
            for key, value in body.env.items():
                if value and value.strip():
                    try:
                        save_env_value(key, value.strip())
                    except ValueError as exc:
                        raise ctx.HTTPException(status_code=400, detail=str(exc))
                    saved.append(key)
                else:
                    skipped.append(key)

            status = {k: bool(get_env_value(k)) for k in allowed}
        return {"ok": True, "name": name, "saved": saved, "skipped": skipped, "is_set": status}

    @app.post("/api/tools/toolsets/{name}/post-setup")
    async def run_toolset_post_setup(
        name: str, body: ToolsetPostSetup, profile: Optional[str] = None
    ):
        """Spawn a provider's post-setup install hook as a background action.

        Post-setup hooks (npm install for browser/Camofox, pip install for
        KittenTTS/Piper/ddgs, cua-driver fetch, etc.) are long-running and
        text-output, so this follows the spawn-action pattern: it launches
        ``alice tools post-setup <key>`` and the frontend tails the log via
        ``GET /api/actions/tools-post-setup/status``. The ``key`` is validated
        against the declared post-setup allowlist before spawning. Returns 400
        for unknown toolset or post-setup key.

        ``profile`` spawns the hook as ``alice -p <profile> tools post-setup``.
        Most hooks install machine-level artifacts (repo node_modules, shared
        pip packages) where the scope is inert, but hooks that read config or
        write per-profile state must see the same ALICE_HOME the rest of the
        drawer's writes targeted — so the scope is threaded for consistency.
        """
        from alice_cli.tools_config import (
            _get_effective_configurable_toolsets,
            valid_post_setup_keys,
        )

        valid_ts = {ts_key for ts_key, _, _ in _get_effective_configurable_toolsets()}
        if name not in valid_ts:
            raise ctx.HTTPException(status_code=400, detail=f"Unknown toolset: {name}")

        if body.key not in valid_post_setup_keys():
            raise ctx.HTTPException(
                status_code=400, detail=f"Unknown post-setup key: {body.key}"
            )

        try:
            proc = ctx._spawn_alice_action(
                ctx._profile_cli_args(body.profile or profile)
                + ["tools", "post-setup", body.key],
                "tools-post-setup",
            )
        except ctx.HTTPException:
            raise
        except Exception as exc:
            ctx._log.exception("Failed to spawn tools post-setup")
            raise ctx.HTTPException(
                status_code=500, detail=f"Failed to run post-setup: {exc}"
            )
        return {"ok": True, "pid": proc.pid, "name": "tools-post-setup", "key": body.key}

    @app.get("/api/tools/computer-use/status")
    async def get_computer_use_status(profile: Optional[str] = None):
        """Cross-platform Computer Use readiness for the desktop card.

        See ``tools.computer_use.permissions.computer_use_status`` for the payload
        shape. Read-only and fast (shells ``cua-driver doctor`` + macOS
        ``permissions status``).
        """
        from tools.computer_use.permissions import computer_use_status

        with ctx._profile_scope(profile):
            return computer_use_status()

    @app.post("/api/tools/computer-use/permissions/grant")
    async def grant_computer_use_permissions(profile: Optional[str] = None):
        """Spawn ``alice computer-use permissions grant`` as a background action.

        macOS-only: ``cua-driver permissions grant`` launches CuaDriver via
        LaunchServices so the TCC dialog is attributed to com.trycua.driver, then
        waits for approval. The frontend polls ``GET /api/actions/computer-use-
        grant/status`` and re-reads ``/status`` once it exits. Windows/Linux have
        no TCC toggles to grant, so this returns 400 there.
        """
        if ctx.sys.platform != "darwin":
            raise ctx.HTTPException(
                status_code=400,
                detail="Computer Use permission grants are a macOS concept.",
            )
        try:
            proc = ctx._spawn_alice_action(
                ctx._profile_cli_args(profile)
                + ["computer-use", "permissions", "grant"],
                "computer-use-grant",
            )
        except ctx.HTTPException:
            raise
        except Exception as exc:
            ctx._log.exception("Failed to spawn computer-use permissions grant")
            raise ctx.HTTPException(
                status_code=500, detail=f"Failed to request permissions: {exc}"
            )
        return {"ok": True, "pid": proc.pid, "name": "computer-use-grant"}
    _handlers = locals()
    globals().update({name: _handlers[name] for name in ('list_mcp_servers', 'add_mcp_server', 'remove_mcp_server', 'test_mcp_server', 'set_mcp_server_enabled', 'list_mcp_catalog', 'install_mcp_catalog_entry', 'get_toolsets', 'toggle_toolset', 'get_toolset_config', 'select_toolset_provider', 'save_toolset_env', 'run_toolset_post_setup', 'get_computer_use_status', 'grant_computer_use_permissions')})
