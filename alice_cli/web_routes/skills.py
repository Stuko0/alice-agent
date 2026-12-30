"""Dashboard API routes: skills (extracted from web_server.py with injected ctx)."""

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
    @app.get("/api/migration/scan")
    async def api_migration_scan(request: Request) -> dict:
        """Detect an OpenClaw installation to migrate from."""
        ctx._require_token(request)
        from alice_cli.claw import _resolve_source_dir

        source = _resolve_source_dir(None)
        if source is None:
            return {"found": False, "source_dir": None}
        return {"found": True, "source_dir": str(source.resolve())}

    @app.post("/api/migration/preview")
    async def api_migration_preview(request: Request) -> dict:
        """Dry-run preview of an OpenClaw → Alice migration."""
        ctx._require_token(request)
        from alice_cli.claw import migration_plan

        body = await ctx._migration_body(request)
        result = migration_plan(
            source=body.get("source"),
            preset=body.get("preset", "full"),
            overwrite=bool(body.get("overwrite")),
            migrate_secrets=bool(body.get("migrate_secrets")),
            skill_conflict=body.get("skill_conflict", "skip"),
        )
        if not result.get("ok"):
            raise ctx.HTTPException(status_code=400, detail=result.get("error", "migration preview failed"))
        return result

    @app.post("/api/migration/apply")
    async def api_migration_apply(request: Request) -> dict:
        """Execute the OpenClaw → Alice migration."""
        ctx._require_token(request)
        from alice_cli.claw import migration_apply

        body = await ctx._migration_body(request)
        result = migration_apply(
            source=body.get("source"),
            preset=body.get("preset", "full"),
            overwrite=bool(body.get("overwrite")),
            migrate_secrets=bool(body.get("migrate_secrets")),
            skill_conflict=body.get("skill_conflict", "skip"),
        )
        if not result.get("ok"):
            raise ctx.HTTPException(status_code=400, detail=result.get("error", "migration failed"))
        return result

    @app.post("/api/skills/hub/install")
    async def install_skill_hub(body: SkillInstallRequest, profile: Optional[str] = None):
        identifier = (body.identifier or "").strip()
        if not identifier:
            raise ctx.HTTPException(status_code=400, detail="identifier is required")
        try:
            proc = ctx._spawn_alice_action(
                ctx._profile_cli_args(body.profile or profile)
                + ["skills", "install", identifier, "--yes"],
                "skills-install",
            )
        except ctx.HTTPException:
            raise
        except Exception as exc:
            ctx._log.exception("Failed to spawn skills install")
            raise ctx.HTTPException(status_code=500, detail=f"Failed to install skill: {exc}")
        return {"ok": True, "pid": proc.pid, "name": "skills-install"}

    @app.post("/api/skills/hub/uninstall")
    async def uninstall_skill_hub(body: SkillUninstallRequest, profile: Optional[str] = None):
        name = (body.name or "").strip()
        if not name:
            raise ctx.HTTPException(status_code=400, detail="name is required")
        try:
            proc = ctx._spawn_alice_action(
                ctx._profile_cli_args(body.profile or profile) + ["skills", "uninstall", name, "--yes"],
                "skills-uninstall",
            )
        except ctx.HTTPException:
            raise
        except Exception as exc:
            ctx._log.exception("Failed to spawn skills uninstall")
            raise ctx.HTTPException(status_code=500, detail=f"Failed to uninstall skill: {exc}")
        return {"ok": True, "pid": proc.pid, "name": "skills-uninstall"}

    @app.post("/api/skills/hub/update")
    async def update_skills_hub(
        body: Optional[SkillsUpdateRequest] = None, profile: Optional[str] = None
    ):
        try:
            effective = (body.profile if body else None) or profile
            proc = ctx._spawn_alice_action(
                ctx._profile_cli_args(effective) + ["skills", "update"], "skills-update"
            )
        except ctx.HTTPException:
            raise
        except Exception as exc:
            ctx._log.exception("Failed to spawn skills update")
            raise ctx.HTTPException(status_code=500, detail=f"Failed to update skills: {exc}")
        return {"ok": True, "pid": proc.pid, "name": "skills-update"}

    @app.get("/api/skills/hub/sources")
    async def list_skills_hub_sources(profile: Optional[str] = None):
        """List the configured skill-hub sources and installed-skill provenance.

        Gives the dashboard something to show BEFORE a search runs — which hubs
        are wired up, their trust tier, and a set of featured skills pulled from
        the centralized index (zero extra API calls).  Without this the Browse-hub
        tab is a blank page with no indication it's even connected to anything.
        ``profile`` scopes the installed-skill provenance to that profile.
        """

        def _run():
            from tools.skills_hub import create_source_router

            sources = create_source_router()
            out = []
            index_available = False
            featured = []
            for src in sources:
                sid = src.source_id()
                entry = {
                    "id": sid,
                    "label": ctx._SKILL_HUB_SOURCE_LABELS.get(sid, sid),
                }
                # GitHub exposes a rate-limit flag; the index an availability flag.
                if sid == "github":
                    try:
                        entry["rate_limited"] = bool(getattr(src, "is_rate_limited", False))
                    except Exception:
                        entry["rate_limited"] = False
                if sid == "alice-index":
                    try:
                        index_available = bool(getattr(src, "is_available", False))
                    except Exception:
                        index_available = False
                    entry["available"] = index_available
                    # Empty-query search on the index returns featured/popular skills.
                    if index_available:
                        try:
                            featured = [
                                ctx._skill_meta_to_payload(m) for m in src.search("", limit=12)
                            ]
                        except Exception:
                            featured = []
                out.append(entry)
            return {
                "sources": out,
                "index_available": index_available,
                "featured": featured,
                "installed": ctx._installed_hub_identifiers(profile),
            }

        try:
            return await ctx.asyncio.to_thread(_run)
        except ctx.HTTPException:
            raise
        except Exception as exc:
            ctx._log.exception("skills hub sources listing failed")
            raise ctx.HTTPException(status_code=502, detail=f"Hub sources failed: {exc}")

    @app.get("/api/skills/hub/search")
    async def search_skills_hub(
        q: str = "", source: str = "all", limit: int = 20, profile: Optional[str] = None
    ):
        """Search the skill hub across all configured sources.

        Network-bound (parallel source search); runs in a thread so the FastAPI
        loop isn't blocked.  Returns structured results the UI installs by
        identifier via POST /api/skills/hub/install, previews via
        /api/skills/hub/preview, and scans via /api/skills/hub/scan.
        """
        query = (q or "").strip()
        if not query:
            return {"results": [], "source_counts": {}, "timed_out": [], "installed": {}}

        def _run():
            from tools.skills_hub import create_source_router, parallel_search_sources

            sources = create_source_router()
            capped = min(max(limit, 1), 50)
            all_results, source_counts, timed_out = parallel_search_sources(
                sources, query=query, source_filter=source or "all", overall_timeout=30
            )

            # Dedupe by identifier, preferring higher trust (mirrors unified_search).
            _rank = {"builtin": 2, "trusted": 1, "community": 0}
            seen = {}
            for r in all_results:
                if r.identifier not in seen:
                    seen[r.identifier] = r
                elif _rank.get(r.trust_level, 0) > _rank.get(seen[r.identifier].trust_level, 0):
                    seen[r.identifier] = r
            deduped = list(seen.values())[:capped]

            return {
                "results": [ctx._skill_meta_to_payload(m) for m in deduped],
                "source_counts": source_counts,
                "timed_out": timed_out,
                "installed": ctx._installed_hub_identifiers(profile),
            }

        try:
            return await ctx.asyncio.to_thread(_run)
        except ctx.HTTPException:
            raise
        except Exception as exc:
            ctx._log.exception("skills hub search failed")
            raise ctx.HTTPException(status_code=502, detail=f"Hub search failed: {exc}")

    @app.get("/api/skills/hub/preview")
    async def preview_skill_hub(identifier: str = ""):
        """Fetch a hub skill's SKILL.md content + metadata for in-dashboard reading.

        Resolves the identifier across configured sources (same path the CLI
        installer uses), then returns the rendered SKILL.md text and the file
        manifest WITHOUT installing anything.  This is the 'read the actual skill
        before installing' affordance the Browse-hub tab was missing.
        """
        ident = (identifier or "").strip()
        if not ident:
            raise ctx.HTTPException(status_code=400, detail="identifier is required")

        def _run():
            from alice_cli.skills_hub import _resolve_source_meta_and_bundle
            from tools.skills_hub import create_source_router

            sources = create_source_router()
            meta, bundle, _src = _resolve_source_meta_and_bundle(ident, sources)
            if not bundle and not meta:
                return None

            files = {}
            skill_md = ""
            if bundle:
                for rel, content in (bundle.files or {}).items():
                    if isinstance(content, bytes):
                        # Some sources (e.g. official optional skills) store every
                        # file as bytes.  Decode text so SKILL.md / docs render;
                        # only fall back to a placeholder for genuinely-binary data.
                        try:
                            files[rel] = content.decode("utf-8")
                        except UnicodeDecodeError:
                            files[rel] = "(binary file)"
                    else:
                        files[rel] = content
                skill_md = files.get("SKILL.md", "") or ""

            m = meta or bundle
            return {
                "name": getattr(m, "name", ident),
                "description": getattr(m, "description", "") or "",
                "source": getattr(m, "source", "") or "",
                "identifier": getattr(m, "identifier", ident) or ident,
                "trust_level": getattr(m, "trust_level", "community") or "community",
                "repo": getattr(m, "repo", None),
                "tags": list(getattr(m, "tags", None) or []),
                "skill_md": skill_md,
                "files": sorted(files.keys()),
            }

        try:
            result = await ctx.asyncio.to_thread(_run)
        except Exception as exc:
            ctx._log.exception("skills hub preview failed")
            raise ctx.HTTPException(status_code=502, detail=f"Hub preview failed: {exc}")
        if result is None:
            raise ctx.HTTPException(status_code=404, detail=f"Skill not found: {ident}")
        return result

    @app.get("/api/skills/hub/scan")
    async def scan_skill_hub(identifier: str = ""):
        """Run the install-time security scan on a hub skill WITHOUT installing it.

        Fetches the bundle, quarantines it, and runs the same `scan_skill` /
        `should_allow_install` pipeline the CLI installer uses — then cleans up the
        quarantine.  Returns the verdict, per-finding detail, trust tier, and the
        install-policy decision so the dashboard can show a visual safety result
        on demand (the 'scan' button the Browse-hub tab was missing).
        """
        ident = (identifier or "").strip()
        if not ident:
            raise ctx.HTTPException(status_code=400, detail="identifier is required")

        def _run():
            import shutil as _shutil

            from alice_cli.skills_hub import _resolve_source_meta_and_bundle
            from tools.skills_hub import create_source_router, quarantine_bundle
            from tools.skills_guard import scan_skill, should_allow_install

            sources = create_source_router()
            meta, bundle, _src = _resolve_source_meta_and_bundle(ident, sources)
            if not bundle:
                return None

            if bundle.source == "official":
                scan_source = "official"
            else:
                scan_source = (
                    getattr(bundle, "identifier", "")
                    or getattr(meta, "identifier", "")
                    or ident
                )

            q_path = None
            try:
                q_path = quarantine_bundle(bundle)
                result = scan_skill(q_path, source=scan_source)
            finally:
                if q_path is not None:
                    _shutil.rmtree(q_path, ignore_errors=True)

            allowed, reason = should_allow_install(result, force=False)
            # `allowed` may be None ("ask") for agent-created/dangerous gates.
            if allowed is True:
                policy = "allow"
            elif allowed is None:
                policy = "ask"
            else:
                policy = "block"

            findings = [
                {
                    "severity": f.severity,
                    "category": f.category,
                    "file": f.file,
                    "line": f.line,
                    "description": f.description,
                }
                for f in result.findings
            ]
            # Per-severity tally for an at-a-glance summary.
            counts = {"critical": 0, "high": 0, "medium": 0, "low": 0}
            for f in result.findings:
                if f.severity in counts:
                    counts[f.severity] += 1

            return {
                "name": result.skill_name,
                "identifier": ident,
                "source": result.source,
                "trust_level": result.trust_level,
                "verdict": result.verdict,
                "summary": result.summary,
                "policy": policy,
                "policy_reason": reason,
                "findings": findings,
                "severity_counts": counts,
            }

        try:
            result = await ctx.asyncio.to_thread(_run)
        except Exception as exc:
            ctx._log.exception("skills hub scan failed")
            raise ctx.HTTPException(status_code=502, detail=f"Hub scan failed: {exc}")
        if result is None:
            raise ctx.HTTPException(status_code=404, detail=f"Skill not found: {ident}")
        return result

    @app.get("/api/skills")
    async def get_skills(profile: Optional[str] = None):
        from tools.skills_tool import _find_all_skills
        from alice_cli.skills_config import get_disabled_skills
        with ctx._profile_scope(profile):
            config = ctx.load_config()
            disabled = get_disabled_skills(config)
            skills = _find_all_skills(skip_disabled=True)
        for s in skills:
            s["enabled"] = s["name"] not in disabled
        return skills

    @app.put("/api/skills/toggle")
    async def toggle_skill(body: SkillToggle, profile: Optional[str] = None):
        from alice_cli.skills_config import get_disabled_skills, save_disabled_skills
        with ctx._profile_scope(body.profile or profile):
            config = ctx.load_config()
            disabled = get_disabled_skills(config)
            if body.enabled:
                disabled.discard(body.name)
            else:
                disabled.add(body.name)
            save_disabled_skills(config, disabled)
        return {"ok": True, "name": body.name, "enabled": body.enabled}

    @app.get("/api/skills/content")
    async def get_skill_content(name: str, profile: Optional[str] = None):
        """Return the raw SKILL.md text for a skill, for the dashboard editor."""
        from tools.skill_manager_tool import _find_skill

        with ctx._profile_scope(profile):
            found = _find_skill(name)
            if not found:
                raise ctx.HTTPException(status_code=404, detail=f"Skill '{name}' not found.")
            skill_md = found["path"] / "SKILL.md"
            if not skill_md.exists():
                raise ctx.HTTPException(status_code=404, detail=f"Skill '{name}' has no SKILL.md.")
            try:
                content = skill_md.read_text(encoding="utf-8")
            except OSError as exc:
                raise ctx.HTTPException(status_code=500, detail=str(exc)) from exc
            return {"name": name, "content": content, "path": str(skill_md)}

    @app.post("/api/skills")
    async def create_skill(body: SkillCreate):
        """Create a new custom skill (SKILL.md) from the dashboard editor.

        Calls the same validated write path as the agent's ``skill_manage``
        tool (frontmatter validation, name/category validation, size limit,
        optional security scan) — but bypasses the agent write-approval gate:
        a write from the authenticated dashboard IS the user acting directly.
        """
        from tools.skill_manager_tool import _create_skill

        with ctx._profile_scope(body.profile):
            result = _create_skill(body.name, body.content, body.category or None)
        if not result.get("success"):
            raise ctx.HTTPException(status_code=400, detail=result.get("error", "Failed to create skill."))
        ctx._clear_skills_prompt_cache()
        return result

    @app.put("/api/skills/content")
    async def update_skill_content(body: SkillContentUpdate):
        """Replace the SKILL.md of an existing skill (full rewrite) from the editor."""
        from tools.skill_manager_tool import _edit_skill

        with ctx._profile_scope(body.profile):
            result = _edit_skill(body.name, body.content)
        if not result.get("success"):
            err = result.get("error", "Failed to update skill.")
            status = 404 if "not found" in str(err).lower() else 400
            raise ctx.HTTPException(status_code=status, detail=err)
        ctx._clear_skills_prompt_cache()
        return result
    _handlers = locals()
    globals().update({name: _handlers[name] for name in ('api_migration_scan', 'api_migration_preview', 'api_migration_apply', 'install_skill_hub', 'uninstall_skill_hub', 'update_skills_hub', 'list_skills_hub_sources', 'search_skills_hub', 'preview_skill_hub', 'scan_skill_hub', 'get_skills', 'toggle_skill', 'get_skill_content', 'create_skill', 'update_skill_content')})
