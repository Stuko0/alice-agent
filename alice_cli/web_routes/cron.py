"""Dashboard API routes: cron (extracted from web_server.py with injected ctx)."""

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
    @app.get("/api/cron/jobs")
    async def list_cron_jobs(profile: str = "all"):
        requested = (profile or "all").strip()
        if requested.lower() != "all":
            return ctx._call_cron_for_profile(requested, "list_jobs", True)

        jobs: List[Dict[str, Any]] = []
        for item in ctx._cron_profile_dicts():
            name = str(item.get("name") or "")
            if not name:
                continue
            try:
                jobs.extend(ctx._call_cron_for_profile(name, "list_jobs", True))
            except Exception:
                ctx._log.exception("Failed to list cron jobs for profile %s", name)
        return jobs

    @app.get("/api/cron/jobs/{job_id}")
    async def get_cron_job(job_id: str, profile: Optional[str] = None):
        selected = profile or ctx._find_cron_job_profile(job_id)
        if not selected:
            raise ctx.HTTPException(status_code=404, detail="Job not found")
        job = ctx._call_cron_for_profile(selected, "get_job", job_id)
        if not job:
            raise ctx.HTTPException(status_code=404, detail="Job not found")
        return job

    @app.get("/api/cron/jobs/{job_id}/runs")
    async def list_cron_job_runs(job_id: str, profile: Optional[str] = None, limit: int = 20):
        """Run sessions produced by a cron job, newest first.

        Cron runs are stored as ordinary sessions whose id is
        ``cron_{job_id}_{timestamp}`` (see cron/scheduler.run_job). A job's history
        is therefore every session whose id carries that prefix; ``source='cron'``
        narrows it and the id prefix binds it to this job. Powers the run-history
        list under each job in the desktop cron detail. Same row shape as
        ``/api/sessions`` so the frontend can reuse SessionInfo.

        Backed by ``SessionDB.list_cron_job_runs`` — a bounded ``[prefix, hi)``
        id-range scan, not the compression-chain CTE used for the recents list,
        so the cost scales with the requested window and not the (unbounded) total
        cron history.
        """
        selected = profile or ctx._find_cron_job_profile(job_id)
        # job_id may be a human name; resolve to the canonical id used in run-session ids.
        canonical = job_id
        if selected:
            job = ctx._call_cron_for_profile(selected, "get_job", job_id)
            if job and job.get("id"):
                canonical = str(job["id"])

        try:
            limit_n = max(1, min(int(limit), 100))
        except (TypeError, ValueError):
            limit_n = 20

        db = ctx._open_session_db_for_profile(selected)
        try:
            runs = db.list_cron_job_runs(canonical, limit=limit_n, offset=0)
            now = ctx.time.time()
            for s in runs:
                s["is_active"] = (
                    s.get("ended_at") is None
                    and (now - s.get("last_active", s.get("started_at", 0))) < 300
                )
                s["archived"] = bool(s.get("archived"))
                if selected:
                    s["profile"] = selected
            return {"runs": runs, "limit": limit_n}
        finally:
            db.close()

    @app.post("/api/cron/jobs")
    async def create_cron_job(body: CronJobCreate, profile: str = "default"):
        try:
            profile_name, profile_home = ctx._cron_profile_home(profile)
            script = ctx._normalize_dashboard_cron_script(body.script, profile_home)
            skills = ctx._cron_string_list(body.skills)
            context_from = ctx._cron_string_list(body.context_from)
            ctx._validate_dashboard_cron_context_from(context_from, profile_name)
            no_agent = bool(body.no_agent)
            ctx._validate_dashboard_cron_effective_job({
                "prompt": body.prompt,
                "skills": skills,
                "script": script,
                "no_agent": no_agent,
            })
            return ctx._call_cron_for_profile(
                profile_name,
                "create_job",
                prompt=body.prompt or "",
                schedule=body.schedule,
                name=body.name,
                deliver=ctx._cron_optional_text(body.deliver) or "local",
                skills=skills,
                model=ctx._cron_optional_text(body.model),
                provider=ctx._cron_optional_text(body.provider),
                base_url=ctx._cron_optional_text(body.base_url, strip_trailing_slash=True),
                script=script,
                context_from=context_from,
                enabled_toolsets=ctx._cron_string_list(body.enabled_toolsets),
                workdir=ctx._cron_optional_text(body.workdir),
                no_agent=no_agent,
            )
        except ctx.HTTPException:
            raise
        except Exception as e:
            ctx._log.exception("POST /api/cron/jobs failed")
            raise ctx.HTTPException(status_code=400, detail=str(e))

    @app.get("/api/cron/delivery-targets")
    async def get_cron_delivery_targets():
        """Delivery targets the cron dropdown should offer.

        Always includes the implicit ``local`` option. Beyond that, the list is
        derived dynamically from the configured gateway platforms via
        ``cron.scheduler.cron_delivery_targets()`` — no hardcoded platform list. A
        configured platform that hasn't set its cron home channel is still returned
        with ``home_target_set: false`` so the UI can surface it as "configure a
        home channel first" rather than hiding it.
        """
        targets = [
            {
                "id": "local",
                "name": "Local (save only)",
                "home_target_set": True,
                "home_env_var": None,
            }
        ]
        try:
            from cron.scheduler import cron_delivery_targets

            targets.extend(cron_delivery_targets())
        except Exception:
            ctx._log.exception("GET /api/cron/delivery-targets failed")
        return {"targets": targets}

    @app.put("/api/cron/jobs/{job_id}")
    async def update_cron_job(job_id: str, body: CronJobUpdate, profile: Optional[str] = None):
        selected = profile or ctx._find_cron_job_profile(job_id)
        if not selected:
            raise ctx.HTTPException(status_code=404, detail="Job not found")
        try:
            profile_name, profile_home = ctx._cron_profile_home(selected)
            existing = ctx._call_cron_for_profile(profile_name, "get_job", job_id)
            if not existing:
                raise ctx.HTTPException(status_code=404, detail="Job not found")
            updates = ctx._normalize_dashboard_cron_updates(
                body.updates,
                profile_home,
            )
            if "context_from" in updates:
                ctx._validate_dashboard_cron_context_from(
                    updates.get("context_from"),
                    profile_name,
                )
            execution_fields = {"prompt", "skill", "skills", "script", "no_agent"}
            if execution_fields.intersection(updates):
                effective = {**existing, **updates}
                if "skills" in updates and "skill" not in updates:
                    effective["skill"] = None
                ctx._validate_dashboard_cron_effective_job(effective)
            job = ctx._call_cron_for_profile(profile_name, "update_job", job_id, updates)
        except ctx.HTTPException:
            raise
        except ValueError as exc:
            raise ctx.HTTPException(status_code=400, detail=str(exc)) from exc
        if not job:
            raise ctx.HTTPException(status_code=404, detail="Job not found")
        return job

    @app.post("/api/cron/jobs/{job_id}/pause")
    async def pause_cron_job(job_id: str, profile: Optional[str] = None):
        selected = profile or ctx._find_cron_job_profile(job_id)
        if not selected:
            raise ctx.HTTPException(status_code=404, detail="Job not found")
        job = ctx._call_cron_for_profile(selected, "pause_job", job_id)
        if not job:
            raise ctx.HTTPException(status_code=404, detail="Job not found")
        return job

    @app.post("/api/cron/jobs/{job_id}/resume")
    async def resume_cron_job(job_id: str, profile: Optional[str] = None):
        selected = profile or ctx._find_cron_job_profile(job_id)
        if not selected:
            raise ctx.HTTPException(status_code=404, detail="Job not found")
        job = ctx._call_cron_for_profile(selected, "resume_job", job_id)
        if not job:
            raise ctx.HTTPException(status_code=404, detail="Job not found")
        return job

    @app.post("/api/cron/jobs/{job_id}/trigger")
    async def trigger_cron_job(job_id: str, profile: Optional[str] = None):
        selected = profile or ctx._find_cron_job_profile(job_id)
        if not selected:
            raise ctx.HTTPException(status_code=404, detail="Job not found")
        job = ctx._call_cron_for_profile(selected, "trigger_job", job_id)
        if not job:
            raise ctx.HTTPException(status_code=404, detail="Job not found")
        return job

    @app.delete("/api/cron/jobs/{job_id}")
    async def delete_cron_job(job_id: str, profile: Optional[str] = None):
        selected = profile or ctx._find_cron_job_profile(job_id)
        if not selected:
            raise ctx.HTTPException(status_code=404, detail="Job not found")
        try:
            removed = ctx._call_cron_for_profile(selected, "remove_job", job_id)
        except ValueError as exc:
            raise ctx.HTTPException(status_code=400, detail=str(exc)) from exc
        if not removed:
            raise ctx.HTTPException(status_code=404, detail="Job not found")
        return {"ok": True}

    @app.get("/api/cron/blueprints")
    async def list_cron_blueprints():
        """Return the blueprint catalog as form schemas for the dashboard gallery.

        The ``deliver`` slot's options are rewritten from the user's actually
        configured gateway platforms (plus the universal origin/local/all), so the
        form never offers a platform that isn't connected.
        """
        try:
            from cron.blueprint_catalog import CATALOG, blueprint_catalog_entry

            deliver_options = None
            try:
                from cron.scheduler import cron_delivery_targets

                platforms = [t["id"] for t in cron_delivery_targets() if t.get("id")]
                deliver_options = ["origin", "local", *platforms]
            except Exception:
                ctx._log.debug("cron_delivery_targets unavailable; using static deliver options", exc_info=True)

            entries = []
            for r in CATALOG:
                entry = blueprint_catalog_entry(r)
                if deliver_options:
                    for f in entry.get("fields", []):
                        if f.get("name") == "deliver":
                            f["options"] = deliver_options
                entries.append(entry)
            return {"blueprints": entries}
        except Exception as e:
            ctx._log.exception("GET /api/cron/blueprints failed")
            raise ctx.HTTPException(status_code=500, detail=str(e))

    @app.post("/api/cron/blueprints/instantiate")
    async def instantiate_blueprint(body: AutomationBlueprintInstantiate, profile: str = "default"):
        """Fill a blueprint's slots and create the cron job (form-submit path)."""
        try:
            from cron.blueprint_catalog import fill_blueprint, get_blueprint, BlueprintFillError

            blueprint = get_blueprint(body.blueprint)
            if blueprint is None:
                raise ctx.HTTPException(status_code=404, detail=f"Unknown blueprint: {body.blueprint}")
            try:
                spec = fill_blueprint(blueprint, body.values)
            except BlueprintFillError as exc:
                # Field-level validation error — 422 so the form can show it inline.
                raise ctx.HTTPException(status_code=422, detail=str(exc)) from exc
            # Blueprint-created jobs deliver to the dashboard's configured target by
            # default; the form's deliver slot overrides via spec["deliver"].
            spec.pop("origin", None)
            return ctx._call_cron_for_profile(profile, "create_job", **spec)
        except ctx.HTTPException:
            raise
        except Exception as e:
            ctx._log.exception("POST /api/cron/blueprints/instantiate failed")
            raise ctx.HTTPException(status_code=400, detail=str(e))
    _handlers = locals()
    globals().update({name: _handlers[name] for name in ('list_cron_jobs', 'get_cron_job', 'list_cron_job_runs', 'create_cron_job', 'get_cron_delivery_targets', 'update_cron_job', 'pause_cron_job', 'resume_cron_job', 'trigger_cron_job', 'delete_cron_job', 'list_cron_blueprints', 'instantiate_blueprint')})
