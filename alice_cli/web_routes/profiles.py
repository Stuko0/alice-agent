"""Dashboard API routes: profiles (extracted from web_server.py with injected ctx)."""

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
    @app.get("/api/profiles/sessions")
    def get_profiles_sessions(
        limit: int = 20,
        offset: int = 0,
        min_messages: int = 0,
        archived: str = "exclude",
        order: str = "recent",
        profile: str = "all",
        source: str = None,
        exclude_sources: str = None,
    ):
        """Unified, read-only session list aggregated across ALL profiles.

        Intentionally process-light: this opens each profile's ``state.db`` directly
        from disk — it does NOT spawn a dashboard backend per profile. Each returned
        session is tagged with its owning ``profile`` so the desktop renders one
        browsable list and only spins up a profile's backend when the user actually
        interacts (sends a message). A user with a single (default) profile gets the
        same rows as ``/api/sessions``, just tagged ``profile="default"``.
        """
        if archived not in ("exclude", "only", "include"):
            raise ctx.HTTPException(status_code=400, detail="archived must be one of: exclude, only, include")
        if order not in ("created", "recent"):
            raise ctx.HTTPException(status_code=400, detail="order must be one of: created, recent")

        from alice_state import SessionDB
        from alice_cli import profiles as profiles_mod

        targets: List[Tuple[str, Path]] = []
        if profile and profile != "all":
            name, home = ctx._cron_profile_home(profile)
            targets.append((name, home))
        else:
            try:
                infos = profiles_mod.list_profiles()
                targets = [(info.name, info.path) for info in infos]
            except Exception:
                ctx._log.exception("GET /api/profiles/sessions: list_profiles failed")
                targets = []
            if not targets:
                targets.append(("default", profiles_mod.get_profile_dir("default")))

        min_message_count = max(0, min_messages)
        archived_only = archived == "only"
        include_archived = archived == "include"
        # Source scoping (see /api/sessions): recents pass exclude_sources=cron,
        # the cron-jobs section passes source=cron — two independent lists so
        # newest cron sessions can't starve the recents page.
        source_filter = source or None
        exclude_list = [s for s in (exclude_sources or "").split(",") if s.strip()]
        # Over-fetch per profile so the merged+sorted window is correct for the
        # requested page. Capped so a huge profile can't blow up the response.
        per_profile = min(max(limit + offset, limit), 500)

        merged: List[Dict[str, Any]] = []
        total = 0
        profile_totals: Dict[str, int] = {}
        errors: List[Dict[str, str]] = []
        now = ctx.time.time()
        for name, home in targets:
            db_path = Path(home) / "state.db"
            if not db_path.exists():
                continue
            try:
                # Read-only: this loop runs on every sidebar refresh, so it must
                # never DDL/write-lock another profile's live DB (see SessionDB
                # read_only docstring).
                db = SessionDB(db_path=db_path, read_only=True)
            except Exception as exc:
                errors.append({"profile": name, "error": str(exc)})
                continue
            try:
                rows = db.list_sessions_rich(
                    source=source_filter,
                    exclude_sources=exclude_list or None,
                    limit=per_profile,
                    offset=0,
                    min_message_count=min_message_count,
                    include_archived=include_archived,
                    archived_only=archived_only,
                    order_by_last_active=order == "recent",
                )
                profile_total = db.session_count(
                    source=source_filter,
                    exclude_sources=exclude_list or None,
                    min_message_count=min_message_count,
                    include_archived=include_archived,
                    archived_only=archived_only,
                    exclude_children=True,
                )
                total += profile_total
                profile_totals[name] = profile_total
                for s in rows:
                    s["profile"] = name
                    s["is_default_profile"] = name == "default"
                    s["is_active"] = (
                        s.get("ended_at") is None
                        and (now - s.get("last_active", s.get("started_at", 0))) < 300
                    )
                    s["archived"] = bool(s.get("archived"))
                    merged.append(ctx._trim_session_list_row(s))
            except Exception as exc:
                errors.append({"profile": name, "error": str(exc)})
            finally:
                db.close()

        sort_key = "last_active" if order == "recent" else "started_at"
        merged.sort(key=lambda s: s.get(sort_key) or s.get("started_at") or 0, reverse=True)
        window = merged[offset:offset + limit]
        return {
            "sessions": window,
            "total": total,
            "profile_totals": profile_totals,
            "limit": limit,
            "offset": offset,
            "errors": errors,
        }

    @app.get("/api/profiles")
    async def list_profiles_endpoint():
        from alice_cli import profiles as profiles_mod
        try:
            loop = ctx.asyncio.get_running_loop()
            profiles = await loop.run_in_executor(None, profiles_mod.list_profiles)
            return {"profiles": [ctx._profile_to_dict(p) for p in profiles]}
        except Exception:
            ctx._log.exception("GET /api/profiles failed; falling back to profile directory scan")
            return {"profiles": ctx._fallback_profile_dicts(profiles_mod)}

    @app.post("/api/profiles")
    async def create_profile_endpoint(body: ProfileCreate):
        from alice_cli import profiles as profiles_mod
        explicit_source = (body.clone_from or "").strip()
        if explicit_source:
            # Duplicating a specific profile: clone its config/skills/SOUL (or full
            # state when clone_all) from the named source rather than "default".
            clone = True
            clone_from = explicit_source
            clone_config = not body.clone_all
        elif body.clone_all:
            # Preserve the dashboard's historical clone-all behavior: a full-copy
            # request with no explicit dropdown source copies from default.
            clone = True
            clone_from = "default"
            clone_config = False
        else:
            clone = body.clone_from_default
            clone_from = "default" if clone else None
            clone_config = clone
        try:
            path = profiles_mod.create_profile(
                name=body.name,
                clone_from=clone_from,
                clone_all=body.clone_all,
                clone_config=clone_config,
                no_skills=body.no_skills,
                description=body.description,
            )
            # Match the CLI's profile-create flow: fresh named profiles get the
            # bundled skills installed. When cloning from default, create_profile()
            # has already copied the source profile's skills, including any
            # user-installed skills. When no_skills=True, create_profile() wrote
            # the opt-out marker and seed_profile_skills() will no-op.
            if not clone:
                profiles_mod.seed_profile_skills(path, quiet=True)

            # Match the CLI's profile-create flow: named profiles should get a
            # wrapper in ~/.local/bin when the alias is safe to create.
            collision = profiles_mod.check_alias_collision(body.name)
            if not collision:
                profiles_mod.create_wrapper_script(body.name)
        except (ValueError, FileExistsError, FileNotFoundError) as e:
            raise ctx.HTTPException(status_code=400, detail=str(e))
        except Exception as e:
            ctx._log.exception("POST /api/profiles failed")
            raise ctx.HTTPException(status_code=500, detail=str(e))

        # Optional explicit model assignment for the new profile. Best-effort:
        # the profile already exists, so a model-write hiccup must not 500 the
        # whole create — the user can set the model later from the Models page
        # or `<profile> setup`.
        provider = (body.provider or "").strip()
        model = (body.model or "").strip()
        model_set = False
        if provider and model:
            try:
                ctx._write_profile_model(path, provider, model)
                model_set = True
            except Exception:
                ctx._log.exception("Setting model for new profile %s failed", body.name)

        # Optional MCP servers. Best-effort, same rationale as model assignment.
        mcp_written = 0
        if body.mcp_servers:
            try:
                mcp_written = ctx._write_profile_mcp_servers(path, body.mcp_servers)
            except Exception:
                ctx._log.exception("Writing MCP servers for new profile %s failed", body.name)

        # Optional "keep" skill selection — replace semantics. When the builder
        # sends an explicit keep list, disable every seeded skill not in it.
        # Best-effort. Skipped when keep_skills is empty (legacy: keep the bundle).
        skills_disabled = 0
        if body.keep_skills:
            try:
                skills_disabled = ctx._disable_unselected_skills(path, body.keep_skills)
            except Exception:
                ctx._log.exception("Applying skill selection for new profile %s failed", body.name)

        # Optional skills-hub installs. Spawned async, scoped to the new profile
        # via `-p <name>` (a fresh subprocess re-binds skills_hub.SKILLS_DIR to the
        # profile's ALICE_HOME at import). Returns PIDs for the UI to poll.
        hub_installs: List[Dict[str, Any]] = []
        for identifier in body.hub_skills:
            ident = (identifier or "").strip()
            if not ident:
                continue
            try:
                proc = ctx._spawn_alice_action(
                    ["-p", body.name, "skills", "install", ident, "--yes"],
                    "skills-install",
                )
                hub_installs.append({"identifier": ident, "pid": proc.pid})
            except Exception:
                ctx._log.exception(
                    "Spawning hub-skill install %s for new profile %s failed",
                    ident,
                    body.name,
                )
                hub_installs.append({"identifier": ident, "pid": None})

        return {
            "ok": True,
            "name": body.name,
            "path": str(path),
            "model_set": model_set,
            "mcp_written": mcp_written,
            "skills_disabled": skills_disabled,
            "hub_installs": hub_installs,
        }

    @app.get("/api/profiles/active")
    async def get_active_profile_endpoint():
        """Return the sticky active profile and the profile this dashboard
        process is currently running as.

        ``active`` is the sticky default written by ``alice profile use`` —
        the profile new CLI invocations pick up. ``current`` is the profile
        the running dashboard/gateway is scoped to (derived from ALICE_HOME).
        """
        from alice_cli import profiles as profiles_mod
        try:
            active = profiles_mod.get_active_profile() or "default"
        except Exception:
            active = "default"
        try:
            current = profiles_mod.get_active_profile_name() or "default"
        except Exception:
            current = "default"
        return {"active": active, "current": current}

    @app.post("/api/profiles/active")
    async def set_active_profile_endpoint(body: ProfileActiveUpdate):
        """Set the sticky active profile (mirrors ``alice profile use``).

        Note: this does not retarget the already-running dashboard process —
        it changes which profile subsequent CLI commands and gateways use.
        """
        from alice_cli import profiles as profiles_mod
        try:
            profiles_mod.set_active_profile(body.name)
        except FileNotFoundError as e:
            raise ctx.HTTPException(status_code=404, detail=str(e))
        except ValueError as e:
            raise ctx.HTTPException(status_code=400, detail=str(e))
        except Exception as e:
            ctx._log.exception("POST /api/profiles/active failed")
            raise ctx.HTTPException(status_code=500, detail=str(e))
        return {"ok": True, "active": profiles_mod.normalize_profile_name(body.name)}

    @app.get("/api/profiles/{name}/setup-command")
    async def get_profile_setup_command(name: str):
        return {"command": ctx._profile_setup_command(name)}

    @app.post("/api/profiles/{name}/open-terminal")
    async def open_profile_terminal_endpoint(name: str):
        try:
            command = ctx._profile_setup_command(name)

            if ctx.sys.platform.startswith("win"):
                ctx.subprocess.Popen(["cmd.exe", "/c", "start", "", command])
            elif ctx.sys.platform == "darwin":
                escaped = command.replace("\\", "\\\\").replace('"', '\\"')
                applescript = (
                    'tell application "Terminal"\n'
                    "activate\n"
                    f'do script "{escaped}"\n'
                    "end tell"
                )
                ctx.subprocess.Popen(["osascript", "-e", applescript])
            else:
                terminal_commands = [
                    ("x-terminal-emulator", ["x-terminal-emulator", "-e", "sh", "-lc", command]),
                    ("gnome-terminal", ["gnome-terminal", "--", "sh", "-lc", command]),
                    ("konsole", ["konsole", "-e", "sh", "-lc", command]),
                    ("xfce4-terminal", ["xfce4-terminal", "-e", f"sh -lc '{command}'"]),
                    ("mate-terminal", ["mate-terminal", "-e", f"sh -lc '{command}'"]),
                    ("lxterminal", ["lxterminal", "-e", f"sh -lc '{command}'"]),
                    ("tilix", ["tilix", "-e", "sh", "-lc", command]),
                    ("alacritty", ["alacritty", "-e", "sh", "-lc", command]),
                    ("kitty", ["kitty", "sh", "-lc", command]),
                    ("xterm", ["xterm", "-e", "sh", "-lc", command]),
                ]
                for executable, popen_args in terminal_commands:
                    if ctx.subprocess.call(
                        ["which", executable],
                        stdout=ctx.subprocess.DEVNULL,
                        stderr=ctx.subprocess.DEVNULL,
                    ) == 0:
                        ctx.subprocess.Popen(popen_args)
                        break
                else:
                    raise ctx.HTTPException(
                        status_code=400,
                        detail="No supported terminal emulator found",
                    )
        except FileNotFoundError as e:
            raise ctx.HTTPException(status_code=404, detail=str(e))
        except ValueError as e:
            raise ctx.HTTPException(status_code=400, detail=str(e))
        except ctx.HTTPException:
            raise
        except Exception as e:
            ctx._log.exception("POST /api/profiles/%s/open-terminal failed", name)
            raise ctx.HTTPException(status_code=500, detail=str(e))
        return {"ok": True, "command": command}

    @app.patch("/api/profiles/{name}")
    async def rename_profile_endpoint(name: str, body: ProfileRename):
        from alice_cli import profiles as profiles_mod
        try:
            path = profiles_mod.rename_profile(name, body.new_name)
        except FileNotFoundError as e:
            raise ctx.HTTPException(status_code=404, detail=str(e))
        except (ValueError, FileExistsError) as e:
            raise ctx.HTTPException(status_code=400, detail=str(e))
        except Exception as e:
            ctx._log.exception("PATCH /api/profiles/%s failed", name)
            raise ctx.HTTPException(status_code=500, detail=str(e))
        return {"ok": True, "name": body.new_name, "path": str(path)}

    @app.delete("/api/profiles/{name}")
    async def delete_profile_endpoint(name: str):
        """Delete a profile. The dashboard collects the user's confirmation in
        its own dialog before this request, so we always pass ``yes=True`` to
        skip the CLI's interactive prompt."""
        from alice_cli import profiles as profiles_mod
        try:
            path = profiles_mod.delete_profile(name, yes=True)
        except FileNotFoundError as e:
            raise ctx.HTTPException(status_code=404, detail=str(e))
        except ValueError as e:
            raise ctx.HTTPException(status_code=400, detail=str(e))
        except Exception as e:
            ctx._log.exception("DELETE /api/profiles/%s failed", name)
            raise ctx.HTTPException(status_code=500, detail=str(e))
        return {"ok": True, "path": str(path)}

    @app.get("/api/profiles/{name}/soul")
    async def get_profile_soul(name: str):
        soul_path = ctx._resolve_profile_dir(name) / "SOUL.md"
        if soul_path.exists():
            try:
                return {"content": soul_path.read_text(encoding="utf-8"), "exists": True}
            except OSError as e:
                raise ctx.HTTPException(status_code=500, detail=f"Could not read SOUL.md: {e}")
        return {"content": "", "exists": False}

    @app.put("/api/profiles/{name}/soul")
    async def update_profile_soul(name: str, body: ProfileSoulUpdate):
        soul_path = ctx._resolve_profile_dir(name) / "SOUL.md"
        try:
            soul_path.write_text(body.content, encoding="utf-8")
        except OSError as e:
            ctx._log.exception("PUT /api/profiles/%s/soul failed", name)
            raise ctx.HTTPException(status_code=500, detail=f"Could not write SOUL.md: {e}")
        return {"ok": True}

    @app.put("/api/profiles/{name}/description")
    async def update_profile_description_endpoint(name: str, body: ProfileDescriptionUpdate):
        """Set or clear a profile's role description (kanban routing signal).

        Empty string clears the description. Non-empty stores it as a
        user-authored description (``description_auto: false``) so the
        auto-describer won't overwrite it on a sweep.
        """
        from alice_cli import profiles as profiles_mod
        profile_dir = ctx._resolve_profile_dir(name)
        text = (body.description or "").strip()
        try:
            profiles_mod.write_profile_meta(
                profile_dir,
                description=text,
                description_auto=False,
            )
        except Exception as e:
            ctx._log.exception("PUT /api/profiles/%s/description failed", name)
            raise ctx.HTTPException(status_code=500, detail=str(e))
        return {"ok": True, "description": text, "description_auto": False}

    @app.put("/api/profiles/{name}/model")
    async def update_profile_model_endpoint(name: str, body: ProfileModelUpdate):
        """Set the main model (``model.default`` + ``model.provider``) for a
        specific profile's config.yaml, without touching the dashboard's own
        active profile. Mirrors ``POST /api/model/set`` (main scope) but scoped
        to the named profile via the ALICE_HOME override.
        """
        profile_dir = ctx._resolve_profile_dir(name)
        provider = (body.provider or "").strip()
        model = (body.model or "").strip()
        if not provider or not model:
            raise ctx.HTTPException(status_code=400, detail="provider and model are required")
        try:
            ctx._write_profile_model(profile_dir, provider, model)
        except Exception as e:
            ctx._log.exception("PUT /api/profiles/%s/model failed", name)
            raise ctx.HTTPException(status_code=500, detail=str(e))
        return {"ok": True, "provider": provider, "model": model}

    @app.post("/api/profiles/{name}/describe-auto")
    async def describe_profile_auto_endpoint(name: str, body: ProfileDescribeAuto):
        """Auto-generate a profile's description via the auxiliary LLM
        (``auxiliary.profile_describer``). Mirrors ``alice profile describe
        <name> --auto``.

        A failed generation (no aux client, LLM error, …) is returned as
        ``ok: false`` with a reason rather than an HTTP error so the UI can
        surface it inline and let the operator fix config and retry.
        """
        ctx._resolve_profile_dir(name)
        try:
            from alice_cli import profile_describer
            outcome = profile_describer.describe_profile(name, overwrite=bool(body.overwrite))
        except Exception as e:
            ctx._log.exception("POST /api/profiles/%s/describe-auto failed", name)
            raise ctx.HTTPException(status_code=500, detail=str(e))
        return {
            "ok": bool(outcome.ok),
            "reason": outcome.reason,
            "description": outcome.description,
            # Only a successful generation is an auto-authored description. A failed
            # sweep leaves any existing description untouched, so don't claim it's
            # auto-generated.
            "description_auto": bool(outcome.ok),
        }

    @app.post("/api/pair")
    async def api_pair_redeem(request: "Request") -> "JSONResponse":
        """Exchange a one-time pairing code for a long-lived device token."""
        from alice_cli.device_pairing import check_rate_limit, redeem_pairing

        if not check_rate_limit(ctx._request_client_ip(request)):
            return ctx.JSONResponse(
                {"ok": False, "error": "too many pairing attempts, wait 5 minutes"},
                status_code=429,
            )
        try:
            body = await request.json()
        except Exception:
            body = {}
        if not isinstance(body, dict):
            body = {}

        payload, error = redeem_pairing(
            code=str(body.get("code") or ""),
            device_name=str(body.get("device_name") or ""),
            device_pubkey=str(body.get("device_pubkey") or ""),
            scopes=body.get("scopes") if isinstance(body.get("scopes"), list) else None,
        )
        if error:
            return ctx.JSONResponse({"ok": False, "error": error}, status_code=401)
        return ctx.JSONResponse(
            {
                "ok": True,
                "protocol": 1,
                "ws_path": "/api/ws",
                **payload,
            }
        )

    @app.get("/api/pair/me")
    async def api_pair_me(request: "Request") -> "JSONResponse":
        from alice_cli.dashboard_auth.device_auth import bearer_token, verify_token

        device = verify_token(bearer_token(request.headers, request.query_params))
        if device is None:
            return ctx.JSONResponse({"ok": False, "error": "unauthorized"}, status_code=401)
        return ctx.JSONResponse(
            {
                "ok": True,
                "device": {
                    "id": device.get("id"),
                    "name": device.get("name"),
                    "scopes": device.get("scopes") or [],
                    "created_at": device.get("created_at") or 0,
                },
            }
        )

    @app.post("/api/pair/revoke")
    async def api_pair_revoke(request: "Request") -> "JSONResponse":
        from alice_cli.dashboard_auth.device_auth import bearer_token, verify_token
        from alice_cli.device_pairing import revoke_device

        device = verify_token(bearer_token(request.headers, request.query_params))
        if device is None:
            return ctx.JSONResponse({"ok": False, "error": "unauthorized"}, status_code=401)
        revoke_device(str(device.get("id") or ""))
        return ctx.JSONResponse({"ok": True, "revoked": device.get("id")})
    _handlers = locals()
    globals().update({name: _handlers[name] for name in ('get_profiles_sessions', 'list_profiles_endpoint', 'create_profile_endpoint', 'get_active_profile_endpoint', 'set_active_profile_endpoint', 'get_profile_setup_command', 'open_profile_terminal_endpoint', 'rename_profile_endpoint', 'delete_profile_endpoint', 'get_profile_soul', 'update_profile_soul', 'update_profile_description_endpoint', 'update_profile_model_endpoint', 'describe_profile_auto_endpoint', 'api_pair_redeem', 'api_pair_me', 'api_pair_revoke')})
