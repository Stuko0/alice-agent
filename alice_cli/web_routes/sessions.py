"""Dashboard API routes: sessions (extracted from web_server.py with injected ctx)."""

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
    @app.get("/api/sessions")
    async def get_sessions(
        limit: int = 20,
        offset: int = 0,
        min_messages: int = 0,
        archived: str = "exclude",
        order: str = "created",
        source: str = None,
        exclude_sources: str = None,
        cwd_prefix: str = None,
        profile: Optional[str] = None,
    ):
        """List sessions.

        ``archived`` controls how soft-archived sessions are treated:
        ``exclude`` (default) hides them, ``only`` returns just the archived ones
        (used by the desktop "Archived sessions" settings panel), and ``include``
        returns both.

        ``order`` controls pagination order: ``created`` (default, by original
        start time) or ``recent`` (by latest activity across the compression
        chain). ``recent`` keeps a long-running conversation on the first page
        after it auto-compresses into a fresh continuation id.
        """
        if archived not in ("exclude", "only", "include"):
            raise ctx.HTTPException(
                status_code=400,
                detail="archived must be one of: exclude, only, include",
            )
        if order not in ("created", "recent"):
            raise ctx.HTTPException(
                status_code=400,
                detail="order must be one of: created, recent",
            )
        profile_name: Optional[str] = None
        if profile:
            profile_name, _ = ctx._cron_profile_home(profile)
        try:
            db = ctx._open_session_db_for_profile(profile)
            try:
                min_message_count = max(0, min_messages)
                archived_only = archived == "only"
                include_archived = archived == "include"
                # Optional source scoping: ``source`` includes a single class,
                # ``exclude_sources`` (comma-separated) drops classes. The desktop
                # uses these to split recents (exclude=cron) from the cron-jobs
                # section (source=cron) into two independent lists.
                exclude_list = [s for s in (exclude_sources or "").split(",") if s.strip()]
                sessions = db.list_sessions_rich(
                    source=source or None,
                    exclude_sources=exclude_list or None,
                    cwd_prefix=(cwd_prefix or None),
                    limit=limit,
                    offset=offset,
                    min_message_count=min_message_count,
                    include_archived=include_archived,
                    archived_only=archived_only,
                    order_by_last_active=order == "recent",
                )
                total = db.session_count(
                    source=source or None,
                    cwd_prefix=(cwd_prefix or None),
                    exclude_sources=exclude_list or None,
                    min_message_count=min_message_count,
                    include_archived=include_archived,
                    archived_only=archived_only,
                    exclude_children=True,
                )
                now = ctx.time.time()
                for s in sessions:
                    s["is_active"] = (
                        s.get("ended_at") is None
                        and (now - s.get("last_active", s.get("started_at", 0))) < 300
                    )
                    if profile_name:
                        s["profile"] = profile_name
                        s["is_default_profile"] = profile_name == "default"
                    # SQLite stores the flag as 0/1; expose a real JSON boolean.
                    s["archived"] = bool(s.get("archived"))
                    ctx._trim_session_list_row(s)
                return {"sessions": sessions, "total": total, "limit": limit, "offset": offset}
            finally:
                db.close()
        except ctx.HTTPException:
            raise
        except Exception:
            ctx._log.exception("GET /api/sessions failed")
            raise ctx.HTTPException(status_code=500, detail="Internal server error")

    @app.get("/api/sessions/search")
    async def search_sessions(q: str = "", limit: int = 20, profile: Optional[str] = None):
        """Search sessions by ID plus full-text message content using FTS5.

        Direct session-id matches are surfaced first, then FTS message-content
        matches. Results are deduped by compression lineage, not by raw
        ``session_id``. Auto-compression rotates a conversation onto a fresh
        session id (and leaves the old segment's messages in the FTS index), so one
        logical chat can own many ``sessions`` rows that all match the same query.
        Branches also use ``parent_session_id``, but they are real alternate
        conversations; don't collapse branch-specific hits back into the parent.
        """
        if not q or not q.strip():
            return {"results": []}
        try:
            db = ctx._open_session_db_for_profile(profile)
            try:
                safe_limit = max(1, min(int(limit or 20), 100))

                # Walk parent_session_id to the compression root, memoized so a
                # chain of compression segments only costs one walk. We deliberately
                # stop at branch/delegate edges: those sessions may diverge from the
                # parent and should remain searchable on their own.
                root_cache: dict = {}

                def compression_root(session_id: str) -> str:
                    if not session_id:
                        return session_id
                    if session_id in root_cache:
                        return root_cache[session_id]
                    chain = []
                    cur = session_id
                    visited = set()
                    root = session_id
                    while cur and cur not in visited:
                        visited.add(cur)
                        chain.append(cur)
                        if cur in root_cache:
                            root = root_cache[cur]
                            break
                        try:
                            s = db.get_session(cur)
                        except Exception:
                            s = None
                        if not s:
                            root = cur
                            break
                        parent = s.get("parent_session_id") if isinstance(s, dict) else None
                        if not parent:
                            root = cur
                            break
                        try:
                            parent_session = db.get_session(parent)
                        except Exception:
                            parent_session = None
                        if not parent_session:
                            root = cur
                            break
                        parent_ended_at = parent_session.get("ended_at")
                        started_at = s.get("started_at")
                        is_compression_edge = (
                            parent_session.get("end_reason") == "compression"
                            and parent_ended_at is not None
                            and started_at is not None
                            and started_at >= parent_ended_at
                        )
                        if not is_compression_edge:
                            root = cur
                            break
                        cur = parent
                    for node in chain:
                        root_cache[node] = root
                    return root

                tip_cache: dict = {}

                def lineage_tip(root_id: str) -> str:
                    if root_id in tip_cache:
                        return tip_cache[root_id]
                    tip = root_id
                    try:
                        resolved = db.get_compression_tip(root_id)
                        if resolved:
                            tip = resolved
                    except Exception:
                        pass
                    tip_cache[root_id] = tip
                    return tip

                # Both ID matches and content matches share one keyspace, keyed by
                # compression lineage root, so an id-hit and a content-hit on the
                # same logical conversation collapse to a single result. The first
                # hit for a lineage wins; ID matches run first and take priority.
                seen: dict = {}

                def add_lineage_result(raw_sid: str, payload: dict) -> None:
                    if not raw_sid:
                        return
                    root = compression_root(raw_sid)
                    if root in seen or len(seen) >= safe_limit:
                        return
                    payload = dict(payload)
                    payload["session_id"] = lineage_tip(root)
                    payload["lineage_root"] = root
                    seen[root] = payload

                # Direct ID matches first: users often paste a session id from CLI,
                # logs, or another Alice surface. FTS can't find those unless the
                # id happens to appear in message text. search_sessions_by_id is
                # SQL-bounded, so this stays cheap even with thousands of sessions.
                for row in db.search_sessions_by_id(q, limit=safe_limit, include_archived=True):
                    sid = row.get("id")
                    preview = (row.get("preview") or "").strip()
                    snippet = preview or f"Session ID: {sid}"
                    add_lineage_result(
                        sid,
                        {
                            "snippet": snippet,
                            "role": None,
                            "source": row.get("source"),
                            "model": row.get("model"),
                            "session_started": row.get("started_at"),
                        },
                    )

                # Auto-add prefix wildcards so partial words match
                # e.g. "nimb" → "nimb*" matches "nimby"
                # Preserve quoted phrases and existing wildcards as-is
                import re
                terms = []
                for token in re.findall(r'"[^"]*"|\S+', q.strip()):
                    if token.startswith('"') or token.endswith("*"):
                        terms.append(token)
                    else:
                        terms.append(token + "*")
                prefix_query = " ".join(terms)
                # Over-fetch so lineage dedup can still surface `limit` distinct
                # conversations even when several hits collapse onto one root.
                fetch_limit = max(safe_limit * 5, 50)
                matches = db.search_messages(query=prefix_query, limit=fetch_limit)

                for m in matches:
                    if len(seen) >= safe_limit:
                        break
                    add_lineage_result(
                        m["session_id"],
                        {
                            "snippet": m.get("snippet", ""),
                            "role": m.get("role"),
                            "source": m.get("source"),
                            "model": m.get("model"),
                            "session_started": m.get("session_started"),
                        },
                    )
                return {"results": list(seen.values())}
            finally:
                db.close()
        except ctx.HTTPException:
            raise
        except Exception:
            ctx._log.exception("GET /api/sessions/search failed")
            raise ctx.HTTPException(status_code=500, detail="Search failed")

    @app.post("/api/sessions/bulk-delete")
    async def bulk_delete_sessions_endpoint(body: BulkDeleteSessions):
        """Delete every session in ``body.ids`` in a single DB transaction.

        Backs the dashboard's bulk-select-and-delete flow on the sessions
        page. POST (not DELETE) because most HTTP clients refuse to send a
        request body on DELETE and a body is the natural shape for a list
        of IDs — Starlette accepts both, but POSTing a list keeps proxies,
        curl, and the browser ``fetch`` API consistent.

        Per-row contract matches :meth:`SessionDB.delete_sessions`:

        * Unknown IDs are silently skipped (the response ``deleted`` count
          reflects what really happened, not the input length). This is
          deliberate — UI selection state can race against another tab's
          delete, and we'd rather succeed-on-the-rest than fail-the-whole-
          batch.
        * Children of every deleted parent are orphaned, not cascade-
          deleted.
        * Active and archived sessions ARE deleted when explicitly
          selected — unlike ``DELETE /api/sessions/empty``, the user
          hand-picked the rows so we trust the selection.
        * Like the other session-delete endpoints, this does NOT pass a
          ``sessions_dir`` through; on-disk transcript / request-dump
          cleanup runs at the CLI/agent layer on the next prune pass.

        The response carries the actual deleted count, so the dashboard
        can surface it in a toast. The IDs that were removed are not
        echoed back because the client already knows what it asked to
        delete (unknown IDs are silently skipped — see contract above)
        and can prune its in-memory list directly from the request.
        """
        # Enforce a hard cap so a runaway/typo'd selection can't lock the
        # DB writer for an extended window. The dashboard pages 20 rows
        # at a time; 500 covers a "select all on every page in a
        # reasonable scrollback" worst case without opening the door to
        # multi-thousand-row transactions.
        if len(body.ids) > 500:
            raise ctx.HTTPException(
                status_code=400,
                detail="ids must contain at most 500 entries",
            )
        db = ctx._open_session_db_for_profile(body.profile)
        try:
            deleted = db.delete_sessions(body.ids)
            return {"ok": True, "deleted": deleted}
        finally:
            db.close()

    @app.get("/api/sessions/empty/count")
    async def count_empty_sessions_endpoint(profile: Optional[str] = None):
        """Return the number of empty, ended, non-archived sessions.

        Drives the dashboard's "Delete empty (N)" button — when N is 0 the
        UI hides the affordance so users aren't presented with a button
        that does nothing. Cheap, single-COUNT query.
        """
        db = ctx._open_session_db_for_profile(profile)
        try:
            return {"count": db.count_empty_sessions()}
        finally:
            db.close()

    @app.delete("/api/sessions/empty")
    async def delete_empty_sessions_endpoint(profile: Optional[str] = None):
        """Delete every empty (``message_count == 0``), ended,
        non-archived session in a single transaction.

        Safety contract mirrors :meth:`SessionDB.delete_empty_sessions`:

        * Active sessions are skipped (``ended_at IS NULL``) so a live
          agent isn't yanked mid-handshake.
        * Archived sessions are skipped — the user explicitly chose to
          keep those rows.
        * Children of deleted parents are orphaned, not cascade-deleted.

        Like the single-session ``DELETE /api/sessions/{id}`` endpoint
        below, this doesn't pass a ``sessions_dir`` through — the on-disk
        transcript / request-dump cleanup is wired at the CLI/agent layer
        but the web server historically leaves file cleanup to the next
        prune-on-startup pass. Matching that pre-existing trade-off keeps
        the two delete endpoints' DB-vs-disk behaviour consistent.
        """
        db = ctx._open_session_db_for_profile(profile)
        try:
            deleted = db.delete_empty_sessions()
            return {"ok": True, "deleted": deleted}
        finally:
            db.close()

    @app.get("/api/sessions/stats")
    async def get_session_stats(profile: Optional[str] = None):
        """Session-store statistics for the Sessions page (mirrors `alice sessions stats`).

        Registered before ``/api/sessions/{session_id}`` so the literal ``stats``
        path isn't captured as a session id by the parameterized route.
        """
        db = ctx._open_session_db_for_profile(profile)
        try:
            total = db.session_count(include_archived=True)
            active_store = db.session_count(include_archived=False)
            archived = db.session_count(archived_only=True)
            messages = db.message_count()
            by_source: Dict[str, int] = {}
            try:
                for s in db.list_sessions_rich(limit=10000, include_archived=True):
                    src = str(s.get("source") or "cli")
                    by_source[src] = by_source.get(src, 0) + 1
            except Exception:
                pass
            return {
                "total": total,
                "active_store": active_store,
                "archived": archived,
                "messages": messages,
                "by_source": by_source,
            }
        finally:
            db.close()

    @app.get("/api/sessions/{session_id}")
    async def get_session_detail(session_id: str, profile: Optional[str] = None):
        db = ctx._open_session_db_for_profile(profile)
        try:
            sid = db.resolve_session_id(session_id)
            session = db.get_session(sid) if sid else None
            if not session:
                raise ctx.HTTPException(status_code=404, detail="Session not found")
            if profile:
                session["profile"] = ctx._cron_profile_home(profile)[0]
            return session
        finally:
            db.close()

    @app.get("/api/sessions/{session_id}/latest-descendant")
    async def get_session_latest_descendant(session_id: str):
        latest, path = ctx._session_latest_descendant(session_id)
        if not latest:
            raise ctx.HTTPException(status_code=404, detail="Session not found")
        return {
            "requested_session_id": path[0] if path else session_id,
            "session_id": latest,
            "path": path,
            "changed": bool(path and latest != path[0]),
        }

    @app.get("/api/sessions/{session_id}/reasoning")
    async def get_session_reasoning(
        session_id: str,
        ids: str = "",
        profile: Optional[str] = None,
    ):
        """Reasoning text for specific messages.

        The transcript payload omits reasoning (see ``_trim_transcript_message``);
        the desktop calls this when the user expands a Thinking block, asking only
        for the ids it is about to show. ``ids`` is a comma-separated list.
        """
        wanted = {int(part) for part in ids.split(",") if part.strip().isdigit()}
        db = ctx._open_session_db_for_profile(profile)
        try:
            sid = db.resolve_session_id(session_id)
            if not sid:
                raise ctx.HTTPException(status_code=404, detail="Session not found")
            sid = db.resolve_resume_session_id(sid)
            reasoning = db.get_reasoning(sid, wanted)
            return {"reasoning": {str(key): value for key, value in reasoning.items()}, "session_id": sid}
        finally:
            db.close()

    @app.get("/api/sessions/{session_id}/messages")
    async def get_session_messages(
        session_id: str,
        profile: Optional[str] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
        since_id: Optional[int] = None,
        full: bool = False,
        reasoning: bool = False,
    ):
        # ``limit``/``offset`` are opt-in pagination for large sessions. Without
        # them this returns the FULL history (back-compat: the TUI and exports
        # need every message). The desktop renderer only paints the transcript,
        # so a 2MB history fetched on every session switch dominated switch
        # latency (measured: 1.9–2.2MB per switch on a 983MB state.db); passing
        # ``limit`` collapses that to a few KB of recent messages.
        #
        # ``since_id`` is the delta cursor used by the desktop's 2s follow poll: it
        # returns only rows newer than the last one the window already has, so a
        # sibling process finishing a turn costs bytes, not the whole transcript.
        # ``full=true`` opts out of the compact field set.
        db = ctx._open_session_db_for_profile(profile)
        try:
            sid = db.resolve_session_id(session_id)
            if not sid:
                raise ctx.HTTPException(status_code=404, detail="Session not found")
            sid = db.resolve_resume_session_id(sid)
            messages = db.get_messages(sid)
            if since_id is not None:
                messages = [message for message in messages if (message.get("id") or 0) > since_id]
            if offset or limit:
                if offset:
                    start = max(0, offset)
                    end = start + limit if limit else None
                    messages = messages[start:end]
                else:
                    # No offset → ``limit`` means "the N most recent". The history
                    # is ascending, so the tail is what a session switch paints;
                    # taking the head would show the oldest messages instead.
                    messages = messages[-limit:] if limit else messages
            last_id = max((message.get("id") or 0) for message in messages) if messages else None
            if not full:
                messages = [ctx._trim_transcript_message(message, include_reasoning=reasoning) for message in messages]
            return {"session_id": sid, "messages": messages, "last_id": last_id}
        finally:
            db.close()

    @app.delete("/api/sessions/{session_id}")
    async def delete_session_endpoint(session_id: str, profile: Optional[str] = None):
        # ``profile`` deletes a session belonging to another (local) profile by
        # opening its state.db directly. Remote profiles never reach here — the
        # desktop routes their DELETE to the remote backend. Omit for current/default.
        db = ctx._open_session_db_for_profile(profile)
        try:
            # Resolve exact ids / unique prefixes like every other session endpoint
            # (detail, messages, rename, export all do). A session that no longer
            # exists is an idempotent success: DELETE's contract is "ensure it's
            # gone", and the desktop optimistically removes the row then RESTORES it
            # on any error — so a 404 on an already-absent row resurrected a ghost
            # row and surfaced "session not found". /goal + auto-compression churn
            # leaves transient empty rows (reaped by empty-session hygiene) that
            # race the sidebar snapshot, which is exactly when this fired. Mirrors
            # the bulk-delete endpoint, which already treats ghost ids as success.
            sid = db.resolve_session_id(session_id)
            if not sid:
                return {"ok": True, "already_absent": True}
            db.delete_session(sid)
            return {"ok": True}
        finally:
            db.close()

    @app.patch("/api/sessions/{session_id}")
    async def rename_session_endpoint(session_id: str, body: SessionRename):
        """Update a session: rename (or clear its title) and/or archive it.

        ``title`` renames (empty/null clears the title); ``archived`` soft-hides or
        restores the session. Either field may be omitted. ``profile`` targets
        another profile's session.
        """
        db = ctx._open_session_db_for_profile(body.profile)
        try:
            sid = db.resolve_session_id(session_id)
            if not sid:
                raise ctx.HTTPException(status_code=404, detail="Session not found")
            if body.title is None and body.archived is None:
                raise ctx.HTTPException(
                    status_code=400,
                    detail="Nothing to update; provide 'title' and/or 'archived'.",
                )
            if body.title is not None:
                try:
                    db.set_session_title(sid, body.title or "")
                except ValueError as e:
                    # Title too long, invalid characters, or already in use.
                    raise ctx.HTTPException(status_code=400, detail=str(e))
            if body.archived is not None:
                db.set_session_archived(sid, body.archived)
            result = {"ok": True, "title": db.get_session_title(sid) or ""}
            if body.archived is not None:
                result["archived"] = bool(body.archived)
            return result
        finally:
            db.close()

    @app.get("/api/sessions/{session_id}/export")
    async def export_session_endpoint(session_id: str, profile: Optional[str] = None):
        """Export a single session (metadata + messages) as JSON."""
        db = ctx._open_session_db_for_profile(profile)
        try:
            sid = db.resolve_session_id(session_id)
            if not sid:
                raise ctx.HTTPException(status_code=404, detail="Session not found")
            data = db.export_session(sid)
            if data is None:
                raise ctx.HTTPException(status_code=404, detail="Session not found")
            return data
        finally:
            db.close()

    @app.post("/api/sessions/prune")
    async def prune_sessions_endpoint(body: SessionPrune):
        """Delete ended sessions older than N days (mirrors `alice sessions prune`)."""
        if body.older_than_days < 1:
            raise ctx.HTTPException(status_code=400, detail="older_than_days must be >= 1")
        profile_home = ctx._cron_profile_home(body.profile)[1] if body.profile else ctx.get_alice_home()
        db = ctx._open_session_db_for_profile(body.profile)
        try:
            sessions_dir = profile_home / "sessions"
            removed = db.prune_sessions(
                older_than_days=body.older_than_days,
                source=(body.source or None),
                sessions_dir=sessions_dir if sessions_dir.exists() else None,
            )
            return {"ok": True, "removed": removed}
        finally:
            db.close()

    @app.get("/api/logs")
    async def get_logs(
        file: str = "agent",
        lines: int = 100,
        level: Optional[str] = None,
        component: Optional[str] = None,
        search: Optional[str] = None,
    ):
        from alice_cli.logs import _read_tail, LOG_FILES

        log_name = LOG_FILES.get(file)
        if not log_name:
            raise ctx.HTTPException(status_code=400, detail=f"Unknown log file: {file}")
        log_path = ctx.get_alice_home() / "logs" / log_name
        if not log_path.exists():
            return {"file": file, "lines": []}

        try:
            from alice_logging import COMPONENT_PREFIXES
        except ImportError:
            COMPONENT_PREFIXES = {}

        # Normalize "ALL" / "all" / empty → no filter. _matches_filters treats an
        # empty tuple as "must match a prefix" (startswith(()) is always False),
        # so passing () instead of None silently drops every line.
        min_level = level if level and level.upper() != "ALL" else None
        if component and component.lower() != "all":
            comp_prefixes = COMPONENT_PREFIXES.get(component)
            if comp_prefixes is None:
                raise ctx.HTTPException(
                    status_code=400,
                    detail=f"Unknown component: {component}. "
                           f"Available: {', '.join(sorted(COMPONENT_PREFIXES))}",
                )
        else:
            comp_prefixes = None

        has_filters = bool(min_level or comp_prefixes or search)
        result = _read_tail(
            log_path, min(lines, 500) if not search else 2000,
            has_filters=has_filters,
            min_level=min_level,
            component_prefixes=comp_prefixes,
        )
        # Post-filter by search term (case-insensitive substring match).
        # _read_tail doesn't support free-text search, so we filter here and
        # trim to the requested line count afterward.
        if search:
            needle = search.lower()
            result = [l for l in result if needle in l.lower()][-min(lines, 500):]
        return {"file": file, "lines": result}

    @app.get("/api/analytics/usage")
    async def get_usage_analytics(days: int = 30, profile: Optional[str] = None):
        from agent.insights import InsightsEngine

        db = ctx._open_session_db_for_profile(profile)
        try:
            cutoff = ctx.time.time() - (days * 86400)
            cur = db._conn.execute("""
                SELECT date(started_at, 'unixepoch') as day,
                       SUM(input_tokens) as input_tokens,
                       SUM(output_tokens) as output_tokens,
                       SUM(cache_read_tokens) as cache_read_tokens,
                       SUM(reasoning_tokens) as reasoning_tokens,
                       COALESCE(SUM(estimated_cost_usd), 0) as estimated_cost,
                       COALESCE(SUM(actual_cost_usd), 0) as actual_cost,
                       COUNT(*) as sessions,
                       SUM(COALESCE(api_call_count, 0)) as api_calls
                FROM sessions WHERE started_at > ?
                GROUP BY day ORDER BY day
            """, (cutoff,))
            daily = [dict(r) for r in cur.fetchall()]

            cur2 = db._conn.execute("""
                SELECT model,
                       SUM(input_tokens) as input_tokens,
                       SUM(output_tokens) as output_tokens,
                       COALESCE(SUM(estimated_cost_usd), 0) as estimated_cost,
                       COUNT(*) as sessions,
                       SUM(COALESCE(api_call_count, 0)) as api_calls
                FROM sessions WHERE started_at > ? AND model IS NOT NULL
                GROUP BY model ORDER BY SUM(input_tokens) + SUM(output_tokens) DESC
            """, (cutoff,))
            by_model = [dict(r) for r in cur2.fetchall()]

            cur3 = db._conn.execute("""
                SELECT SUM(input_tokens) as total_input,
                       SUM(output_tokens) as total_output,
                       SUM(cache_read_tokens) as total_cache_read,
                       SUM(reasoning_tokens) as total_reasoning,
                       COALESCE(SUM(estimated_cost_usd), 0) as total_estimated_cost,
                       COALESCE(SUM(actual_cost_usd), 0) as total_actual_cost,
                       COUNT(*) as total_sessions,
                       SUM(COALESCE(api_call_count, 0)) as total_api_calls
                FROM sessions WHERE started_at > ?
            """, (cutoff,))
            totals = dict(cur3.fetchone())
            insights_report = InsightsEngine(db).generate(days=days)
            skills = insights_report.get("skills", {
                "summary": {
                    "total_skill_loads": 0,
                    "total_skill_edits": 0,
                    "total_skill_actions": 0,
                    "distinct_skills_used": 0,
                },
                "top_skills": [],
            })

            return {
                "daily": daily,
                "by_model": by_model,
                "totals": totals,
                "period_days": days,
                "skills": skills,
            }
        finally:
            db.close()

    @app.get("/api/analytics/models")
    async def get_models_analytics(days: int = 30, profile: Optional[str] = None):
        """Rich per-model analytics for the Models dashboard page.

        Returns token/cost/session breakdown per model plus capability metadata
        from models.dev (context window, vision, tools, reasoning, etc.).
        """
        db = ctx._open_session_db_for_profile(profile)
        try:
            cutoff = ctx.time.time() - (days * 86400)

            cur = db._conn.execute("""
                SELECT model,
                       billing_provider,
                       SUM(input_tokens) as input_tokens,
                       SUM(output_tokens) as output_tokens,
                       SUM(cache_read_tokens) as cache_read_tokens,
                       SUM(reasoning_tokens) as reasoning_tokens,
                       COALESCE(SUM(estimated_cost_usd), 0) as estimated_cost,
                       COALESCE(SUM(actual_cost_usd), 0) as actual_cost,
                       COUNT(*) as sessions,
                       SUM(COALESCE(api_call_count, 0)) as api_calls,
                       SUM(tool_call_count) as tool_calls,
                       MAX(started_at) as last_used_at,
                       AVG(input_tokens + output_tokens) as avg_tokens_per_session
                FROM sessions WHERE started_at > ? AND model IS NOT NULL AND model != ''
                GROUP BY model, billing_provider
                ORDER BY SUM(input_tokens) + SUM(output_tokens) DESC
            """, (cutoff,))
            raw_rows = [dict(r) for r in cur.fetchall()]

            # Session rows can be created before the first billable provider call
            # finishes. If that early row records only the model name, and a later
            # row for the same model has real accounting + billing_provider, the
            # Models page used to show a duplicate "0 tokens / — API calls" card
            # next to the real provider card. Fold those session-only rows into
            # the single accounted provider row when the ownership is unambiguous.
            rows_by_model: Dict[str, List[Dict[str, Any]]] = {}
            for row in raw_rows:
                rows_by_model.setdefault(row.get("model") or "", []).append(row)

            rows: List[Dict[str, Any]] = []
            for model_rows in rows_by_model.values():
                provider_rows = [r for r in model_rows if r.get("billing_provider")]
                if len(provider_rows) == 1:
                    target = provider_rows[0]
                    for row in model_rows:
                        if row is target or row.get("billing_provider"):
                            continue
                        has_usage = any(
                            (row.get(key) or 0) != 0
                            for key in (
                                "input_tokens",
                                "output_tokens",
                                "cache_read_tokens",
                                "reasoning_tokens",
                                "estimated_cost",
                                "actual_cost",
                                "api_calls",
                                "tool_calls",
                            )
                        )
                        if has_usage:
                            continue
                        target["sessions"] = (target.get("sessions") or 0) + (row.get("sessions") or 0)
                        target["last_used_at"] = max(target.get("last_used_at") or 0, row.get("last_used_at") or 0)
                        total_tokens = (target.get("input_tokens") or 0) + (target.get("output_tokens") or 0)
                        sessions = target.get("sessions") or 0
                        target["avg_tokens_per_session"] = total_tokens / sessions if sessions else 0
                    rows.append(target)
                    rows.extend(
                        r for r in model_rows
                        if r is not target
                        and (r.get("billing_provider") or any(
                            (r.get(key) or 0) != 0
                            for key in (
                                "input_tokens",
                                "output_tokens",
                                "cache_read_tokens",
                                "reasoning_tokens",
                                "estimated_cost",
                                "actual_cost",
                                "api_calls",
                                "tool_calls",
                            )
                        ))
                    )
                else:
                    rows.extend(model_rows)

            rows.sort(
                key=lambda r: (r.get("input_tokens") or 0) + (r.get("output_tokens") or 0),
                reverse=True,
            )

            models = []
            for row in rows:
                provider = row.get("billing_provider") or ""
                model_name = row["model"]
                caps = {}
                try:
                    from agent.models_dev import get_model_capabilities
                    mc = get_model_capabilities(provider=provider, model=model_name)
                    if mc is not None:
                        caps = {
                            "supports_tools": mc.supports_tools,
                            "supports_vision": mc.supports_vision,
                            "supports_reasoning": mc.supports_reasoning,
                            "context_window": mc.context_window,
                            "max_output_tokens": mc.max_output_tokens,
                            "model_family": mc.model_family,
                        }
                except Exception:
                    pass

                models.append({
                    "model": model_name,
                    "provider": provider,
                    "input_tokens": row["input_tokens"],
                    "output_tokens": row["output_tokens"],
                    "cache_read_tokens": row["cache_read_tokens"],
                    "reasoning_tokens": row["reasoning_tokens"],
                    "estimated_cost": row["estimated_cost"],
                    "actual_cost": row["actual_cost"],
                    "sessions": row["sessions"],
                    "api_calls": row["api_calls"],
                    "tool_calls": row["tool_calls"],
                    "last_used_at": row["last_used_at"],
                    "avg_tokens_per_session": row["avg_tokens_per_session"],
                    "capabilities": caps,
                })

            totals_cur = db._conn.execute("""
                SELECT COUNT(DISTINCT model) as distinct_models,
                       SUM(input_tokens) as total_input,
                       SUM(output_tokens) as total_output,
                       SUM(cache_read_tokens) as total_cache_read,
                       SUM(reasoning_tokens) as total_reasoning,
                       COALESCE(SUM(estimated_cost_usd), 0) as total_estimated_cost,
                       COALESCE(SUM(actual_cost_usd), 0) as total_actual_cost,
                       COUNT(*) as total_sessions,
                       SUM(COALESCE(api_call_count, 0)) as total_api_calls
                FROM sessions WHERE started_at > ? AND model IS NOT NULL AND model != ''
            """, (cutoff,))
            totals = dict(totals_cur.fetchone())

            return {
                "models": models,
                "totals": totals,
                "period_days": days,
            }
        finally:
            db.close()
    _handlers = locals()
    globals().update({name: _handlers[name] for name in ('get_sessions', 'search_sessions', 'bulk_delete_sessions_endpoint', 'count_empty_sessions_endpoint', 'delete_empty_sessions_endpoint', 'get_session_stats', 'get_session_detail', 'get_session_latest_descendant', 'get_session_reasoning', 'get_session_messages', 'delete_session_endpoint', 'rename_session_endpoint', 'export_session_endpoint', 'prune_sessions_endpoint', 'get_logs', 'get_usage_analytics', 'get_models_analytics')})
