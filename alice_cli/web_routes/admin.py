"""Dashboard API routes: admin (extracted from web_server.py with injected ctx)."""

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
    @app.get("/api/media")
    async def get_media(path: str):
        """Return a gateway-local image file as a base64 data URL.

        Lets remote clients (the desktop app over the network, or the web dashboard
        in a browser) display images the agent wrote to *this* machine's filesystem
        — they can't read the gateway's local disk directly.

        Auth-gated by the session token like every other /api route. Restricted to
        an image-extension allowlist, a size cap, AND the gateway's own media roots
        (resolved, symlink-safe) so it can't be used to read arbitrary files.
        """
        try:
            target = ctx.Path(path).expanduser().resolve()
        except (OSError, RuntimeError):
            raise ctx.HTTPException(status_code=400, detail="Invalid path")

        if target.suffix.lower() not in ctx._MEDIA_CONTENT_TYPES:
            raise ctx.HTTPException(status_code=415, detail="Unsupported media type")

        roots = ctx._media_serve_roots()
        if not any(target == root or root in target.parents for root in roots):
            raise ctx.HTTPException(status_code=403, detail="Path outside media roots")

        if not target.is_file():
            raise ctx.HTTPException(status_code=404, detail="File not found")
        if target.stat().st_size > ctx._MEDIA_MAX_BYTES:
            raise ctx.HTTPException(status_code=413, detail="File too large")

        encoded = ctx.base64.b64encode(target.read_bytes()).decode("ascii")
        return {"data_url": f"data:{ctx._MEDIA_CONTENT_TYPES[target.suffix.lower()]};base64,{encoded}"}

    @app.get("/api/files")
    async def list_managed_files(request: Request, path: Optional[str] = None):
        policy, target, display_path = ctx._resolve_managed_path(path, request)
        if not target.exists():
            raise ctx.HTTPException(status_code=404, detail="Path not found")
        if not target.is_dir():
            raise ctx.HTTPException(status_code=400, detail="Path is not a directory")

        try:
            entries = [ctx._managed_file_entry(policy, child) for child in target.iterdir()]
        except PermissionError:
            raise ctx.HTTPException(status_code=403, detail="Directory is not readable")
        except OSError as exc:
            raise ctx.HTTPException(status_code=500, detail=f"Could not read directory: {exc}")

        entries.sort(key=lambda item: (not item["is_directory"], str(item["name"]).lower()))
        locked_root = policy.locked_root
        parent = None
        if target.parent != target and (locked_root is None or target != locked_root):
            parent = str(target.parent)
        return {
            "path": display_path,
            "parent": parent,
            "entries": entries,
            **ctx._managed_response_meta(policy),
        }

    @app.get("/api/files/read")
    async def read_managed_file(request: Request, path: str):
        policy, target, display_path = ctx._resolve_managed_path(path, request)
        if not target.exists():
            raise ctx.HTTPException(status_code=404, detail="File not found")
        if not target.is_file():
            raise ctx.HTTPException(status_code=400, detail="Path is not a file")

        try:
            size = target.stat().st_size
        except OSError as exc:
            raise ctx.HTTPException(status_code=500, detail=f"Could not stat file: {exc}")
        if size > ctx._MANAGED_FILE_MAX_BYTES:
            raise ctx.HTTPException(status_code=413, detail="File is too large")

        mime_type = ctx.mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        try:
            encoded = ctx.base64.b64encode(target.read_bytes()).decode("ascii")
        except PermissionError:
            raise ctx.HTTPException(status_code=403, detail="File is not readable")
        except OSError as exc:
            raise ctx.HTTPException(status_code=500, detail=f"Could not read file: {exc}")

        return {
            "name": target.name,
            "path": display_path,
            "size": size,
            "mime_type": mime_type,
            "data_url": f"data:{mime_type};base64,{encoded}",
            **ctx._managed_response_meta(policy),
        }

    @app.get("/api/files/download")
    async def download_managed_file(request: Request, path: str):
        """Stream a managed file as an attachment download.

        Remote clients (desktop app, browser dashboard) open agent-written files
        that live on *this* gateway's disk, not theirs. Auth-gated like every other
        managed-files route — ``auth_middleware`` additionally accepts the session
        token as a ``?token=`` query param here so a shell/browser-opened download
        (which can't set the session header) still authenticates. See ``/api/pty``
        for the same query-token precedent.
        """
        policy, target, _display_path = ctx._resolve_managed_path(path, request)
        if not target.exists():
            raise ctx.HTTPException(status_code=404, detail="File not found")
        if not target.is_file():
            raise ctx.HTTPException(status_code=400, detail="Path is not a file")

        try:
            size = target.stat().st_size
        except OSError as exc:
            raise ctx.HTTPException(status_code=500, detail=f"Could not stat file: {exc}")
        if size > ctx._MANAGED_FILE_MAX_BYTES:
            raise ctx.HTTPException(status_code=413, detail="File is too large")

        mime_type = ctx.mimetypes.guess_type(target.name)[0] or "application/octet-stream"

        return ctx.FileResponse(
            path=str(target),
            media_type=mime_type,
            filename=target.name,
            content_disposition_type="attachment",
        )

    @app.post("/api/files/upload")
    async def upload_managed_file(payload: ManagedFileUpload, request: Request):
        policy, target, display_path = ctx._resolve_managed_path(payload.path, request, for_write=True)
        if target.exists() and target.is_dir():
            raise ctx.HTTPException(status_code=409, detail="A directory already exists at that path")
        if target.exists() and not payload.overwrite:
            raise ctx.HTTPException(status_code=409, detail="File already exists")

        data, _mime_type = ctx._decode_data_url(payload.data_url)
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        except PermissionError:
            raise ctx.HTTPException(status_code=403, detail="File is not writable")
        except OSError as exc:
            raise ctx.HTTPException(status_code=500, detail=f"Could not write file: {exc}")

        return {
            "ok": True,
            "entry": ctx._managed_file_entry(policy, target),
            "path": display_path,
            **ctx._managed_response_meta(policy),
        }

    @app.post("/api/files/upload-stream")
    async def upload_managed_file_stream(
        request: Request,
        file: UploadFile = ctx.File(...),
        path: str = ctx.Form(...),
        overwrite: bool = ctx.Form(True),
    ):
        policy, target, display_path = ctx._resolve_managed_path(path, request, for_write=True)
        if target.exists() and target.is_dir():
            raise ctx.HTTPException(status_code=409, detail="A directory already exists at that path")
        if target.exists() and not overwrite:
            raise ctx.HTTPException(status_code=409, detail="File already exists")

        try:
            target.parent.mkdir(parents=True, exist_ok=True)
        except PermissionError:
            raise ctx.HTTPException(status_code=403, detail="File is not writable")
        except OSError as exc:
            raise ctx.HTTPException(status_code=500, detail=f"Could not create parent directory: {exc}")

        # Write to a sibling temp file first so a partial/aborted upload never
        # clobbers an existing file, then atomically rename into place.
        tmp_fd, tmp_name = ctx.tempfile.mkstemp(
            prefix=f".{target.name}.", suffix=".upload", dir=str(target.parent)
        )
        tmp_path = ctx.Path(tmp_name)
        total = 0
        renamed = False
        try:
            with ctx.os.fdopen(tmp_fd, "wb") as out:
                while True:
                    chunk = await file.read(ctx._UPLOAD_CHUNK_BYTES)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > ctx._MANAGED_FILE_MAX_BYTES:
                        raise ctx.HTTPException(status_code=413, detail="File is too large")
                    out.write(chunk)
            ctx.os.replace(tmp_path, target)
            renamed = True
        except ctx.HTTPException:
            raise
        except PermissionError:
            raise ctx.HTTPException(status_code=403, detail="File is not writable")
        except OSError as exc:
            raise ctx.HTTPException(status_code=500, detail=f"Could not write file: {exc}")
        finally:
            # Clean up the temp file on every non-success exit, including
            # BaseException paths the `except` clauses above don't catch — most
            # importantly asyncio.CancelledError when a browser aborts a large
            # upload mid-stream (the exact NS-501 scenario). os.replace clears
            # tmp_path on success, so only unlink when the rename didn't happen.
            if not renamed:
                tmp_path.unlink(missing_ok=True)
            await file.close()

        return {
            "ok": True,
            "entry": ctx._managed_file_entry(policy, target),
            "path": display_path,
            **ctx._managed_response_meta(policy),
        }

    @app.post("/api/files/mkdir")
    async def create_managed_directory(payload: ManagedDirectoryCreate, request: Request):
        policy, target, display_path = ctx._resolve_managed_path(payload.path, request, for_write=True)
        if target.exists() and not target.is_dir():
            raise ctx.HTTPException(status_code=409, detail="A file already exists at that path")

        try:
            target.mkdir(parents=True, exist_ok=True)
        except PermissionError:
            raise ctx.HTTPException(status_code=403, detail="Directory is not writable")
        except OSError as exc:
            raise ctx.HTTPException(status_code=500, detail=f"Could not create directory: {exc}")

        return {
            "ok": True,
            "entry": ctx._managed_file_entry(policy, target),
            "path": display_path,
            **ctx._managed_response_meta(policy),
        }

    @app.delete("/api/files")
    async def delete_managed_file(payload: ManagedFileDelete, request: Request):
        policy, target, display_path = ctx._resolve_managed_path(payload.path, request)
        if policy.locked_root is not None and target == policy.locked_root:
            raise ctx.HTTPException(status_code=400, detail="Cannot delete the managed files root")
        if target.parent == target:
            raise ctx.HTTPException(status_code=400, detail="Cannot delete the filesystem root")
        if not target.exists():
            raise ctx.HTTPException(status_code=404, detail="Path not found")

        try:
            if target.is_dir():
                if payload.recursive:
                    ctx.shutil.rmtree(target)
                else:
                    target.rmdir()
            else:
                target.unlink()
        except OSError as exc:
            status_code = 409 if target.is_dir() and not payload.recursive else 500
            raise ctx.HTTPException(status_code=status_code, detail=f"Could not delete path: {exc}")

        return {"ok": True, "path": display_path, **ctx._managed_response_meta(policy)}

    @app.get("/api/fs/list")
    async def fs_list(path: str):
        target = ctx._fs_path(path)
        try:
            entries = []
            with ctx.os.scandir(target) as scan:
                for entry in scan:
                    if entry.name in ctx._FS_READDIR_HIDDEN:
                        continue
                    entries.append({
                        "name": entry.name,
                        "path": str(target / entry.name),
                        "isDirectory": entry.is_dir(follow_symlinks=False),
                    })
            entries.sort(key=lambda item: (not item["isDirectory"], item["name"].lower(), item["name"]))
            return {"entries": entries}
        except FileNotFoundError:
            return {"entries": [], "error": "ENOENT"}
        except NotADirectoryError:
            return {"entries": [], "error": "ENOTDIR"}
        except PermissionError:
            return {"entries": [], "error": "EACCES"}
        except OSError as exc:
            return {"entries": [], "error": getattr(exc, "strerror", None) or "read-error"}

    @app.get("/api/fs/read-text")
    async def fs_read_text(path: str):
        target, st = ctx._fs_regular_file(ctx._fs_path(path))
        if st.st_size > ctx._FS_TEXT_SOURCE_MAX_BYTES:
            raise ctx.HTTPException(status_code=413, detail="File too large")
        bytes_to_read = min(st.st_size, ctx._FS_TEXT_PREVIEW_MAX_BYTES)
        try:
            with target.open("rb") as handle:
                data = handle.read(bytes_to_read)
        except PermissionError:
            raise ctx.HTTPException(status_code=403, detail="File is not readable")
        except OSError as exc:
            raise ctx.HTTPException(status_code=400, detail=str(exc) or "File read failed")
        return {
            "binary": ctx._fs_looks_binary(data[:4096]),
            "byteSize": st.st_size,
            "language": ctx._FS_PREVIEW_LANGUAGE_BY_EXT.get(target.suffix.lower(), "text"),
            "mimeType": ctx._fs_mime_type(target),
            "path": str(target),
            "text": data.decode("utf-8", errors="replace"),
            "truncated": st.st_size > ctx._FS_TEXT_PREVIEW_MAX_BYTES,
        }

    @app.post("/api/fs/write-text")
    async def fs_write_text(payload: FsWriteText):
        """Overwrite (or create) a UTF-8 text file for the in-app spot editor.

        Mirrors the local Electron ``alice:fs:writeText`` hardening: the path is
        resolved + validated by ``_fs_path``, the parent directory must already
        exist (we never build directory trees), only regular files may be replaced,
        and the payload is size-capped. The write is staged to a sibling temp file
        and ``os.replace``-d into place so a crash mid-write can't truncate the
        original. Stale-on-disk detection is the client's job (re-read before save),
        so both transports behave identically.
        """
        target = ctx._fs_path(payload.path)
        text = payload.content or ""
        if len(text.encode("utf-8")) > ctx._FS_TEXT_WRITE_MAX_BYTES:
            raise ctx.HTTPException(status_code=413, detail="Content too large")

        try:
            st: Optional[os.stat_result] = target.stat()
        except FileNotFoundError:
            st = None
        except PermissionError:
            raise ctx.HTTPException(status_code=403, detail="File is not writable")
        except OSError as exc:
            raise ctx.HTTPException(status_code=400, detail=str(exc) or "Invalid path")

        if st is not None and ctx.stat.S_ISDIR(st.st_mode):
            raise ctx.HTTPException(status_code=400, detail="Path points to a directory")
        if st is not None and not ctx.stat.S_ISREG(st.st_mode):
            raise ctx.HTTPException(status_code=400, detail="Only regular files can be written")
        if not target.parent.is_dir():
            raise ctx.HTTPException(status_code=400, detail="Parent directory does not exist")

        tmp = target.with_name(f".{target.name}.alice-tmp-{os.getpid()}")
        try:
            tmp.write_text(text, encoding="utf-8")
            os.replace(tmp, target)
        except PermissionError:
            tmp.unlink(missing_ok=True)
            raise ctx.HTTPException(status_code=403, detail="File is not writable")
        except OSError as exc:
            tmp.unlink(missing_ok=True)
            raise ctx.HTTPException(status_code=500, detail=f"Could not write file: {exc}")

        return {"ok": True, "path": str(target), "byteSize": len(text.encode("utf-8"))}

    @app.get("/api/fs/read-data-url")
    async def fs_read_data_url(path: str):
        target, st = ctx._fs_regular_file(ctx._fs_path(path))
        if st.st_size > ctx._FS_DATA_URL_MAX_BYTES:
            raise ctx.HTTPException(status_code=413, detail="File too large")
        try:
            encoded = ctx.base64.b64encode(target.read_bytes()).decode("ascii")
        except PermissionError:
            raise ctx.HTTPException(status_code=403, detail="File is not readable")
        except OSError as exc:
            raise ctx.HTTPException(status_code=400, detail=str(exc) or "File read failed")
        return {"dataUrl": f"data:{ctx._fs_mime_type(target)};base64,{encoded}"}

    @app.get("/api/fs/git-root")
    async def fs_git_root(path: str):
        target = ctx._fs_path(path)
        try:
            st = target.stat()
            start = target if ctx.stat.S_ISDIR(st.st_mode) else target.parent
        except OSError:
            start = target
        return {"root": ctx._fs_find_git_root(start)}

    @app.get("/api/fs/default-cwd")
    async def fs_default_cwd():
        cwd = ctx._fs_default_cwd()
        return {"cwd": cwd, "branch": ctx._fs_git_branch(cwd)}

    @app.get("/api/git/status")
    async def git_status_route(path: str):
        return await ctx._git_op(ctx._web_git.repo_status, ctx._git_path(path))

    @app.post("/api/git/askpass")
    async def git_askpass_route(request: Request) -> dict:
        """Long-poll endpoint for git credential prompts.

        The desktop's ``GIT_ASKPASS`` shim POSTs the prompt here. We hold the
        request open until either the renderer responds (via the paired
        ``/api/git/askpass/respond`` endpoint) or the 5-minute timeout fires.
        The shim is a generic Python script (no jsonrpc), so it talks to us
        over plain HTTP — that's the entire reason this endpoint exists.
        """
        try:
            body = await request.json()
        except Exception:
            return {"answer": ""}
        prompt = str(body.get("prompt", ""))
        rid = ctx.uuid.uuid4().hex[:8]
        loop = _asyncio.get_running_loop()
        future: _asyncio.Future[str] = loop.create_future()
        async with ctx._askpass_lock:
            ctx._askpass_pending[rid] = future
        # Best-effort broadcast to the renderer. The desktop listens for
        # `git.askpass.request` via the gateway event stream and opens a modal.
        try:
            from tui_gateway.server import _emit

            _emit("git.askpass.request", "*", {"prompt": prompt, "request_id": rid})
        except Exception:
            # If the gateway isn't running (CLI-only mode), the modal can't
            # be shown — return empty so git aborts cleanly.
            async with ctx._askpass_lock:
                ctx._askpass_pending.pop(rid, None)
            return {"answer": ""}
        try:
            answer = await _asyncio.wait_for(future, timeout=300)
        except _asyncio.TimeoutError:
            answer = ""
        finally:
            async with ctx._askpass_lock:
                ctx._askpass_pending.pop(rid, None)
        return {"answer": answer}

    @app.post("/api/git/askpass/respond")
    async def git_askpass_respond_route(request: Request) -> dict:
        """Pair endpoint — the renderer calls this to submit the user's answer.

        The request body is ``{"request_id": "...", "answer": "..."}``. We
        resolve the matching long-poll future; an empty ``answer`` means the
        user cancelled, which propagates to git as a no-credential-given
        error.
        """
        try:
            body = await request.json()
        except Exception:
            return {"status": "ok"}
        rid = str(body.get("request_id", ""))
        answer = str(body.get("answer", ""))
        async with ctx._askpass_lock:
            future = ctx._askpass_pending.get(rid)
        if future is None or future.done():
            return {"status": "ok"}
        future.get_loop().call_soon_threadsafe(future.set_result, answer)
        return {"status": "ok"}

    @app.get("/api/git/remote")
    async def git_remote_route(path: str):
        """Origin remote URL + provider + PR target — desktop statusbar indicator."""
        return await ctx._git_op(ctx._web_git.remote_info, ctx._git_path(path))

    @app.get("/api/git/worktrees")
    async def git_worktrees_route(path: str):
        return {"worktrees": await ctx._git_op(ctx._web_git.worktree_list, ctx._git_path(path))}

    @app.get("/api/git/branches")
    async def git_branches_route(path: str):
        return {"branches": await ctx._git_op(ctx._web_git.branch_list, ctx._git_path(path))}

    @app.get("/api/git/review/list")
    async def git_review_list_route(path: str, scope: str = "uncommitted", base: Optional[str] = None):
        return await ctx._git_op(ctx._web_git.review_list, ctx._git_path(path), scope, base)

    @app.get("/api/git/review/diff")
    async def git_review_diff_route(
        path: str, file: str, scope: str = "uncommitted", base: Optional[str] = None, staged: bool = False
    ):
        return {"diff": await ctx._git_op(ctx._web_git.review_diff, ctx._git_path(path), file, scope, base, staged)}

    @app.get("/api/git/file-diff")
    async def git_file_diff_route(path: str, file: str):
        return {"diff": await ctx._git_op(ctx._web_git.file_diff_vs_head, ctx._git_path(path), file)}

    @app.get("/api/git/review/commit-context")
    async def git_commit_context_route(path: str):
        return await ctx._git_op(ctx._web_git.review_commit_context, ctx._git_path(path))

    @app.get("/api/git/review/rev-parse")
    async def git_rev_parse_route(path: str, ref: Optional[str] = None):
        return {"sha": await ctx._git_op(ctx._web_git.review_rev_parse, ctx._git_path(path), ref)}

    @app.get("/api/git/review/ship-info")
    async def git_ship_info_route(path: str):
        return await ctx._git_op(ctx._web_git.review_ship_info, ctx._git_path(path))

    @app.post("/api/git/review/stage")
    async def git_stage_route(body: GitFileBody):
        return await ctx._git_op(ctx._web_git.review_stage, ctx._git_path(body.path), body.file)

    @app.post("/api/git/review/unstage")
    async def git_unstage_route(body: GitFileBody):
        return await ctx._git_op(ctx._web_git.review_unstage, ctx._git_path(body.path), body.file)

    @app.post("/api/git/review/revert")
    async def git_revert_route(body: GitFileBody):
        return await ctx._git_op(ctx._web_git.review_revert, ctx._git_path(body.path), body.file)

    @app.post("/api/git/review/commit")
    async def git_commit_route(body: GitCommitBody):
        return await ctx._git_op(ctx._web_git.review_commit, ctx._git_path(body.path), body.message, body.push)

    @app.post("/api/git/review/push")
    async def git_push_route(body: GitPathBody):
        return await ctx._git_op(ctx._web_git.review_push, ctx._git_path(body.path))

    @app.post("/api/git/review/create-pr")
    async def git_create_pr_route(body: GitPathBody):
        return await ctx._git_op(ctx._web_git.review_create_pr, ctx._git_path(body.path))

    @app.post("/api/git/worktree/add")
    async def git_worktree_add_route(body: GitWorktreeAddBody):
        options = {
            key: value
            for key, value in {
                "name": body.name,
                "branch": body.branch,
                "base": body.base,
                "existingBranch": body.existingBranch,
            }.items()
            if value
        }
        return await ctx._git_op(ctx._web_git.worktree_add, ctx._git_path(body.path), options)

    @app.post("/api/git/worktree/remove")
    async def git_worktree_remove_route(body: GitWorktreeRemoveBody):
        return await ctx._git_op(
            ctx._web_git.worktree_remove, ctx._git_path(body.path), ctx._git_path(body.worktreePath), body.force
        )

    @app.post("/api/git/branch/switch")
    async def git_branch_switch_route(body: GitBranchSwitchBody):
        return await ctx._git_op(ctx._web_git.branch_switch, ctx._git_path(body.path), body.branch)

    @app.get("/api/status")
    async def get_status(profile: Optional[str] = None):
        status_scope = None
        requested_profile = (profile or "").strip()
        # Plain /api/status stays the machine-level public liveness probe. The
        # dashboard adds ?profile= when its management switcher targets another
        # profile, so its gateway badge reflects the selected profile.
        #
        # Use the config-only (contextvar) scope, NOT _profile_scope: this handler
        # awaits the remote-health probe, and _profile_scope swaps process-global
        # skills-module attributes that a concurrent request would cross-restore
        # across that await. Status only resolves get_alice_home() at call time
        # (config/env/gateway state), which the task-local contextvar covers.
        if requested_profile and requested_profile.lower() != "current":
            status_scope = ctx._config_profile_scope(requested_profile)
            status_scope.__enter__()

        try:
            current_ver, latest_ver = ctx.check_config_version()
            # --- Gateway liveness detection ---
            # Try local PID check first (same-host).  If that fails and a remote
            # GATEWAY_HEALTH_URL is configured, probe the gateway over HTTP so the
            # dashboard works when the gateway runs in a separate container.
            gateway_pid = ctx.get_running_pid()
            gateway_running = gateway_pid is not None
            remote_health_body: dict | None = None

            if not gateway_running and ctx._GATEWAY_HEALTH_URL:
                loop = ctx.asyncio.get_running_loop()
                alive, remote_health_body = await loop.run_in_executor(
                    None, ctx._probe_gateway_health
                )
                if alive:
                    gateway_running = True
                    # PID from the remote container (display only — not locally valid)
                    if remote_health_body:
                        gateway_pid = remote_health_body.get("pid")

            gateway_state = None
            gateway_platforms: dict = {}
            gateway_exit_reason = None
            gateway_updated_at = None
            configured_gateway_platforms: set[str] | None = None
            try:
                from gateway.config import load_gateway_config

                gateway_config = load_gateway_config()
                configured_gateway_platforms = {
                    platform.value for platform in gateway_config.get_connected_platforms()
                }
            except Exception:
                configured_gateway_platforms = None

            # Prefer the detailed health endpoint response (has full state) when the
            # local runtime status file is absent or stale (cross-container).
            local_runtime = ctx.read_runtime_status()
            runtime = local_runtime
            if runtime is None and remote_health_body and remote_health_body.get("gateway_state"):
                runtime = remote_health_body
            # The runtime-status PID fallback validates liveness with a local
            # os.kill() probe, so it must only run against the LOCAL status file —
            # never the remote health body, whose PID belongs to another host and
            # is display-only. (Running os.kill on a remote PID is both wrong and
            # trips the test live-system guard.)
            if not gateway_running and local_runtime is not None:
                runtime_pid = ctx.get_runtime_status_running_pid(local_runtime)
                if runtime_pid is not None:
                    gateway_running = True
                    gateway_pid = runtime_pid

            if runtime:
                gateway_state = runtime.get("gateway_state")
                gateway_platforms = runtime.get("platforms") or {}
                if configured_gateway_platforms is not None:
                    gateway_platforms = {
                        key: value
                        for key, value in gateway_platforms.items()
                        if key in configured_gateway_platforms
                    }
                gateway_exit_reason = runtime.get("exit_reason")
                gateway_updated_at = runtime.get("updated_at")
                if not gateway_running:
                    gateway_state = gateway_state if gateway_state in {"stopped", "startup_failed"} else "stopped"
                    gateway_platforms = {}
                elif gateway_running and remote_health_body is not None:
                    # The health probe confirmed the gateway is alive, but the local
                    # runtime status file may be stale (cross-container).  Override
                    # stopped/None state so the dashboard shows the correct badge.
                    if gateway_state in {None, "stopped"}:
                        gateway_state = "running"

            # If there was no runtime info at all but the health probe confirmed alive,
            # ensure we still report the gateway as running (no shared volume scenario).
            if gateway_running and gateway_state is None and remote_health_body is not None:
                gateway_state = "running"

            active_sessions = 0
            try:
                from alice_state import SessionDB
                db = SessionDB()
                try:
                    sessions = db.list_sessions_rich(limit=50)
                    now = ctx.time.time()
                    active_sessions = sum(
                        1 for s in sessions
                        if s.get("ended_at") is None
                        and (now - s.get("last_active", s.get("started_at", 0))) < 300
                    )
                finally:
                    db.close()
            except Exception:
                pass

            # Busy/drainable readout (NAS lifecycle-safety gate).  active_agents is
            # the in-flight gateway-turn count the gateway now persists at every
            # turn boundary; gateway_busy/gateway_drainable are derived from it +
            # liveness via the single shared contract in gateway.status.  Liveness
            # keys off gateway_running (a live PID/health probe), NEVER
            # gateway_updated_at — a healthy idle gateway never advances that.
            active_agents = ctx.parse_active_agents((runtime or {}).get("active_agents", 0))
            gateway_busy = ctx.derive_gateway_busy(
                gateway_running=gateway_running,
                gateway_state=gateway_state,
                active_agents=active_agents,
            )
            gateway_drainable = ctx.derive_gateway_drainable(
                gateway_running=gateway_running,
                gateway_state=gateway_state,
            )
            # Resolved drain timeout (seconds) so NAS can size its poll deadline
            # without out-of-band knowledge.  Offload to a thread: on a cold
            # Windows install the first import of alice_cli.gateway blocks the
            # asyncio event loop for 15-30s (.pyc compilation + Defender scans),
            # exceeding the desktop handshake's 15s socket timeout.  After the
            # first call the module is in sys.modules and run_in_executor returns
            # in microseconds.
            restart_drain_timeout = await ctx.asyncio.get_running_loop().run_in_executor(
                None, ctx._resolve_restart_drain_timeout
            )

            # Dashboard auth gate (Phase 7): surface whether the gate is engaged
            # and which providers are registered so ``alice status`` and the
            # SPA's StatusPage can show "OAuth gate ON via Stuko" or
            # "loopback only — no auth gate" with no extra round trips.
            auth_required = bool(getattr(app.state, "auth_required", False))
            auth_providers: list[str] = []
            try:
                from alice_cli.dashboard_auth import list_providers as _list_providers
                auth_providers = [p.name for p in _list_providers()]
            except Exception:
                # Module not importable yet (early startup) — leave as [].
                pass

            # Always-public liveness + auth-gate shape. Safe for external uptime
            # probes (NAS's wildcard-subdomain liveness probe), the SPA's pre-login
            # bootstrap, and anyone who can curl the host — i.e. exactly the audience
            # ``PUBLIC_API_PATHS`` documents this endpoint as serving.
            status = {
                "version": ctx.__version__,
                "release_date": ctx.__release_date__,
                "config_version": current_ver,
                "latest_config_version": latest_ver,
                "can_update_alice": not ctx._dashboard_local_update_managed_externally(),
                "gateway_running": gateway_running,
                "gateway_state": gateway_state,
                "gateway_platforms": gateway_platforms,
                "gateway_exit_reason": gateway_exit_reason,
                "gateway_updated_at": gateway_updated_at,
                "active_agents": active_agents,
                "gateway_busy": gateway_busy,
                "gateway_drainable": gateway_drainable,
                "restart_drain_timeout": restart_drain_timeout,
                "active_sessions": active_sessions,
                "auth_required": auth_required,
                "auth_providers": auth_providers,
            }

            # Absolute host paths, the gateway PID, and the internal gateway health
            # URL are deployment recon a liveness probe never needs. ``/api/status``
            # is in ``PUBLIC_API_PATHS`` so it bypasses dashboard auth; on a
            # network-exposed (gated) bind that means *any* unauthenticated caller
            # reaches it, and leaking host metadata there contradicts the allowlist's
            # own contract ("version, gateway state, active session count, and the
            # dashboard auth-gate shape. No bodies, no session content, no secrets").
            # Surface this detail only on a loopback / ``--insecure`` bind, where the
            # dashboard is local-only and the caller is already inside the trust
            # envelope — the same loopback/gated split ``should_require_auth`` draws.
            if not auth_required:
                status.update({
                    "alice_home": str(ctx.get_alice_home()),
                    "config_path": str(ctx.get_config_path()),
                    "env_path": str(ctx.get_env_path()),
                    "gateway_pid": gateway_pid,
                    "gateway_health_url": ctx._GATEWAY_HEALTH_URL,
                })

            return status
        finally:
            if status_scope is not None:
                status_scope.__exit__(*ctx.sys.exc_info())

    @app.get("/api/system/stats")
    async def get_system_stats():
        """Host + process system stats for the System page.

        OS / Python / host identity from stdlib; CPU / memory / disk / uptime from
        psutil when available, with graceful degradation when it isn't.  Read-only
        and non-sensitive (no env values, no paths beyond the alice home root).
        """
        import platform as _platform

        info: Dict[str, Any] = {
            **ctx._display_system_platform(
                system=_platform.system(),
                release=_platform.release(),
                version=_platform.version(),
                platform_label=_platform.platform(),
            ),
            "arch": _platform.machine(),
            "hostname": _platform.node(),
            "python_version": _platform.python_version(),
            "python_impl": _platform.python_implementation(),
            "alice_version": ctx.__version__,
            "cpu_count": ctx.os.cpu_count(),
        }

        # psutil enriches the picture when present; everything below is optional.
        try:
            import psutil  # type: ignore

            vm = psutil.virtual_memory()
            info["memory"] = {
                "total": vm.total,
                "available": vm.available,
                "used": vm.used,
                "percent": vm.percent,
            }
            try:
                du = psutil.disk_usage(str(ctx.get_alice_home()))
                info["disk"] = {
                    "total": du.total,
                    "used": du.used,
                    "free": du.free,
                    "percent": du.percent,
                }
            except Exception:
                pass
            try:
                info["cpu_percent"] = psutil.cpu_percent(interval=0.1)
                la = getattr(psutil, "getloadavg", None)
                if la:
                    info["load_avg"] = list(la())
            except Exception:
                pass
            try:
                boot = psutil.boot_time()
                info["uptime_seconds"] = int(ctx.time.time() - boot)
            except Exception:
                pass
            try:
                proc = psutil.Process()
                info["process"] = {
                    "pid": proc.pid,
                    "rss": proc.memory_info().rss,
                    "create_time": int(proc.create_time()),
                    "num_threads": proc.num_threads(),
                }
            except Exception:
                pass
            info["psutil"] = True
        except Exception:
            info["psutil"] = False
            # stdlib-only fallbacks for load average + uptime where the kernel
            # exposes them.
            try:
                info["load_avg"] = list(ctx.os.getloadavg())
            except (OSError, AttributeError):
                pass

        return info

    @app.post("/api/gateway/restart")
    async def restart_gateway(profile: Optional[str] = None):
        """Kick off a ``alice gateway restart`` in the background."""
        try:
            proc, _reused = ctx._spawn_gateway_restart(profile)
        except ctx.HTTPException:
            raise
        except Exception as exc:
            ctx._log.exception("Failed to spawn gateway restart")
            raise ctx.HTTPException(status_code=500, detail=f"Failed to restart gateway: {exc}")
        return {
            "ok": True,
            "pid": proc.pid,
            "name": "gateway-restart",
        }

    @app.post("/api/gateway/drain")
    async def gateway_drain(request: Request):
        """Begin or cancel an external (NAS-driven) gateway drain.

        Authenticated by the non-interactive token-auth seam: the
        ``dashboard_auth/drain`` plugin registers this exact path as a token route
        and verifies the ``Authorization`` bearer secret. If that plugin isn't
        active (no ``ALICE_DASHBOARD_DRAIN_SECRET``), the route is NOT a token
        route, so on a gated bind the cookie gate handles it (a browser session can
        still drive it from the dashboard) and on a loopback bind the legacy
        session-token gate applies — either way it is never unauthenticated on a
        network-exposed bind.

        Body: ``{"action": "drain"}`` (begin) or ``{"action": "cancel"}`` (cancel).
        Begin writes the ``.drain_request.json`` marker the gateway's
        ``_drain_control_watcher`` observes (flip to ``draining`` + refuse new
        turns); cancel removes it (revert to ``running`` + re-accept). Idempotent
        on both sides. This endpoint only writes/removes the marker — the gateway
        process owns the actual state transition (there is no HTTP control channel
        into the running gateway; the marker IS the channel, decisions.md Q-B).

        The force-override (D6: "unless a user commands it") is NOT here — an
        immediate, drain-skipping action maps onto the existing
        ``POST /api/gateway/restart`` force path, which supersedes a drain.
        """
        from gateway.drain_control import (
            clear_drain_request,
            drain_requested,
            write_drain_request,
        )

        try:
            body = await request.json()
        except Exception:
            body = {}
        action = str((body or {}).get("action", "drain")).strip().lower()

        # Attribute the request to the verified token principal when present
        # (token-auth seam attaches it); fall back to a generic label otherwise.
        principal_obj = getattr(request.state, "token_principal", None)
        principal = getattr(principal_obj, "principal", None) or "dashboard"

        if action == "cancel":
            existed = clear_drain_request()
            ctx._log.info("Gateway drain CANCEL requested by %s (existed=%s)", principal, existed)
            return {"ok": True, "action": "cancel", "was_draining": existed}

        if action != "drain":
            raise ctx.HTTPException(
                status_code=400,
                detail=f"Unknown drain action {action!r}; expected 'drain' or 'cancel'",
            )

        payload = write_drain_request(
            principal=str(principal),
            suppress_notification=bool((body or {}).get("suppress_notification", False)),
        )
        ctx._log.info(
            "Gateway drain BEGIN requested by %s (suppress_notification=%s)",
            principal,
            payload["suppress_notification"],
        )
        return {
            "ok": True,
            "action": "drain",
            "requested_at": payload["requested_at"],
            # Echo so a caller polling /api/status knows the marker is now set;
            # the gateway watcher flips gateway_state -> draining within ~1s.
            "draining": drain_requested(),
            "suppress_notification": payload["suppress_notification"],
        }

    @app.get("/api/setup/status")
    async def api_setup_status(request: Request):
        """Readiness probe the desktop Setup Driver polls before/after the wizard.

        Returns the minimal tuple the renderer needs to decide whether to mount
        the first-run overlay: whether a usable provider+model pair exists and
        which terminal backend is configured.
        """
        cfg = ctx.load_config()
        model_cfg = cfg.get("model", {}) if isinstance(cfg.get("model"), dict) else {}
        # The model id lives under `model.default` in current configs (and under
        # `model.model` in older ones). Checking only the legacy key reported a
        # perfectly configured install as unconfigured, so the desktop mounted its
        # first-run "Welcome to Alice" wizard on every launch — behind a full-screen
        # backdrop blur that made the whole UI feel slow.
        model_name = str(model_cfg.get("default") or model_cfg.get("model") or "").strip()
        return {
            "configured": bool(model_cfg.get("provider") and model_name),
            "provider": model_cfg.get("provider"),
            "model": model_name or None,
            "terminal_backend": ctx.cfg_get(cfg, "terminal", "backend", default="local"),
        }

    @app.post("/api/setup/terminal-backend")
    async def api_setup_terminal_backend(request: Request):
        """Set the terminal execution backend (local/docker/.../wsl).

        Thin wrapper over the same ``terminal.backend`` config write
        ``alice setup terminal`` performs; per-backend defaults (docker_image,
        cwd) mirror ``alice_cli.setup.setup_terminal_backend``.
        """
        try:
            body = await request.json()
        except Exception:
            body = {}
        backend = str((body or {}).get("backend", "")).strip().lower()
        if backend not in ctx._SETUP_BACKENDS:
            raise ctx.HTTPException(status_code=400, detail=f"unknown backend {backend!r}")

        cfg = ctx.load_config()
        term = cfg.setdefault("terminal", {})
        term["backend"] = backend
        if backend == "local":
            from pathlib import Path as _P
            term.setdefault("cwd", str(_P.home()))
        elif backend == "docker":
            term.setdefault("docker_image", "nikolaik/python-nodejs:python3.11-nodejs20")
        elif backend == "singularity":
            term.setdefault("singularity_image", "docker://nikolaik/python-nodejs:python3.11-nodejs20")
        ctx.save_config(cfg)
        return {"terminal": term}

    @app.post("/api/setup/provider")
    async def api_setup_provider(request: Request):
        """Configure the AI provider during first-run wizard.

        Sets ``model.provider`` and ``model.model`` in config.yaml so the
        backend is ready for inference. OAuth providers (copilot-acp, xai-oauth,
        openai-codex) are stored as-is; the user completes the OAuth flow later
        via Settings → Providers.
        """
        ctx._require_token(request)
        try:
            body = await request.json()
        except Exception:
            body = {}
        provider_id = str((body or {}).get("provider", "")).strip()
        if not provider_id:
            raise ctx.HTTPException(status_code=400, detail="provider is required")

        cfg = ctx.load_config()
        model_cfg = cfg.setdefault("model", {})

        # Map wizard IDs to config provider values
        PROVIDER_MAP = {
            "omniroute": "custom",
            "copilot-acp": "copilot",
            "xai-oauth": "xai",
            "openai-codex": "openai",
        }
        config_provider = PROVIDER_MAP.get(provider_id, provider_id)

        model_cfg["provider"] = config_provider
        # Set a sensible default model if not already set
        if not model_cfg.get("model"):
            DEFAULT_MODELS = {
                "custom": "default",
                "copilot": "gpt-4o",
                "xai": "grok-3",
                "openai": "gpt-4o",
            }
            model_cfg["model"] = DEFAULT_MODELS.get(config_provider, "")
        ctx.save_config(cfg)
        return {"provider": config_provider, "model": model_cfg.get("model", "")}

    @app.post("/api/setup/omniroute/start")
    async def setup_omniroute_start() -> dict:
        """Start (or join) the free-gateway setup job. Returns immediately."""
        current = ctx._omniroute_snapshot()
        if current["state"] == "starting":
            return {**current, "configured": False}

        ctx._omniroute_update(
            state="starting",
            progress=1,
            message="Starting the free gateway…",
            error=None,
            base_url="",
            started_at=ctx.time.time(),
        )
        ctx.threading.Thread(target=ctx._omniroute_worker, name="omniroute-setup", daemon=True).start()

        snapshot = ctx._omniroute_snapshot()
        return {**snapshot, "configured": snapshot["state"] == "ready"}

    @app.get("/api/setup/free-endpoints")
    async def api_free_endpoints() -> list[dict]:
        """Keyless public endpoints the free-provider row can configure."""
        from alice_cli import free_endpoints

        return free_endpoints.list_endpoints()

    @app.post("/api/setup/free-endpoint")
    async def api_setup_free_endpoint(request: Request) -> dict:
        """Configure a free endpoint that needs only a URL (no install, no key).

        This is the desktop onboarding's "Free — no account needed" path: one tiny
        chat request proves the endpoint answers for anonymous callers, then the
        model config points at it. Nothing is downloaded and nothing is spawned.
        """
        from alice_cli import free_endpoints

        try:
            body = await request.json()
        except Exception:
            body = {}

        endpoint_id = str((body or {}).get("id") or "").strip() or None
        # Escape hatch for networks that block the probe (corporate proxies, DNS
        # filtering): the user can ask to configure the endpoint anyway. The chat
        # request that follows either works or fails with a real error, instead of
        # leaving them with no way to try at all.
        force = bool((body or {}).get("force"))

        try:
            endpoint = free_endpoints.get_endpoint(endpoint_id)
        except ValueError as exc:
            raise ctx.HTTPException(status_code=400, detail=str(exc)) from exc

        if force:
            written = free_endpoints.apply_config(endpoint)

            return {"configured": True, **written, "id": endpoint["id"], "label": endpoint["label"], "unverified": True}

        try:
            # A real request to the network — keep it off the event loop so the
            # gateway's websocket stays responsive while the probe runs. wait_for
            # bounds the whole call, not just each socket read.
            await ctx.asyncio.wait_for(
                ctx.asyncio.to_thread(free_endpoints.probe, endpoint),
                timeout=ctx._FREE_ENDPOINT_PROBE_TIMEOUT_S,
            )
        except ctx.asyncio.TimeoutError as exc:
            raise ctx.HTTPException(
                status_code=504,
                detail=(
                    f"{endpoint['label']} did not answer in {ctx._FREE_ENDPOINT_PROBE_TIMEOUT_S:.0f}s. "
                    "Try again, or pick a provider that uses your own key."
                ),
            ) from exc
        except RuntimeError as exc:
            raise ctx.HTTPException(status_code=502, detail=str(exc)) from exc

        written = free_endpoints.apply_config(endpoint)

        return {"configured": True, **written, "id": endpoint["id"], "label": endpoint["label"]}

    @app.get("/api/setup/omniroute/status")
    async def setup_omniroute_status() -> dict:
        """Progress of the setup job: {state, progress, message, error}."""
        snapshot = ctx._omniroute_snapshot()
        return {**snapshot, "configured": snapshot["state"] == "ready"}

    @app.get("/api/help/topics")
    def api_help_topics(request: Request) -> list[dict]:
        """Task-scoped help: all indexed tasks for the desktop Help panel."""
        ctx._require_token(request)
        from alice_cli.help_tasks import list_tasks

        return [
            {"id": t.id, "title": t.title, "description": t.description, "doc_url": t.doc_url}
            for t in list_tasks()
        ]

    @app.get("/api/help/task/{task_id}")
    def api_help_task(task_id: str, request: Request) -> dict:
        """Task-scoped help: markdown content for one task."""
        ctx._require_token(request)
        from alice_cli.help_tasks import get_task, task_markdown

        task = get_task(task_id)
        if task is None:
            raise ctx.HTTPException(status_code=404, detail=f"help task '{task_id}' not found")
        md = task_markdown(task)
        return {
            "id": task.id,
            "title": task.title,
            "description": task.description,
            "markdown": md or "",
            "doc_available": md is not None,
            "doc_url": task.doc_url,
        }

    @app.get("/api/providers/custom")
    async def api_providers_custom_list(request: Request) -> list[dict]:
        """DPR: all registered custom providers (config.providers + legacy list)."""
        ctx._require_token(request)
        from alice_cli.provider_registry import list_custom_providers

        return list_custom_providers()

    @app.post("/api/providers/custom")
    async def api_providers_custom_add(request: Request) -> dict:
        """DPR: register a custom provider from a JSON spec (see providers.d docs)."""
        ctx._require_token(request)
        from alice_cli.provider_registry import add_custom_provider, normalize_id

        try:
            body = await request.json()
        except Exception:
            raise ctx.HTTPException(status_code=400, detail="body must be JSON")
        if not isinstance(body, dict):
            raise ctx.HTTPException(status_code=400, detail="body must be a JSON object")

        # Handle _api_key_value: if the frontend detected an actual API key value
        # instead of an env var name, save it as the key_env value
        api_key_value = body.pop("_api_key_value", None)
        key_env_name = body.get("key_env") or body.get("api_key_env")
        if api_key_value and key_env_name:
            # Save the actual API key to the env file using the env var name
            from alice_cli.config import save_env_value
            try:
                save_env_value(key_env_name, api_key_value)
            except Exception:
                pass  # Non-fatal: provider will be created but key won't work until saved

        try:
            entry = add_custom_provider(body)
        except ValueError as exc:
            raise ctx.HTTPException(status_code=400, detail=str(exc)) from exc
        return {**entry, "id": normalize_id(str(entry["name"]))}

    @app.delete("/api/providers/custom/{provider_id}")
    async def api_providers_custom_delete(provider_id: str, request: Request) -> dict:
        """DPR: remove a custom provider (config + providers.d yaml)."""
        ctx._require_token(request)
        from alice_cli.provider_registry import remove_custom_provider

        if not remove_custom_provider(provider_id):
            raise ctx.HTTPException(status_code=404, detail=f"custom provider '{provider_id}' not found")
        return {"removed": True, "id": provider_id}

    @app.post("/api/providers/custom/{provider_id}/test")
    async def api_providers_custom_test(provider_id: str, request: Request) -> dict:
        """DPR: probe a custom provider endpoint (GET /models)."""
        ctx._require_token(request)
        from alice_cli.provider_registry import test_provider

        try:
            return test_provider(provider_id)
        except KeyError as exc:
            raise ctx.HTTPException(status_code=404, detail=str(exc)) from exc

    @app.post("/api/alice/update")
    async def update_alice():
        """Kick off ``alice update`` in the background."""
        if ctx._dashboard_local_update_managed_externally():
            message = (
                "Alice updates are managed outside this dashboard in "
                "containerized environments. The built-in local updater is "
                "disabled here."
            )
            ctx._record_completed_action("alice-update", message, exit_code=1)
            return {
                "ok": False,
                "pid": None,
                "name": "alice-update",
                "error": "dashboard_update_managed_externally",
                "message": message,
                "update_command": "managed outside dashboard",
            }

        install_method = ctx.detect_install_method(ctx.PROJECT_ROOT)
        if install_method == "docker":
            message = ctx.format_docker_update_message()
            ctx._record_completed_action("alice-update", message, exit_code=1)
            return {
                "ok": False,
                "pid": None,
                "name": "alice-update",
                "error": "docker_update_unsupported",
                "message": message,
                "update_command": ctx.recommended_update_command_for_method(install_method),
            }

        try:
            proc = ctx._spawn_alice_action(["update"], "alice-update")
        except Exception as exc:
            ctx._log.exception("Failed to spawn alice update")
            raise ctx.HTTPException(status_code=500, detail=f"Failed to start update: {exc}")
        return {
            "ok": True,
            "pid": proc.pid,
            "name": "alice-update",
        }

    @app.get("/api/alice/update/check")
    async def check_alice_update(force: bool = False):
        """Report whether a Alice update is available, without applying it.

        Powers the dashboard's "check before you update" flow: the System page
        shows the commit-behind count and asks the user to confirm before
        ``POST /api/alice/update`` actually runs ``alice update``.

        Returns:
            install_method: 'git' | 'pip' | 'docker' | 'nixos' | 'homebrew' | ...
            current_version: installed Alice version string
            behind: commits behind upstream (>=1), 0 if up to date,
                    -1 if behind by an unknown count (nix/pypi), or null if the
                    check could not run (offline, no remote, etc.)
            update_available: convenience bool (behind is non-zero and not null)
            can_apply: True when the dashboard's update button can apply it
                       in place (git/pip); False for docker/nix/homebrew where the
                       user must update out-of-band
            update_command: the recommended command for this install method
            message: human-readable guidance for non-applyable methods
            commits: for git/pip installs that are behind, a list of the commits
                     the local checkout is behind upstream by — each
                     {sha, summary, author, at}. Absent/empty otherwise. The
                     desktop's remote update overlay renders this as "what's
                     changed". Additive: existing consumers ignore it.
        """
        if ctx._dashboard_local_update_managed_externally():
            return {
                "install_method": "managed-runtime",
                "current_version": ctx.__version__,
                "behind": None,
                "update_available": False,
                "can_apply": False,
                "update_command": "managed outside dashboard",
                "message": (
                    "Alice updates are managed outside this dashboard in "
                    "containerized environments."
                ),
            }

        install_method = ctx.detect_install_method(ctx.PROJECT_ROOT)
        update_command = ctx.recommended_update_command_for_method(install_method)

        payload: Dict[str, Any] = {
            "install_method": install_method,
            "current_version": ctx.__version__,
            "behind": None,
            "update_available": False,
            "can_apply": install_method in ("git", "pip"),
            "update_command": update_command,
            "message": None,
        }

        if install_method == "docker":
            payload["message"] = ctx.format_docker_update_message()
            return payload

        # banner.check_for_updates() handles git / pypi / nix-revision paths and
        # caches the result for 6h. ``force`` busts the cache so the "Check now"
        # button reflects reality immediately.
        try:
            from alice_cli.banner import check_for_updates

            if force:
                try:
                    (ctx.get_alice_home() / ".update_check").unlink()
                except OSError:
                    pass

            behind = await ctx.asyncio.to_thread(check_for_updates)
        except Exception:
            ctx._log.exception("Update check failed")
            behind = None

        payload["behind"] = behind
        if behind is None:
            payload["message"] = "Couldn't reach the update source — try again later."
        elif behind == 0:
            payload["message"] = "You're on the latest version."
        else:
            payload["update_available"] = True
            # Enrich with the actual commits we're behind by, so the desktop's
            # remote update overlay can show "what's changed". git/pip only;
            # best-effort (empty list on any failure).
            if install_method in ("git", "pip"):
                payload["commits"] = await ctx.asyncio.to_thread(ctx._recent_upstream_commits)

        return payload

    @app.get("/api/actions/{name}/status")
    async def get_action_status(name: str, lines: int = 200):
        """Tail an action log and report whether the process is still running."""
        log_file_name = ctx._ACTION_LOG_FILES.get(name)
        if log_file_name is None:
            raise ctx.HTTPException(status_code=404, detail=f"Unknown action: {name}")

        log_path = ctx._ACTION_LOG_DIR / log_file_name
        tail = ctx._tail_lines(log_path, min(max(lines, 1), 2000))

        proc = ctx._ACTION_PROCS.get(name)
        if proc is None:
            result = ctx._ACTION_RESULTS.get(name)
            running = False
            exit_code = result.get("exit_code") if result else None
            pid = result.get("pid") if result else None
        else:
            exit_code = proc.poll()
            running = exit_code is None
            pid = proc.pid
            if exit_code is not None:
                try:
                    proc.wait(timeout=1)
                except Exception:
                    pass
                ctx._ACTION_RESULTS[name] = {"exit_code": exit_code, "pid": pid}
                ctx._ACTION_PROCS.pop(name, None)
                ctx._ACTION_COMMANDS.pop(name, None)

        return {
            "name": name,
            "running": running,
            "exit_code": exit_code,
            "pid": pid,
            "lines": tail,
        }

    @app.get("/api/memory/providers/{name}/config")
    async def get_memory_provider_config(name: str):
        provider = ctx.get_memory_provider(name)
        if provider is None:
            # Undeclared providers (e.g. builtin) have no config surface. Return an
            # empty schema so the generic panel simply renders nothing.
            return {"name": name, "label": name, "fields": []}
        return ctx._memory_provider_payload(provider)

    @app.put("/api/memory/providers/{name}/config")
    async def update_memory_provider_config(name: str, body: MemoryProviderConfigUpdate):
        provider = ctx.get_memory_provider(name)
        if provider is None:
            raise ctx.HTTPException(status_code=404, detail=f"Unknown memory provider: {name}")

        values = body.values or {}

        try:
            existing = ctx._read_memory_provider_file(provider)
            json_values: Dict[str, Any] = {}
            secrets: Dict[str, str] = {}

            for field in provider.fields:
                if field.is_secret:
                    submitted = (values.get(field.key) or "").strip()
                    if submitted and field.env_key:
                        secrets[field.env_key] = submitted
                    continue

                raw = (
                    values[field.key]
                    if field.key in values
                    else str(existing.get(field.key, field.default))
                )
                json_values[field.key] = ctx._coerce_field_value(field, raw)

            config = ctx.load_config()
            memory_config = config.get("memory")
            if not isinstance(memory_config, dict):
                memory_config = {}
                config["memory"] = memory_config
            memory_config["provider"] = provider.name
            ctx.save_config(config)

            path = ctx._memory_provider_config_path(provider)
            path.parent.mkdir(parents=True, exist_ok=True)
            existing.update(json_values)
            from utils import atomic_json_write

            atomic_json_write(path, existing, mode=0o600)

            for env_key, secret in secrets.items():
                ctx.save_env_value(env_key, secret)

            return {"ok": True}
        except ctx.HTTPException:
            raise
        except ValueError as exc:
            raise ctx.HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception:
            ctx._log.exception("PUT /api/memory/providers/%s/config failed", name)
            raise ctx.HTTPException(status_code=500, detail="Internal server error")

    @app.get("/api/config")
    async def get_config(profile: Optional[str] = None):
        with ctx._profile_scope(profile):
            config = ctx._normalize_config_for_web(ctx.load_config())
        # Strip internal keys that the frontend shouldn't see or send back
        return {k: v for k, v in config.items() if not k.startswith("_")}

    @app.get("/api/config/defaults")
    async def get_defaults():
        return ctx.DEFAULT_CONFIG

    @app.get("/api/config/schema")
    async def get_schema():
        return {"fields": ctx.CONFIG_SCHEMA, "category_order": ctx._CATEGORY_ORDER}

    @app.get("/api/model/info")
    def get_model_info(profile: Optional[str] = None):
        """Return resolved model metadata for the currently configured model.

        Calls the same context-length resolution chain the agent uses, so the
        frontend can display "Auto-detected: 200K" alongside the override field.
        Also returns model capabilities (vision, reasoning, tools) when available.
        """
        try:
            with ctx._profile_scope(profile):
                cfg = ctx.load_config()
            model_cfg = cfg.get("model", "")

            # Extract model name and provider from the config
            if isinstance(model_cfg, dict):
                model_name = model_cfg.get("default", model_cfg.get("name", ""))
                provider = model_cfg.get("provider", "")
                base_url = model_cfg.get("base_url", "")
                config_ctx = model_cfg.get("context_length")
            else:
                model_name = str(model_cfg) if model_cfg else ""
                provider = ""
                base_url = ""
                config_ctx = None

            if not model_name:
                return dict(ctx._EMPTY_MODEL_INFO, provider=provider)

            # Resolve auto-detected context length (pass config_ctx=None to get
            # purely auto-detected value, then separately report the override)
            try:
                from agent.model_metadata import get_model_context_length
                auto_ctx = get_model_context_length(
                    model=model_name,
                    base_url=base_url,
                    provider=provider,
                    config_context_length=None,  # ignore override — we want auto value
                )
            except Exception:
                auto_ctx = 0

            config_ctx_int = 0
            if isinstance(config_ctx, int) and config_ctx > 0:
                config_ctx_int = config_ctx

            # Effective is what the agent actually uses
            effective_ctx = config_ctx_int if config_ctx_int > 0 else auto_ctx

            # Try to get model capabilities from models.dev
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

            return {
                "model": model_name,
                "provider": provider,
                "auto_context_length": auto_ctx,
                "config_context_length": config_ctx_int,
                "effective_context_length": effective_ctx,
                "capabilities": caps,
            }
        except ctx.HTTPException:
            # Unknown/invalid profile must surface as 404, not degrade into a
            # 200 with empty model info (which would render as "no model set").
            raise
        except Exception:
            ctx._log.exception("GET /api/model/info failed")
            return dict(ctx._EMPTY_MODEL_INFO)

    @app.post("/api/model/add")
    def add_model_to_provider(body: ModelAddPayload):
        """Persist a model id under a user-defined provider.

        Mirrors the ``model.add`` JSON-RPC. Lets the GUI keep a provider usable
        when its ``/models`` endpoint advertises nothing (free plans that are
        app-only, partial catalogs, private deployments).
        """
        from alice_cli.inventory import add_provider_model

        try:
            with ctx._profile_scope(body.profile):
                return {"ok": True, **add_provider_model(body.provider, body.model)}
        except ValueError as exc:
            raise ctx.HTTPException(status_code=400, detail=str(exc))
        except ctx.HTTPException:
            raise
        except Exception as exc:  # noqa: BLE001
            ctx._log.exception("POST /api/model/add failed")
            raise ctx.HTTPException(status_code=500, detail=f"model.add failed: {exc}")

    @app.get("/api/model/options")
    def get_model_options(profile: Optional[str] = None, refresh: bool = False):
        """Return authenticated providers + their curated model lists.

        REST equivalent of the ``model.options`` JSON-RPC on tui_gateway, so the
        dashboard Models page can render the picker without a live chat session.
        The response shape matches ``model.options`` 1:1 so ``ModelPickerDialog``
        can share the same types.

        ``profile`` scopes the picker context (current model/provider, custom
        providers from config, per-profile .env auth state) so the Models page
        reads the SAME profile /api/model/set writes.

        ``refresh`` busts the per-provider model-id disk cache so every row
        re-fetches its live catalog — used by the picker's explicit "Refresh
        Models" control. Normal opens leave it false to stay on the 1h cache.
        """
        try:
            from alice_cli.inventory import build_models_payload, load_picker_context

            # include_unconfigured + picker_hints + canonical_order mirror the
            # tui_gateway `model.options` JSON-RPC handler exactly, so every GUI
            # surface fed by this endpoint (Settings → Model, the first-run
            # onboarding picker) sees the SAME full provider universe `alice model`
            # exposes — not just the authenticated subset. Unconfigured providers
            # come back as skeleton rows carrying `authenticated=False` +
            # `auth_type`/`key_env`/`warning` so the GUI can render a setup
            # affordance instead of hiding the provider entirely.
            with ctx._profile_scope(profile):
                return build_models_payload(
                    load_picker_context(),
                    include_unconfigured=True,
                    picker_hints=True,
                    canonical_order=True,
                    pricing=True,
                    capabilities=True,
                    refresh=bool(refresh),
                )
        except ctx.HTTPException:
            raise
        except Exception:
            ctx._log.exception("GET /api/model/options failed")
            raise ctx.HTTPException(status_code=500, detail="Failed to list model options")

    @app.get("/api/model/recommended-default")
    def get_recommended_default_model(provider: str = ""):
        """Return the recommended default model for a freshly-authenticated provider.

        Mirrors the model-curation `alice model` does so GUI onboarding lands on a
        sensible default instead of blindly taking the first curated entry.

        Response: {"provider": str, "model": str, "free_tier": None}
        `free_tier` is kept in the shape for older clients; no provider prices a
        tiered catalog today, so it is always null. `model` may be empty if
        nothing could be resolved (caller degrades gracefully).
        """
        slug = (provider or "").strip().lower()

        try:
            from alice_cli.inventory import build_models_payload, load_picker_context

            payload = build_models_payload(load_picker_context())
            for row in payload.get("providers", []):
                if str(row.get("slug", "")).lower() == slug:
                    models = row.get("models") or []
                    return {"provider": slug, "model": models[0] if models else "", "free_tier": None}
            return {"provider": slug, "model": "", "free_tier": None}
        except Exception:
            ctx._log.exception("GET /api/model/recommended-default failed")
            return {"provider": slug, "model": "", "free_tier": None}

    @app.get("/api/model/auxiliary")
    def get_auxiliary_models(profile: Optional[str] = None):
        """Return current auxiliary task assignments.

        Shape:
          {
            "tasks": [
              {"task": "vision", "provider": "auto", "model": "", "base_url": ""},
              ...
            ],
            "main": {"provider": "openrouter", "model": "anthropic/claude-opus-4.7"},
          }

        ``profile`` scopes the read — without it, the Models page would show
        the dashboard profile's auxiliary pins while /api/model/set wrote the
        selected profile's (read/write asymmetry).
        """
        try:
            with ctx._profile_scope(profile):
                cfg = ctx.load_config()
            aux_cfg = cfg.get("auxiliary", {})
            if not isinstance(aux_cfg, dict):
                aux_cfg = {}

            tasks = []
            for slot in ctx._AUX_TASK_SLOTS:
                slot_cfg = aux_cfg.get(slot, {}) if isinstance(aux_cfg.get(slot), dict) else {}
                tasks.append({
                    "task": slot,
                    "provider": str(slot_cfg.get("provider", "auto") or "auto"),
                    "model": str(slot_cfg.get("model", "") or ""),
                    "base_url": str(slot_cfg.get("base_url", "") or ""),
                })

            model_cfg = cfg.get("model", {})
            if isinstance(model_cfg, dict):
                main = {
                    "provider": str(model_cfg.get("provider", "") or ""),
                    "model": str(model_cfg.get("default", model_cfg.get("name", "")) or ""),
                }
            else:
                main = {"provider": "", "model": str(model_cfg) if model_cfg else ""}

            return {"tasks": tasks, "main": main}
        except ctx.HTTPException:
            raise
        except Exception:
            ctx._log.exception("GET /api/model/auxiliary failed")
            raise ctx.HTTPException(status_code=500, detail="Failed to read auxiliary config")

    @app.get("/api/model/moa")
    def get_moa_models(profile: Optional[str] = None):
        """Return the configured Mixture-of-Agents provider/model slots."""
        try:
            from alice_cli.moa_config import normalize_moa_config

            with ctx._profile_scope(profile):
                cfg = ctx.load_config()
                return normalize_moa_config(cfg.get("moa") if isinstance(cfg, dict) else {})
        except ctx.HTTPException:
            raise
        except Exception:
            ctx._log.exception("GET /api/model/moa failed")
            raise ctx.HTTPException(status_code=500, detail="Failed to read MoA config")

    @app.put("/api/model/moa")
    def set_moa_models(body: MoaConfigPayload, profile: Optional[str] = None):
        """Persist the Mixture-of-Agents provider/model slots."""
        try:
            from alice_cli.moa_config import normalize_moa_config

            with ctx._profile_scope(body.profile or profile):
                cfg = ctx.load_config()
                if body.presets:
                    raw = {
                        "default_preset": body.default_preset,
                        "active_preset": body.active_preset,
                        "presets": {
                            name: {
                                "reference_models": [slot.dict() for slot in preset.reference_models],
                                "aggregator": preset.aggregator.dict(),
                                "reference_temperature": preset.reference_temperature,
                                "aggregator_temperature": preset.aggregator_temperature,
                                "max_tokens": preset.max_tokens,
                                "enabled": preset.enabled,
                            }
                            for name, preset in body.presets.items()
                        },
                    }
                else:
                    raw = {
                        "reference_models": [slot.dict() for slot in body.reference_models],
                        "aggregator": body.aggregator.dict(),
                        "reference_temperature": body.reference_temperature,
                        "aggregator_temperature": body.aggregator_temperature,
                        "max_tokens": body.max_tokens,
                        "enabled": body.enabled,
                    }
                normalized = normalize_moa_config(raw)
                cfg["moa"] = normalized
                ctx.save_config(cfg)
                return {"ok": True, **normalized}
        except ctx.HTTPException:
            raise
        except Exception:
            ctx._log.exception("PUT /api/model/moa failed")
            raise ctx.HTTPException(status_code=500, detail="Failed to save MoA config")

    @app.post("/api/model/set")
    async def set_model_assignment(body: ModelAssignment, profile: Optional[str] = None):
        """Assign a model to the main slot or an auxiliary task slot.

        Writes to ``~/.alice/config.yaml`` — applies to **new** sessions only.
        The currently running chat PTY (if any) is not affected; use the
        ``/model`` slash command inside a chat to hot-swap that specific session.
        """
        scope = (body.scope or "").strip().lower()
        provider = (body.provider or "").strip()
        model = (body.model or "").strip()
        task = (body.task or "").strip().lower()
        base_url = (body.base_url or "").strip()
        api_key = (body.api_key or "").strip()

        if scope not in {"main", "auxiliary"}:
            raise ctx.HTTPException(status_code=400, detail="scope must be 'main' or 'auxiliary'")

        try:
            # Expensive-model warning runs BEFORE the profile scope is entered:
            # _profile_scope must never be held across an await (the RLock is
            # reentrant per-thread, so a second coroutine interleaving on the
            # event-loop thread could cross-restore the module globals).
            if model and not body.confirm_expensive_model:
                try:
                    from alice_cli.model_cost_guard import expensive_model_warning

                    # Pricing lookup can hit models.dev / a /models endpoint on a
                    # cache miss — keep it off the event loop.
                    warning = await ctx.asyncio.to_thread(
                        expensive_model_warning,
                        model,
                        provider=provider,
                        base_url=base_url,
                    )
                except Exception:
                    warning = None
                if warning is not None:
                    return {
                        "ok": False,
                        "scope": scope,
                        "provider": provider,
                        "model": model,
                        "confirm_required": True,
                        "confirm_message": warning.message,
                    }

            def _apply_assignment():
                with ctx._profile_scope(body.profile or profile):
                    return ctx._apply_model_assignment_sync(
                        scope, provider, model, task, base_url, api_key
                    )

            return await ctx.asyncio.to_thread(_apply_assignment)
        except ctx.HTTPException:
            raise
        except Exception:
            ctx._log.exception("POST /api/model/set failed")
            raise ctx.HTTPException(status_code=500, detail="Failed to save model assignment")

    @app.put("/api/config")
    async def update_config(body: ConfigUpdate, profile: Optional[str] = None):
        try:
            with ctx._profile_scope(body.profile or profile):
                # The dashboard form is schema-driven (see CONFIG_SCHEMA). Any root
                # key absent from the schema — most visibly ``custom_providers``, but
                # also ``agent.personalities``, ``terminal.lifetime_seconds``, etc. —
                # is not sent in the PUT body. A full-replace save would silently
                # drop those keys. Deep-merge incoming over what's on disk so the
                # frontend can only overwrite what it explicitly sends.
                existing = ctx.read_raw_config()
                incoming = ctx._denormalize_config_from_web(body.config)
                ctx.save_config(ctx._deep_merge(existing, incoming))
            return {"ok": True}
        except ctx.HTTPException:
            raise
        except Exception:
            ctx._log.exception("PUT /api/config failed")
            raise ctx.HTTPException(status_code=500, detail="Internal server error")

    @app.get("/api/env")
    async def get_env_vars(profile: Optional[str] = None):
        with ctx._profile_scope(profile):
            env_on_disk = ctx.load_env()
        channel_keys = ctx._channel_managed_env_keys()
        catalog_meta = ctx._catalog_provider_env_metadata()

        def _row(var_name: str, info: dict, *, custom: bool = False) -> dict:
            value = env_on_disk.get(var_name)
            cat_meta = catalog_meta.get(var_name) or {}
            # Hand OPTIONAL_ENV_VARS prose wins where present; the catalog fills any
            # gaps (description/url) and always supplies provider grouping hints.
            return {
                "is_set": bool(value),
                "redacted_value": ctx.redact_key(value) if value else None,
                "description": info.get("description") or cat_meta.get("description", ""),
                "url": info.get("url") if info.get("url") is not None else cat_meta.get("url"),
                "category": info.get("category") or cat_meta.get("category", ""),
                "is_password": info.get("password", cat_meta.get("is_password", False)),
                "tools": info.get("tools", []),
                "advanced": info.get("advanced", cat_meta.get("advanced", False)),
                # True when this var is a messaging-platform credential owned by a
                # Channels page card. The Keys/Env page uses this to hide it and
                # avoid duplicating the (richer) Channels configuration UI.
                "channel_managed": var_name in channel_keys,
                # Provider grouping hints derived from the unified provider catalog
                # so the desktop Keys tab groups by the SAME provider identity the
                # CLI `alice model` picker uses (not desktop-only prefix guesses).
                "provider": cat_meta.get("provider", ""),
                "provider_label": cat_meta.get("provider_label", ""),
                # True when this key exists in the user's .env but is NOT in any
                # catalog (OPTIONAL_ENV_VARS or the provider catalog) — an
                # arbitrary/custom env var the user added directly. Surfaced so the
                # Keys page can list (and let the user manage) them instead of
                # hiding everything it doesn't recognise.
                "custom": custom,
            }

        result = {}
        for var_name, info in ctx.OPTIONAL_ENV_VARS.items():
            result[var_name] = _row(var_name, info)
        # Synthesize rows for catalog provider env vars that have no hand entry in
        # OPTIONAL_ENV_VARS — these are the providers that were CLI-configurable but
        # invisible in the desktop app until now.
        for var_name in catalog_meta:
            if var_name not in result:
                result[var_name] = _row(var_name, {})
        # Surface arbitrary/custom keys the user set in .env that aren't in any
        # catalog. These are always "set" (they're on disk). Treated as secrets by
        # default (is_password=True → redacted, reveal-gated) since an unrecognised
        # key could hold anything. Channel-managed credentials are excluded — those
        # belong to the Channels page. This makes the "add a custom key" surface
        # round-trip: a key added there reappears here under its own section.
        for var_name in env_on_disk:
            if var_name in result or var_name in channel_keys:
                continue
            row = _row(var_name, {}, custom=True)
            row["category"] = "custom"
            row["is_password"] = True
            result[var_name] = row
        return result

    @app.put("/api/env")
    async def set_env_var(body: EnvVarUpdate, profile: Optional[str] = None):
        try:
            with ctx._profile_scope(body.profile or profile):
                ctx.save_env_value(body.key, body.value)
            return {"ok": True, "key": body.key}
        except ValueError as exc:
            # save_env_value raises ValueError for invalid names and for keys
            # on the denylist (LD_PRELOAD, PATH, PYTHONPATH, …). Surface the
            # message to the SPA so the user understands why the write was
            # refused instead of seeing an opaque 500.
            raise ctx.HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception:
            ctx._log.exception("PUT /api/env failed")
            raise ctx.HTTPException(status_code=500, detail="Internal server error")

    @app.post("/api/providers/validate")
    async def validate_provider_credential(body: EnvVarUpdate, request: Request):
        """Live-probe a provider credential before it's saved.

        Returns {ok, reachable, message}. ok=True means the provider accepted the
        key; ok=False + reachable=True means the key is bad (caller should block);
        reachable=False means the network probe couldn't run (caller may save with
        a warning rather than hard-blocking offline users).
        """
        ctx._require_token(request)
        import httpx

        key = (body.key or "").strip()
        value = (body.value or "").strip()
        if not value:
            return {"ok": False, "reachable": True, "message": "Enter a value first."}

        # Local / custom endpoint: validate connectivity, not auth — any HTTP
        # response (even 401) proves the endpoint is up. Also surface the model
        # ids the endpoint advertises (OpenAI ``/v1/models`` shape) so the GUI can
        # auto-pick a default without asking the user to type a model name.
        if key == "OPENAI_BASE_URL":
            url = value.rstrip("/") + "/models"
            # Send the optional API key so endpoints that require auth on
            # ``/v1/models`` (many hosted OpenAI-compatible servers) still enumerate
            # their models instead of returning an empty list behind a 401.
            api_key = (body.api_key or "").strip()
            headers = {"Authorization": f"Bearer {api_key}"} if api_key else None
            try:
                with httpx.Client(timeout=httpx.Timeout(8.0)) as client:
                    resp = client.get(url, headers=headers)
                return {"ok": True, "reachable": True, "message": "", "models": ctx._parse_model_ids(resp)}
            except Exception:
                return {"ok": False, "reachable": False, "message": f"Could not reach {url}."}

        probe = ctx._CREDENTIAL_PROBES.get(key)
        if not probe:
            # No probe for this provider — can't validate, don't block.
            return {"ok": True, "reachable": False, "message": ""}

        url, auth = probe
        headers = {"Accept": "application/json"}
        params = {}
        if auth == "bearer":
            headers["Authorization"] = f"Bearer {value}"
        else:
            params["key"] = value

        try:
            with httpx.Client(timeout=httpx.Timeout(10.0)) as client:
                resp = client.get(url, headers=headers, params=params)
        except Exception:
            return {"ok": False, "reachable": False, "message": "Could not reach the provider to verify the key."}

        if resp.status_code in (401, 403):
            return {"ok": False, "reachable": True, "message": "That API key was rejected. Double-check it and try again."}
        if resp.status_code == 429 or resp.is_success:
            # 429 = key is valid but rate-limited; success = valid.
            return {"ok": True, "reachable": True, "message": ""}
        return {"ok": False, "reachable": True, "message": f"Provider returned HTTP {resp.status_code} for this key."}

    @app.delete("/api/env")
    async def remove_env_var(body: EnvVarDelete, profile: Optional[str] = None):
        try:
            with ctx._profile_scope(body.profile or profile):
                removed = ctx.remove_env_value(body.key)
            if not removed:
                raise ctx.HTTPException(status_code=404, detail=f"{body.key} not found in .env")
            return {"ok": True, "key": body.key}
        except ctx.HTTPException:
            raise
        except ValueError as exc:
            # remove_env_value raises ValueError for invalid key names. Surface
            # the message to the SPA so the user understands why the delete was
            # refused instead of seeing an opaque 500. Mirrors PUT /api/env.
            raise ctx.HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception:
            ctx._log.exception("DELETE /api/env failed")
            raise ctx.HTTPException(status_code=500, detail="Internal server error")

    @app.post("/api/env/reveal")
    async def reveal_env_var(
        body: EnvVarReveal, request: Request, profile: Optional[str] = None
    ):
        """Return the real (unredacted) value of a single env var.

        Protected by:
        - Ephemeral session token (generated per server start, injected into SPA)
        - Rate limiting (max 5 reveals per 30s window)
        - Audit logging
        """
        # --- Token check ---
        ctx._require_token(request)

        # --- Rate limit ---
        now = ctx.time.time()
        cutoff = now - ctx._REVEAL_WINDOW_SECONDS
        ctx._reveal_timestamps[:] = [t for t in ctx._reveal_timestamps if t > cutoff]
        if len(ctx._reveal_timestamps) >= ctx._REVEAL_MAX_PER_WINDOW:
            raise ctx.HTTPException(status_code=429, detail="Too many reveal requests. Try again shortly.")
        ctx._reveal_timestamps.append(now)

        # --- Reveal ---
        with ctx._profile_scope(body.profile or profile):
            env_on_disk = ctx.load_env()
        value = env_on_disk.get(body.key)
        if value is None:
            raise ctx.HTTPException(status_code=404, detail=f"{body.key} not found in .env")

        ctx._log.info("env/reveal: %s", body.key)
        return {"key": body.key, "value": value}

    @app.post("/api/messaging/telegram/onboarding/start")
    async def start_telegram_onboarding(body: TelegramOnboardingStart):
        bot_name = (body.bot_name or "Alice Agent").strip() or "Alice Agent"
        payload = await ctx._telegram_onboarding_request(
            "POST",
            "/v1/telegram/pairings",
            body={"bot_name": bot_name},
        )

        pairing_id = str(payload.get("pairing_id") or "").strip()
        poll_token = str(payload.get("poll_token") or "").strip()
        expires_at = str(payload.get("expires_at") or "").strip()
        deep_link = str(payload.get("deep_link") or "").strip()
        qr_payload = str(payload.get("qr_payload") or deep_link).strip()
        suggested_username = str(payload.get("suggested_username") or "").strip()
        if not pairing_id or not poll_token or not expires_at or not deep_link:
            raise ctx.HTTPException(
                status_code=502,
                detail="Telegram setup service returned an incomplete response.",
            )

        with ctx._telegram_onboarding_lock:
            ctx._prune_telegram_onboarding_pairings()
            ctx._telegram_onboarding_pairings[pairing_id] = ctx._TelegramOnboardingPairing(
                poll_token=poll_token,
                expires_at=expires_at,
                expires_at_ts=ctx._parse_expiry_ts(expires_at),
            )

        return {
            "pairing_id": pairing_id,
            "suggested_username": suggested_username,
            "deep_link": deep_link,
            "qr_payload": qr_payload,
            "expires_at": expires_at,
        }

    @app.get("/api/messaging/telegram/onboarding/{pairing_id}")
    async def get_telegram_onboarding_status(pairing_id: str):
        with ctx._telegram_onboarding_lock:
            ctx._prune_telegram_onboarding_pairings()
            record = ctx._telegram_onboarding_pairings.get(pairing_id)
            if not record:
                raise ctx.HTTPException(
                    status_code=404,
                    detail="Telegram setup session was not found. Start a new setup.",
                )
            if record.bot_token:
                return {
                    "status": "ready",
                    "bot_username": record.bot_username,
                    "owner_user_id": record.owner_user_id,
                    "expires_at": record.expires_at,
                }
            poll_token = record.poll_token

        payload = await ctx._telegram_onboarding_request(
            "GET",
            f"/v1/telegram/pairings/{ctx.urllib.parse.quote(pairing_id, safe='')}",
            bearer_token=poll_token,
        )
        status = str(payload.get("status") or "").strip()
        if status == "waiting":
            with ctx._telegram_onboarding_lock:
                current = ctx._telegram_onboarding_pairings.get(pairing_id)
                expires_at = current.expires_at if current else ""
            return {"status": "waiting", "expires_at": expires_at}

        if status == "ready":
            bot_token = str(payload.get("token") or "").strip()
            bot_username = str(payload.get("bot_username") or "").strip()
            if not bot_token:
                raise ctx.HTTPException(
                    status_code=502,
                    detail="Telegram setup service returned an incomplete response.",
                )
            owner_user_id = ctx._normalize_telegram_user_id(payload.get("owner_user_id"))
            with ctx._telegram_onboarding_lock:
                record = ctx._telegram_onboarding_pairings.get(pairing_id)
                if not record:
                    raise ctx.HTTPException(
                        status_code=404,
                        detail="Telegram setup session was not found. Start a new setup.",
                    )
                record.bot_token = bot_token
                record.bot_username = bot_username or None
                record.owner_user_id = owner_user_id
                return {
                    "status": "ready",
                    "bot_username": record.bot_username,
                    "owner_user_id": record.owner_user_id,
                    "expires_at": record.expires_at,
                }

        if status in {"expired", "claimed"}:
            with ctx._telegram_onboarding_lock:
                ctx._telegram_onboarding_pairings.pop(pairing_id, None)
            raise ctx.HTTPException(
                status_code=410,
                detail=ctx._telegram_onboarding_error_message(
                    status,
                    "Telegram setup is no longer available. Start a new setup.",
                ),
            )

        raise ctx.HTTPException(
            status_code=502,
            detail="Telegram setup service returned an unknown status.",
        )

    @app.post("/api/messaging/telegram/onboarding/{pairing_id}/apply")
    async def apply_telegram_onboarding(
        pairing_id: str, body: TelegramOnboardingApply, profile: Optional[str] = None
    ):
        allowed_user_ids = []
        seen = set()
        for raw_id in body.allowed_user_ids:
            normalized = ctx._normalize_telegram_user_id(raw_id)
            if not normalized:
                raise ctx.HTTPException(
                    status_code=400,
                    detail="Allowed Telegram user IDs must be numeric.",
                )
            if normalized not in seen:
                seen.add(normalized)
                allowed_user_ids.append(normalized)
        if not allowed_user_ids:
            raise ctx.HTTPException(
                status_code=400,
                detail="Add at least one allowed Telegram user ID.",
            )

        with ctx._telegram_onboarding_lock:
            ctx._prune_telegram_onboarding_pairings()
            record = ctx._telegram_onboarding_pairings.get(pairing_id)
            if not record:
                raise ctx.HTTPException(
                    status_code=404,
                    detail="Telegram setup session was not found. Start a new setup.",
                )
            bot_token = record.bot_token
            bot_username = record.bot_username
            if not bot_token:
                raise ctx.HTTPException(
                    status_code=409,
                    detail="Telegram setup is not ready yet.",
                )

        effective_profile = body.profile or profile
        try:
            with ctx._profile_scope(effective_profile):
                ctx.save_env_value("TELEGRAM_BOT_TOKEN", bot_token)
                ctx.save_env_value("TELEGRAM_ALLOWED_USERS", ",".join(allowed_user_ids))
                ctx._write_platform_enabled("telegram", True)
        except ctx.HTTPException:
            raise
        except ValueError as exc:
            raise ctx.HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:
            ctx._log.exception("Telegram onboarding apply failed")
            raise ctx.HTTPException(
                status_code=500,
                detail="Failed to save Telegram setup.",
            ) from exc

        with ctx._telegram_onboarding_lock:
            ctx._telegram_onboarding_pairings.pop(pairing_id, None)

        restart_result = ctx._restart_gateway_after_telegram_onboarding(effective_profile)

        return {
            "ok": True,
            "platform": "telegram",
            "bot_username": bot_username,
            "needs_restart": not restart_result["restart_started"],
            **restart_result,
        }

    @app.delete("/api/messaging/telegram/onboarding/{pairing_id}")
    async def cancel_telegram_onboarding(pairing_id: str):
        with ctx._telegram_onboarding_lock:
            ctx._telegram_onboarding_pairings.pop(pairing_id, None)
        return {"ok": True}

    @app.get("/api/messaging/platforms")
    async def get_messaging_platforms(profile: Optional[str] = None):
        # Profile-scoped so the dashboard's global profile switcher shows the
        # TARGET profile's channel credentials/state, not the root install's.
        # Inside _profile_scope, load_env()/read_runtime_status()/get_running_pid()
        # all resolve against the requested profile's ALICE_HOME.
        with ctx._profile_scope(profile) as scoped_dir:
            env_on_disk = ctx.load_env()
            runtime = ctx.read_runtime_status()
            return {
                "env_path": str(ctx.get_env_path()),
                "gateway_start_command": ctx._gateway_display_command(profile, "start"),
                "platforms": [
                    ctx._messaging_platform_payload(
                        entry, env_on_disk, runtime, scoped=scoped_dir is not None
                    )
                    for entry in ctx._messaging_platform_catalog()
                ]
            }

    @app.put("/api/messaging/platforms/{platform_id}")
    async def update_messaging_platform(
        platform_id: str, body: MessagingPlatformUpdate, profile: Optional[str] = None
    ):
        entry = ctx._catalog_lookup(platform_id)
        if not entry:
            raise ctx.HTTPException(
                status_code=404, detail=f"Unknown messaging platform: {platform_id}"
            )

        allowed_env = set(entry["env_vars"])
        try:
            with ctx._profile_scope(body.profile or profile):
                for key in body.clear_env:
                    if key not in allowed_env:
                        raise ctx.HTTPException(
                            status_code=400,
                            detail=f"{key} is not configurable for {entry['name']}",
                        )
                    ctx.remove_env_value(key)

                for key, value in body.env.items():
                    if key not in allowed_env:
                        raise ctx.HTTPException(
                            status_code=400,
                            detail=f"{key} is not configurable for {entry['name']}",
                        )
                    trimmed = value.strip()
                    if trimmed:
                        ctx._validate_messaging_env_value(platform_id, key, trimmed)
                        ctx.save_env_value(key, trimmed)

                if body.enabled is not None:
                    ctx._write_platform_enabled(platform_id, body.enabled)

            return {"ok": True, "platform": platform_id}
        except ctx.HTTPException:
            raise
        except Exception:
            ctx._log.exception("PUT /api/messaging/platforms/%s failed", platform_id)
            raise ctx.HTTPException(status_code=500, detail="Internal server error")

    @app.post("/api/messaging/platforms/{platform_id}/test")
    async def test_messaging_platform(platform_id: str, profile: Optional[str] = None):
        entry = ctx._catalog_lookup(platform_id)
        if not entry:
            raise ctx.HTTPException(
                status_code=404, detail=f"Unknown messaging platform: {platform_id}"
            )

        with ctx._profile_scope(profile) as scoped_dir:
            env_on_disk = ctx.load_env()
            payload = ctx._messaging_platform_payload(
                entry, env_on_disk, ctx.read_runtime_status(), scoped=scoped_dir is not None
            )
        if not payload["enabled"]:
            message = f"{entry['name']} is disabled. Enable it, then restart the gateway."
            return {"ok": False, "state": payload["state"], "message": message}
        if not payload["configured"]:
            missing = [
                field["key"]
                for field in payload["env_vars"]
                if field["required"] and not field["is_set"]
            ]
            message = (
                f"Missing required setup: {', '.join(missing)}"
                if missing
                else "Platform setup is incomplete."
            )
            return {"ok": False, "state": payload["state"], "message": message}
        if not payload["gateway_running"]:
            return {
                "ok": False,
                "state": payload["state"],
                "message": "Gateway is not running. Restart the gateway to connect this platform.",
            }
        if payload["state"] == "connected":
            return {
                "ok": True,
                "state": payload["state"],
                "message": f"{entry['name']} is connected.",
            }
        if payload.get("error_message"):
            return {
                "ok": False,
                "state": payload["state"],
                "message": payload["error_message"],
            }
        return {
            "ok": False,
            "state": payload["state"],
            "message": "Setup looks complete, but the gateway has not reported a connection yet. Restart the gateway.",
        }

    @app.get("/api/providers/oauth")
    async def list_oauth_providers(profile: Optional[str] = None):
        """Enumerate every OAuth-capable LLM provider with current status.

        Response shape (per provider):
            id              stable identifier (used in DELETE path)
            name            human label
            flow            "pkce" | "device_code" | "external" | "loopback"
            cli_command     fallback CLI command for users to run manually
            disconnect_command  shell command that clears an external provider's
                                creds (run in the embedded terminal), else null
            docs_url        external docs/portal link for the "Learn more" link
            status:
              logged_in        bool — currently has usable creds
              source           short slug ("alice_pkce", "claude_code", ...)
              source_label     human-readable origin (file path, env var name)
              token_preview    last N chars of the token, never the full token
              expires_at       ISO timestamp string or null
              has_refresh_token bool

        Membership is derived from the unified provider_catalog() so this stays in
        sync with the `alice model` picker; _OAUTH_OVERRIDES supplies per-provider
        flow/status/cli metadata.
        """
        with ctx._profile_scope(profile):
            providers = []
            for p in ctx._build_oauth_catalog():
                status = ctx._resolve_provider_status(p["id"], p.get("status_fn"))
                disconnect_hint = ctx._oauth_provider_disconnect_hint(p, status)
                providers.append({
                    "id": p["id"],
                    "name": p["name"],
                    "flow": p["flow"],
                    "cli_command": p["cli_command"],
                    "docs_url": p["docs_url"],
                    "disconnect_hint": disconnect_hint,
                    "disconnect_command": ctx._oauth_provider_disconnect_command(p),
                    "disconnectable": disconnect_hint is None,
                    "status": status,
                })
            return {"providers": providers}

    @app.delete("/api/providers/oauth/{provider_id}")
    async def disconnect_oauth_provider(
        provider_id: str,
        request: Request,
        profile: Optional[str] = None,
    ):
        """Disconnect an OAuth provider. Token-protected (matches /env/reveal)."""
        ctx._require_token(request)

        with ctx._profile_scope(profile):
            catalog_by_id = {p["id"]: p for p in ctx._build_oauth_catalog()}
            provider = catalog_by_id.get(provider_id)
            if provider is None:
                raise ctx.HTTPException(
                    status_code=400,
                    detail=f"Unknown provider: {provider_id}. "
                           f"Available: {', '.join(sorted(catalog_by_id))}",
                )

            disconnect_hint = ctx._oauth_provider_disconnect_hint(provider, {})
            if disconnect_hint:
                raise ctx.HTTPException(
                    status_code=400,
                    detail=f"{provider['name']} cannot be disconnected automatically. {disconnect_hint}",
                )

            status = ctx._resolve_provider_status(provider_id, provider.get("status_fn"))
            disconnect_hint = ctx._oauth_provider_disconnect_hint(provider, status)
            if disconnect_hint:
                raise ctx.HTTPException(
                    status_code=400,
                    detail=f"{provider['name']} cannot be disconnected automatically. {disconnect_hint}",
                )

            # Anthropic clears only the Alice-managed PKCE file and auth-store entry.
            # The separate claude-code catalog row is external/read-only and rejected
            # above so we never pretend to remove ~/.claude/* credentials owned by the CLI.
            if provider_id == "anthropic":
                cleared = False
                try:
                    from agent.anthropic_adapter import _ALICE_OAUTH_FILE
                    if _ALICE_OAUTH_FILE.exists():
                        _ALICE_OAUTH_FILE.unlink()
                        cleared = True
                except Exception:
                    pass
                # Also clear the credential pool entry if present.
                try:
                    from alice_cli.auth import clear_provider_auth
                    cleared = clear_provider_auth("anthropic") or cleared
                except Exception:
                    pass
                ctx._log.info("oauth/disconnect: %s", provider_id)
                return {"ok": bool(cleared), "provider": provider_id}

            try:
                from alice_cli.auth import clear_provider_auth
                cleared = clear_provider_auth(provider_id)
                ctx._log.info("oauth/disconnect: %s (cleared=%s)", provider_id, cleared)
                return {"ok": bool(cleared), "provider": provider_id}
            except Exception as e:
                ctx._log.exception("disconnect %s failed", provider_id)
                raise ctx.HTTPException(status_code=500, detail=str(e))

    @app.post("/api/providers/oauth/{provider_id}/start")
    async def start_oauth_login(
        provider_id: str,
        request: Request,
        profile: Optional[str] = None,
    ):
        """Initiate an OAuth login flow. Token-protected."""
        ctx._require_token(request)
        ctx._gc_oauth_sessions()
        ctx._validate_oauth_profile(profile)
        valid = {p["id"] for p in ctx._OAUTH_PROVIDER_CATALOG}
        if provider_id not in valid:
            raise ctx.HTTPException(status_code=400, detail=f"Unknown provider {provider_id}")
        catalog_entry = next(p for p in ctx._OAUTH_PROVIDER_CATALOG if p["id"] == provider_id)
        if catalog_entry["flow"] == "external":
            raise ctx.HTTPException(
                status_code=400,
                detail=f"{provider_id} uses an external CLI; run `{catalog_entry['cli_command']}` manually",
            )
        try:
            # The pkce branch is gated on provider_id == "anthropic" because
            # `_start_anthropic_pkce()` is hardcoded to the Anthropic flow.
            # Routing any other future pkce-flagged provider through it would
            # silently launch the Anthropic OAuth flow (the bug fixed in this
            # start function and an explicit branch here.
            if catalog_entry["flow"] == "pkce" and provider_id == "anthropic":
                return ctx._start_anthropic_pkce(profile=profile)
            if catalog_entry["flow"] == "device_code":
                return await ctx._start_device_code_flow(provider_id, profile=profile)
            if catalog_entry["flow"] == "loopback" and provider_id == "xai-oauth":
                return await ctx.asyncio.get_running_loop().run_in_executor(
                    None, ctx._start_xai_loopback_flow, profile,
                )
        except ctx.HTTPException:
            raise
        except Exception as e:
            ctx._log.exception("oauth/start %s failed", provider_id)
            raise ctx.HTTPException(status_code=500, detail=str(e))
        raise ctx.HTTPException(status_code=400, detail="Unsupported flow")

    @app.post("/api/providers/oauth/{provider_id}/submit")
    async def submit_oauth_code(
        provider_id: str,
        body: OAuthSubmitBody,
        request: Request,
        profile: Optional[str] = None,
    ):
        """Submit the auth code for PKCE flows. Token-protected."""
        ctx._require_token(request)
        if provider_id == "anthropic":
            return await ctx.asyncio.get_running_loop().run_in_executor(
                None, ctx._submit_anthropic_pkce, body.session_id, body.code, profile,
            )
        raise ctx.HTTPException(status_code=400, detail=f"submit not supported for {provider_id}")

    @app.get("/api/providers/oauth/{provider_id}/poll/{session_id}")
    async def poll_oauth_session(
        provider_id: str,
        session_id: str,
        profile: Optional[str] = None,
    ):
        """Poll a session's status (no auth — read-only state).

        Shared by the device-code flows (OpenAI Codex, MiniMax) and the
        loopback flow (xAI Grok). Both surface progress through the same
        background-worker-updated ``status`` field, so a single poll endpoint
        serves them all.
        """
        with ctx._oauth_sessions_lock:
            sess = ctx._oauth_sessions.get(session_id)
        if not sess:
            raise ctx.HTTPException(status_code=404, detail="Session not found or expired")
        if sess["provider"] != provider_id:
            raise ctx.HTTPException(status_code=400, detail="Provider mismatch for session")
        return {
            "session_id": session_id,
            "status": sess["status"],
            "error_message": sess.get("error_message"),
            "expires_at": sess.get("expires_at"),
        }

    @app.delete("/api/providers/oauth/sessions/{session_id}")
    async def cancel_oauth_session(
        session_id: str,
        request: Request,
        profile: Optional[str] = None,
    ):
        """Cancel a pending OAuth session. Token-protected."""
        ctx._require_token(request)
        with ctx._oauth_sessions_lock:
            sess = ctx._oauth_sessions.pop(session_id, None)
        if sess is None:
            return {"ok": False, "message": "session not found"}
        # Loopback sessions own a bound 127.0.0.1 callback server. Without an
        # explicit shutdown the worker would keep that port held until
        # _xai_wait_for_callback times out (up to 5 min). Free it immediately so
        # an orphaned listener can't block a subsequent sign-in attempt.
        if sess.get("flow") == "loopback":
            # The worker is blocked in _xai_wait_for_callback, which polls
            # callback_result rather than the server state. Flag the result as
            # cancelled so that loop returns on its next tick instead of spinning
            # until the timeout — otherwise repeated cancel/retry piles up daemon
            # threads. (_cancelled() in the worker then short-circuits before any
            # persist.)
            result = sess.get("callback_result")
            if isinstance(result, dict):
                result["error"] = result.get("error") or "cancelled"
            server = sess.get("server")
            thread = sess.get("thread")
            try:
                if server is not None:
                    server.shutdown()
                    server.server_close()
            except Exception:
                pass
            try:
                if thread is not None:
                    thread.join(timeout=1.0)
            except Exception:
                pass
        return {"ok": True, "session_id": session_id}

    @app.get("/api/pairing")
    async def list_pairing():
        store = ctx._pairing_store()
        return {
            "pending": store.list_pending(),
            "approved": store.list_approved(),
        }

    @app.post("/api/pairing/approve")
    async def approve_pairing(body: PairingApprove):
        store = ctx._pairing_store()
        platform = (body.platform or "").lower().strip()
        code = (body.code or "").upper().strip()
        if not platform or not code:
            raise ctx.HTTPException(status_code=400, detail="platform and code are required")

        result = store.approve_code(platform, code)
        if result:
            return {"ok": True, "user": result}
        if store._is_locked_out(platform):
            raise ctx.HTTPException(
                status_code=429,
                detail=f"Platform '{platform}' is locked out after too many failed approvals.",
            )
        raise ctx.HTTPException(
            status_code=404,
            detail=f"Code '{code}' not found or expired for platform '{platform}'.",
        )

    @app.post("/api/pairing/revoke")
    async def revoke_pairing(body: PairingRevoke):
        store = ctx._pairing_store()
        platform = (body.platform or "").lower().strip()
        if not platform or not body.user_id:
            raise ctx.HTTPException(status_code=400, detail="platform and user_id are required")
        if store.revoke(platform, body.user_id):
            return {"ok": True}
        raise ctx.HTTPException(
            status_code=404,
            detail=f"User {body.user_id} not found in approved list for {platform}.",
        )

    @app.post("/api/pairing/clear-pending")
    async def clear_pending_pairing():
        store = ctx._pairing_store()
        count = store.clear_pending()
        return {"ok": True, "cleared": count}

    @app.get("/api/webhooks")
    async def list_webhooks():
        import alice_cli.webhook as wh

        base_url = wh._get_webhook_base_url()
        subs = wh._load_subscriptions()
        return {
            "enabled": wh._is_webhook_enabled(),
            "base_url": base_url,
            "subscriptions": [
                ctx._webhook_route_summary(name, route, base_url)
                for name, route in subs.items()
            ],
        }

    @app.post("/api/webhooks/enable")
    async def enable_webhooks():
        try:
            ctx._write_platform_enabled("webhook", True)
        except Exception as exc:
            ctx._log.exception("Failed to enable webhook platform from dashboard")
            raise ctx.HTTPException(
                status_code=500,
                detail="Failed to enable webhook platform.",
            ) from exc

        restart_result = ctx._restart_gateway_after_webhook_enable()
        return {
            "ok": True,
            "platform": "webhook",
            "enabled": True,
            "needs_restart": not restart_result["restart_started"],
            **restart_result,
        }

    @app.post("/api/webhooks")
    async def create_webhook(body: WebhookCreate):
        import re as _re
        import secrets as _secrets
        import time as _time
        import alice_cli.webhook as wh

        if not wh._is_webhook_enabled():
            raise ctx.HTTPException(
                status_code=400,
                detail="Webhook platform is not enabled. Enable it from the Webhooks page first.",
            )

        name = (body.name or "").strip().lower().replace(" ", "-")
        if not _re.match(r"^[a-z0-9][a-z0-9_-]*$", name):
            raise ctx.HTTPException(
                status_code=400,
                detail="Invalid name. Use lowercase alphanumeric with hyphens/underscores.",
            )

        if body.deliver_only and body.deliver == "log":
            raise ctx.HTTPException(
                status_code=400,
                detail="Direct delivery requires a real target (telegram, discord, …), not 'log'.",
            )

        secret = body.secret or _secrets.token_urlsafe(32)
        route: Dict[str, Any] = {
            "description": body.description or f"Dashboard-created subscription: {name}",
            "events": [e.strip() for e in body.events if e.strip()],
            "secret": secret,
            "prompt": body.prompt or "",
            "skills": [s.strip() for s in body.skills if s.strip()],
            "deliver": body.deliver or "log",
            "created_at": _time.strftime("%Y-%m-%dT%H:%M:%SZ", _time.gmtime()),
        }
        if body.deliver_only:
            route["deliver_only"] = True
        if body.deliver_chat_id:
            route["deliver_extra"] = {"chat_id": body.deliver_chat_id}

        subs = wh._load_subscriptions()
        subs[name] = route
        wh._save_subscriptions(subs)

        base_url = wh._get_webhook_base_url()
        summary = ctx._webhook_route_summary(name, route, base_url)
        # Surface the secret exactly once, on create.
        summary["secret"] = secret
        return summary

    @app.delete("/api/webhooks/{name}")
    async def delete_webhook(name: str):
        import alice_cli.webhook as wh

        key = (name or "").strip().lower()
        subs = wh._load_subscriptions()
        if key not in subs:
            raise ctx.HTTPException(status_code=404, detail=f"No subscription named '{key}'")
        del subs[key]
        wh._save_subscriptions(subs)
        return {"ok": True}

    @app.put("/api/webhooks/{name}/enabled")
    async def set_webhook_enabled(name: str, body: WebhookEnabledToggle):
        """Enable or disable a webhook route.

        Disabled routes stay in the subscriptions file (so they can be
        re-enabled) but the gateway rejects incoming events with 403.  The
        gateway hot-reloads the subscriptions file, so this takes effect on the
        next event without a restart.
        """
        import alice_cli.webhook as wh

        key = (name or "").strip().lower()
        subs = wh._load_subscriptions()
        if key not in subs:
            raise ctx.HTTPException(status_code=404, detail=f"No subscription named '{key}'")
        subs[key]["enabled"] = bool(body.enabled)
        wh._save_subscriptions(subs)
        return {"ok": True, "name": key, "enabled": bool(body.enabled)}

    @app.post("/api/gateway/start")
    async def start_gateway(profile: Optional[str] = None):
        try:
            proc = ctx._spawn_alice_action(ctx._gateway_subcommand(profile, "start"), "gateway-start")
        except ctx.HTTPException:
            raise
        except Exception as exc:
            ctx._log.exception("Failed to spawn gateway start")
            raise ctx.HTTPException(status_code=500, detail=f"Failed to start gateway: {exc}")
        return {"ok": True, "pid": proc.pid, "name": "gateway-start"}

    @app.post("/api/gateway/stop")
    async def stop_gateway(profile: Optional[str] = None):
        try:
            proc = ctx._spawn_alice_action(ctx._gateway_subcommand(profile, "stop"), "gateway-stop")
        except ctx.HTTPException:
            raise
        except Exception as exc:
            ctx._log.exception("Failed to spawn gateway stop")
            raise ctx.HTTPException(status_code=500, detail=f"Failed to stop gateway: {exc}")
        return {"ok": True, "pid": proc.pid, "name": "gateway-stop"}

    @app.get("/api/credentials/pool")
    async def list_credential_pool():
        from agent.credential_pool import load_pool
        from alice_cli.auth import read_credential_pool

        providers = []
        # read_credential_pool(None) lists every provider that has pooled entries;
        # load_pool() then gives us the rich PooledCredential objects per provider.
        raw_pool = read_credential_pool()
        for provider_id in sorted(raw_pool.keys()):
            try:
                pool = load_pool(provider_id)
            except Exception:
                ctx._log.exception("load_pool(%s) failed", provider_id)
                continue
            entries = pool.entries()
            if not entries:
                continue
            providers.append({
                "provider": provider_id,
                "entries": [
                    ctx._pool_entry_summary(e, i) for i, e in enumerate(entries, start=1)
                ],
            })
        return {"providers": providers}

    @app.post("/api/credentials/pool")
    async def add_credential_pool_entry(body: CredentialPoolAdd):
        import uuid as _uuid
        from agent.credential_pool import (
            load_pool,
            PooledCredential,
            AUTH_TYPE_API_KEY,
            SOURCE_MANUAL,
        )

        provider = (body.provider or "").strip().lower()
        api_key = (body.api_key or "").strip()
        if not provider or not api_key:
            raise ctx.HTTPException(status_code=400, detail="provider and api_key are required")

        try:
            pool = load_pool(provider)
            label = (body.label or "").strip() or f"key #{len(pool.entries()) + 1}"
            entry = PooledCredential(
                provider=provider,
                id=_uuid.uuid4().hex[:6],
                label=label,
                auth_type=AUTH_TYPE_API_KEY,
                priority=0,
                source=SOURCE_MANUAL,
                access_token=api_key,
            )
            pool.add_entry(entry)
        except Exception as exc:
            ctx._log.exception("POST /api/credentials/pool failed")
            raise ctx.HTTPException(status_code=400, detail=str(exc)) from exc
        return {"ok": True, "provider": provider, "count": len(pool.entries())}

    @app.delete("/api/credentials/pool/{provider}/{index}")
    async def remove_credential_pool_entry(provider: str, index: int):
        """Remove a pool entry.  ``index`` is 1-based (matches the list response)."""
        from agent.credential_pool import load_pool

        provider = (provider or "").strip().lower()
        try:
            pool = load_pool(provider)
            removed = pool.remove_index(index)
        except Exception as exc:
            ctx._log.exception("DELETE /api/credentials/pool failed")
            raise ctx.HTTPException(status_code=400, detail=str(exc)) from exc
        if removed is None:
            raise ctx.HTTPException(status_code=404, detail="No pool entry at that index")
        return {"ok": True, "provider": provider, "count": len(pool.entries())}

    @app.get("/api/memory")
    async def get_memory_status():
        from plugins.memory import discover_memory_providers

        cfg = ctx.load_config()
        active = ""
        mem = cfg.get("memory")
        if isinstance(mem, dict):
            active = str(mem.get("provider") or "")

        providers = []
        try:
            for name, description, configured in discover_memory_providers():
                providers.append({
                    "name": name,
                    "description": description,
                    "configured": bool(configured),
                })
        except Exception:
            ctx._log.exception("discover_memory_providers failed")

        # Built-in memory file sizes (so the UI can show what a reset would erase).
        mem_dir = ctx.get_alice_home() / "memories"
        files = {}
        for fname, key in (("MEMORY.md", "memory"), ("USER.md", "user")):
            path = mem_dir / fname
            files[key] = path.stat().st_size if path.exists() else 0

        return {
            "active": active,
            "providers": providers,
            "builtin_files": files,
        }

    @app.put("/api/memory/provider")
    async def set_memory_provider(body: MemoryProviderSelect):
        provider = (body.provider or "").strip()
        if provider.lower() in {"built-in", "builtin", "none"}:
            provider = ""

        if provider:
            from plugins.memory import discover_memory_providers

            valid = {name for name, _d, _c in discover_memory_providers()}
            if provider not in valid:
                raise ctx.HTTPException(
                    status_code=400,
                    detail=f"Unknown memory provider '{provider}'. Run `alice memory setup` to configure a new one.",
                )

        cfg = ctx.load_config()
        if not isinstance(cfg.get("memory"), dict):
            cfg["memory"] = {}
        cfg["memory"]["provider"] = provider
        ctx.save_config(cfg)
        return {"ok": True, "active": provider}

    @app.post("/api/memory/reset")
    async def reset_memory(body: MemoryReset):
        target = (body.target or "all").strip().lower()
        if target not in {"all", "memory", "user"}:
            raise ctx.HTTPException(status_code=400, detail="target must be all, memory, or user")

        mem_dir = ctx.get_alice_home() / "memories"
        deleted = []
        targets = []
        if target in {"all", "memory"}:
            targets.append("MEMORY.md")
        if target in {"all", "user"}:
            targets.append("USER.md")
        for fname in targets:
            path = mem_dir / fname
            if path.exists():
                try:
                    path.unlink()
                    deleted.append(fname)
                except OSError as exc:
                    raise ctx.HTTPException(status_code=500, detail=f"Could not delete {fname}: {exc}")
        return {"ok": True, "deleted": deleted}

    @app.post("/api/ops/doctor")
    async def run_doctor():
        try:
            proc = ctx._spawn_alice_action(["doctor"], "doctor")
        except Exception as exc:
            ctx._log.exception("Failed to spawn doctor")
            raise ctx.HTTPException(status_code=500, detail=f"Failed to run doctor: {exc}")
        return {"ok": True, "pid": proc.pid, "name": "doctor"}

    @app.post("/api/ops/security-audit")
    async def run_security_audit():
        try:
            proc = ctx._spawn_alice_action(["security", "audit"], "security-audit")
        except Exception as exc:
            ctx._log.exception("Failed to spawn security audit")
            raise ctx.HTTPException(status_code=500, detail=f"Failed to run security audit: {exc}")
        return {"ok": True, "pid": proc.pid, "name": "security-audit"}

    @app.post("/api/ops/backup")
    async def run_backup(body: BackupRequest):
        args = ["backup"]
        archive: Optional[Path] = None
        if body.output:
            args.append(body.output.strip())
        else:
            archive = ctx._new_dashboard_backup_path()
            try:
                archive.parent.mkdir(parents=True, exist_ok=True)
            except OSError as exc:
                raise ctx.HTTPException(
                    status_code=500,
                    detail=f"Could not create backup directory: {exc}",
                )
            args.append(str(archive))
        try:
            proc = ctx._spawn_alice_action(args, "backup")
        except Exception as exc:
            ctx._log.exception("Failed to spawn backup")
            raise ctx.HTTPException(status_code=500, detail=f"Failed to run backup: {exc}")
        response = {"ok": True, "pid": proc.pid, "name": "backup"}
        if archive is not None:
            response["archive"] = str(archive)
        return response

    @app.get("/api/ops/backup/download")
    async def download_dashboard_backup(archive: str):
        try:
            backup_dir = ctx._dashboard_backup_dir().expanduser().resolve(strict=False)
            target = ctx.Path(archive).expanduser().resolve(strict=True)
        except FileNotFoundError:
            raise ctx.HTTPException(status_code=404, detail="Backup not found")
        except (OSError, RuntimeError):
            raise ctx.HTTPException(status_code=400, detail="Invalid backup path")

        if not ctx._path_is_under(backup_dir, target):
            raise ctx.HTTPException(status_code=403, detail="Backup is outside the dashboard backup directory")
        if not target.is_file():
            raise ctx.HTTPException(status_code=404, detail="Backup not found")

        return ctx.FileResponse(
            path=str(target),
            media_type="application/zip",
            filename=target.name,
            content_disposition_type="attachment",
        )

    @app.post("/api/ops/import")
    async def run_import(body: ImportRequest):
        archive = (body.archive or "").strip()
        if not archive:
            raise ctx.HTTPException(status_code=400, detail="archive path is required")
        if not ctx.os.path.isfile(archive):
            raise ctx.HTTPException(status_code=404, detail=f"Archive not found: {archive}")
        args = ["import", archive]
        if body.force:
            args.append("--force")
        try:
            proc = ctx._spawn_alice_action(args, "import")
        except Exception as exc:
            ctx._log.exception("Failed to spawn import")
            raise ctx.HTTPException(status_code=500, detail=f"Failed to run import: {exc}")
        return {"ok": True, "pid": proc.pid, "name": "import"}

    @app.post("/api/ops/import-upload")
    async def run_import_upload(
        file: UploadFile = ctx.File(...),
        force: bool = ctx.Form(False),
    ):
        staging_dir = ctx._dashboard_backup_dir()
        try:
            staging_dir.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise ctx.HTTPException(
                status_code=500,
                detail=f"Could not create import staging directory: {exc}",
            )

        safe_name = ctx._safe_backup_upload_name(file.filename)
        stamp = ctx.datetime.now(ctx.timezone.utc).strftime("%Y%m%d-%H%M%S")
        target = staging_dir / f"dashboard-import-{stamp}-{ctx.secrets.token_hex(4)}-{safe_name}"
        tmp_fd, tmp_name = ctx.tempfile.mkstemp(
            prefix=f".{target.name}.",
            suffix=".upload",
            dir=str(staging_dir),
        )
        tmp_path = ctx.Path(tmp_name)
        total = 0
        renamed = False
        try:
            with ctx.os.fdopen(tmp_fd, "wb") as out:
                while True:
                    chunk = await file.read(ctx._UPLOAD_CHUNK_BYTES)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > ctx._MANAGED_FILE_MAX_BYTES:
                        raise ctx.HTTPException(status_code=413, detail="Archive is too large")
                    out.write(chunk)
            ctx.os.replace(tmp_path, target)
            renamed = True
        except ctx.HTTPException:
            raise
        except PermissionError:
            raise ctx.HTTPException(
                status_code=403,
                detail="Import staging directory is not writable",
            )
        except OSError as exc:
            raise ctx.HTTPException(
                status_code=500,
                detail=f"Could not write uploaded archive: {exc}",
            )
        finally:
            if not renamed:
                tmp_path.unlink(missing_ok=True)
            await file.close()

        if not ctx.zipfile.is_zipfile(target):
            target.unlink(missing_ok=True)
            raise ctx.HTTPException(
                status_code=400,
                detail="Uploaded archive is not a valid zip file",
            )

        args = ["import", str(target)]
        if force:
            args.append("--force")
        try:
            proc = ctx._spawn_alice_action(args, "import")
        except Exception as exc:
            ctx._log.exception("Failed to spawn import")
            raise ctx.HTTPException(status_code=500, detail=f"Failed to run import: {exc}")
        return {
            "ok": True,
            "pid": proc.pid,
            "name": "import",
            "archive": str(target),
            "uploaded_bytes": total,
        }

    @app.get("/api/ops/hooks")
    async def list_hooks():
        """List configured shell hooks from config.yaml with consent + health.

        Reports each hook's allowlist (consent) status and whether the script is
        currently executable, plus the set of valid hook events so the create
        form can offer them.
        """
        from alice_cli.config import load_config as _load_config
        from agent import shell_hooks

        try:
            from alice_cli.plugins import VALID_HOOKS
            valid_events = sorted(VALID_HOOKS)
        except Exception:
            valid_events = []

        specs = []
        try:
            specs = shell_hooks.iter_configured_hooks(_load_config())
        except Exception:
            ctx._log.exception("iter_configured_hooks failed")

        out = []
        for spec in specs:
            entry = None
            try:
                entry = shell_hooks.allowlist_entry_for(spec.event, spec.command)
            except Exception:
                pass
            executable = False
            try:
                executable = shell_hooks.script_is_executable(spec.command)
            except Exception:
                pass
            out.append({
                "event": spec.event,
                "matcher": spec.matcher,
                "command": spec.command,
                "timeout": spec.timeout,
                "allowed": entry is not None,
                "approved_at": (entry or {}).get("approved_at"),
                "executable": executable,
            })

        return {"hooks": out, "valid_events": valid_events}

    @app.post("/api/ops/hooks")
    async def create_hook(body: HookCreate):
        """Add a shell hook to config.yaml (and optionally approve it).

        Shell hooks run arbitrary commands, so this is a privileged action: it
        writes to the ``hooks:`` config block and, when ``approve`` is set, records
        consent in the allowlist so the hook actually fires.  Takes effect on the
        next session / gateway restart.
        """
        from agent import shell_hooks

        event = (body.event or "").strip()
        command = (body.command or "").strip()
        if not event or not command:
            raise ctx.HTTPException(status_code=400, detail="event and command are required")

        try:
            from alice_cli.plugins import VALID_HOOKS
            if event not in VALID_HOOKS:
                raise ctx.HTTPException(
                    status_code=400,
                    detail=f"Unknown event '{event}'. Valid: {', '.join(sorted(VALID_HOOKS))}",
                )
        except ctx.HTTPException:
            raise
        except Exception:
            pass

        cfg = ctx.load_config()
        hooks_cfg = cfg.get("hooks")
        if not isinstance(hooks_cfg, dict):
            hooks_cfg = {}
            cfg["hooks"] = hooks_cfg
        entries = hooks_cfg.get(event)
        if not isinstance(entries, list):
            entries = []
            hooks_cfg[event] = entries

        new_entry: Dict[str, Any] = {"command": command}
        if body.matcher:
            new_entry["matcher"] = body.matcher
        if body.timeout is not None:
            new_entry["timeout"] = int(body.timeout)
        entries.append(new_entry)
        ctx.save_config(cfg)

        approved = False
        if body.approve:
            try:
                shell_hooks._record_approval(event, command)
                approved = True
            except Exception:
                ctx._log.exception("hook consent record failed")

        return {"ok": True, "event": event, "command": command, "approved": approved}

    @app.delete("/api/ops/hooks")
    async def delete_hook(body: HookDelete):
        """Remove a hook from config.yaml and revoke its consent allowlist entry."""
        from agent import shell_hooks

        event = (body.event or "").strip()
        command = (body.command or "").strip()
        if not event or not command:
            raise ctx.HTTPException(status_code=400, detail="event and command are required")

        cfg = ctx.load_config()
        hooks_cfg = cfg.get("hooks")
        removed = False
        if isinstance(hooks_cfg, dict) and isinstance(hooks_cfg.get(event), list):
            before = len(hooks_cfg[event])
            hooks_cfg[event] = [
                e for e in hooks_cfg[event]
                if not (isinstance(e, dict) and e.get("command") == command)
            ]
            removed = len(hooks_cfg[event]) < before
            if not hooks_cfg[event]:
                del hooks_cfg[event]
            if not hooks_cfg:
                cfg.pop("hooks", None)
            ctx.save_config(cfg)

        # Revoke consent regardless so a re-add re-prompts.
        try:
            shell_hooks.revoke(command)
        except Exception:
            pass

        if not removed:
            raise ctx.HTTPException(status_code=404, detail="No matching hook found")
        return {"ok": True}

    @app.get("/api/ops/checkpoints")
    async def list_checkpoints():
        """List the /rollback shadow store checkpoints (read-only)."""
        # Checkpoints live under <alice_home>/checkpoints/.  Surface a count +
        # total size so the dashboard can show what a prune would reclaim; the
        # actual prune is a spawned action so confirmation/pruning logic stays
        # in one place (the CLI).
        cp_dir = ctx.get_alice_home() / "checkpoints"
        sessions = []
        total_bytes = 0
        if cp_dir.is_dir():
            for child in sorted(cp_dir.iterdir()):
                if not child.is_dir():
                    continue
                size = 0
                count = 0
                for f in child.rglob("*"):
                    if f.is_file():
                        try:
                            size += f.stat().st_size
                            count += 1
                        except OSError:
                            pass
                total_bytes += size
                sessions.append({
                    "session": child.name,
                    "files": count,
                    "bytes": size,
                })
        return {"sessions": sessions, "total_bytes": total_bytes}

    @app.post("/api/ops/checkpoints/prune")
    async def prune_checkpoints():
        try:
            proc = ctx._spawn_alice_action(["checkpoints", "prune"], "checkpoints-prune")
        except Exception as exc:
            ctx._log.exception("Failed to spawn checkpoints prune")
            raise ctx.HTTPException(status_code=500, detail=f"Failed to prune checkpoints: {exc}")
        return {"ok": True, "pid": proc.pid, "name": "checkpoints-prune"}

    @app.get("/api/config/raw")
    async def get_config_raw(profile: Optional[str] = None):
        """Raw config.yaml text plus its resolved path.

        ``path`` is resolved inside ``_profile_scope`` so the Config page header
        shows the file the switched profile actually reads/writes — /api/status's
        ``config_path`` is machine-global and always reports the dashboard
        process's own profile, which is wrong under the global profile switcher.
        """
        with ctx._profile_scope(profile):
            path = ctx.get_config_path()
        if not path.exists():
            return {"yaml": "", "path": str(path)}
        return {"yaml": path.read_text(encoding="utf-8"), "path": str(path)}

    @app.put("/api/config/raw")
    async def update_config_raw(body: RawConfigUpdate, profile: Optional[str] = None):
        try:
            parsed = ctx.yaml.safe_load(body.yaml_text)
            if not isinstance(parsed, dict):
                raise ctx.HTTPException(status_code=400, detail="YAML must be a mapping")
            with ctx._profile_scope(body.profile or profile):
                ctx.save_config(parsed)
            return {"ok": True}
        except ctx.yaml.YAMLError as e:
            raise ctx.HTTPException(status_code=400, detail=f"Invalid YAML: {e}")

    @app.websocket("/api/browser/stream")
    async def browser_stream_ws(ws: WebSocket) -> None:
        """Proxy the agent-browser screencast to the desktop's browser panel.

        The upstream WebSocket is loopback and unauthenticated; exposing it directly
        would let any local process attach. This endpoint reuses the dashboard's
        ``_SESSION_TOKEN`` auth and peer/host guards instead, and is read-only: the
        upstream stream carries status/tabs/JPEG frames, not commands.
        """
        if not ctx._ws_auth_ok(ws):
            await ws.close(code=4401)
            return
        if not ctx._ws_request_is_allowed(ws):
            await ws.close(code=4403)
            return

        try:
            from tools.browser_surface import surface_status

            upstream = str(surface_status().get("stream_ws") or "").strip()
        except Exception:
            upstream = ""
        if not upstream:
            await ws.close(code=4404)
            return

        import websockets

        await ws.accept()
        pump = None
        try:
            async with websockets.connect(upstream, max_size=None, open_timeout=10) as src:

                async def _pump_upstream() -> None:
                    async for message in src:
                        if isinstance(message, (bytes, bytearray)):
                            await ws.send_bytes(bytes(message))
                        else:
                            await ws.send_text(str(message))

                    # The upstream screencast ends on its own (agent-browser restarts
                    # it after some navigations). Closing the downstream is what tells
                    # the panel to reconnect; leaving it open left a socket that never
                    # spoke again and a pane stuck on the last frame.
                    try:
                        await ws.close(code=1000)
                    except Exception:
                        pass

                pump = ctx.asyncio.create_task(_pump_upstream())
                try:
                    while True:
                        event = await ws.receive()
                        if event.get("type") == "websocket.disconnect":
                            break
                        # Output-only stream: ignore any client frames.
                except ctx.WebSocketDisconnect:
                    pass
                finally:
                    pump.cancel()
        except Exception as exc:  # noqa: BLE001 — best effort proxy
            ctx._log.debug("browser stream proxy ended: %s", exc)
        finally:
            if pump is not None:
                try:
                    await pump
                except BaseException:
                    pass
            try:
                await ws.close()
            except Exception:
                pass

    @app.websocket("/api/pub")
    async def pub_ws(ws: WebSocket) -> None:
        if not ctx._DASHBOARD_EMBEDDED_CHAT_ENABLED:
            await ws.close(code=4403)
            return

        if not ctx._ws_auth_ok(ws):
            await ws.close(code=4401)
            return

        if not ctx._ws_request_is_allowed(ws):
            await ws.close(code=4403)
            return

        channel = ctx._channel_or_close_code(ws)
        if not channel:
            await ws.close(code=4400)
            return

        await ws.accept()

        try:
            while True:
                await ctx._broadcast_event(ws.app, channel, await ws.receive_text())
        except ctx.WebSocketDisconnect:
            pass

    @app.get("/api/dashboard/themes")
    async def get_dashboard_themes():
        """Return available themes and the currently active one.

        Built-in entries ship name/label/description only (the frontend owns
        their full definitions in `web/src/themes/presets.ts`).  User themes
        from `~/.alice/dashboard-themes/*.yaml` ship with their full
        normalised definition under `definition`, so the client can apply
        them without a stub.
        """
        config = ctx.load_config()
        active = ctx.cfg_get(config, "dashboard", "theme", default="default")
        user_themes = ctx._discover_user_themes()
        seen = set()
        themes = []
        for t in ctx._BUILTIN_DASHBOARD_THEMES:
            seen.add(t["name"])
            themes.append(t)
        for t in user_themes:
            if t["name"] in seen:
                continue
            themes.append({
                "name": t["name"],
                "label": t["label"],
                "description": t["description"],
                "definition": t,
            })
            seen.add(t["name"])
        return {"themes": themes, "active": active}

    @app.put("/api/dashboard/theme")
    async def set_dashboard_theme(body: ThemeSetBody):
        """Set the active dashboard theme (persists to config.yaml)."""
        config = ctx.load_config()
        if "dashboard" not in config:
            config["dashboard"] = {}
        config["dashboard"]["theme"] = body.name
        ctx.save_config(config)
        return {"ok": True, "theme": body.name}

    @app.get("/api/dashboard/font")
    async def get_dashboard_font():
        """Return the active font override (``"theme"`` = use the theme's font)."""
        config = ctx.load_config()
        font = ctx.cfg_get(config, "dashboard", "font", default=ctx._FONT_DEFAULT_ID)
        if font not in ctx._FONT_CHOICES:
            font = ctx._FONT_DEFAULT_ID
        return {"font": font}

    @app.put("/api/dashboard/font")
    async def set_dashboard_font(body: FontSetBody):
        """Set the dashboard font override (persists to config.yaml).

        Accepts any id in the curated catalog, or ``"theme"`` to clear the
        override and fall back to the active theme's own font. Unknown ids are
        coerced to ``"theme"`` rather than 400'd so a stale client can't wedge
        the picker.
        """
        font = body.font if body.font in ctx._FONT_CHOICES else ctx._FONT_DEFAULT_ID
        config = ctx.load_config()
        if "dashboard" not in config:
            config["dashboard"] = {}
        config["dashboard"]["font"] = font
        ctx.save_config(config)
        return {"ok": True, "font": font}

    @app.get("/api/dashboard/plugins")
    async def get_dashboard_plugins():
        """Return discovered dashboard plugins (excludes user-hidden ones)."""
        plugins = ctx._get_dashboard_plugins()
        # Read user's hidden plugins list from config.
        config = ctx.load_config()
        hidden: list = ctx.cfg_get(config, "dashboard", "hidden_plugins", default=[]) or []
        # Strip internal fields before sending to frontend and filter out hidden.
        return [
            {k: v for k, v in p.items() if not k.startswith("_")}
            for p in plugins
            if p["name"] not in hidden
        ]

    @app.get("/api/dashboard/plugins/rescan")
    async def rescan_dashboard_plugins():
        """Force re-scan of dashboard plugins."""
        plugins = ctx._get_dashboard_plugins(force_rescan=True)
        return {"ok": True, "count": len(plugins)}

    @app.get("/api/dashboard/plugins/hub")
    async def get_plugins_hub(request: Request):
        """Unified agent plugins + dashboard extension metadata (session protected)."""
        ctx._require_token(request)
        try:
            return ctx._merged_plugins_hub()
        except Exception as exc:
            ctx._log.warning("plugins/hub failed: %s", exc)
            raise ctx.HTTPException(status_code=500, detail="Failed to build plugins hub.") from exc

    @app.post("/api/dashboard/agent-plugins/install")
    async def post_agent_plugin_install(request: Request, body: _AgentPluginInstallBody):
        ctx._require_token(request)
        from alice_cli.plugins_cmd import dashboard_install_plugin

        result = dashboard_install_plugin(
            body.identifier.strip(),
            force=body.force,
            enable=body.enable,
        )
        if not result.get("ok"):
            raise ctx.HTTPException(
                status_code=400,
                detail=result.get("error") or "Install failed.",
            )
        ctx._get_dashboard_plugins(force_rescan=True)
        # Strip internal paths from the response
        result.pop("after_install_path", None)
        return result

    @app.post("/api/dashboard/agent-plugins/{name:path}/enable")
    async def post_agent_plugin_enable(request: Request, name: str):
        ctx._require_token(request)
        name = ctx._validate_plugin_name(name)
        from alice_cli.plugins_cmd import dashboard_set_agent_plugin_enabled

        result = dashboard_set_agent_plugin_enabled(name, enabled=True)
        if not result.get("ok"):
            raise ctx.HTTPException(status_code=400, detail=result.get("error") or "Enable failed.")
        return result

    @app.post("/api/dashboard/agent-plugins/{name:path}/disable")
    async def post_agent_plugin_disable(request: Request, name: str):
        ctx._require_token(request)
        name = ctx._validate_plugin_name(name)
        from alice_cli.plugins_cmd import dashboard_set_agent_plugin_enabled

        result = dashboard_set_agent_plugin_enabled(name, enabled=False)
        if not result.get("ok"):
            raise ctx.HTTPException(status_code=400, detail=result.get("error") or "Disable failed.")
        return result

    @app.post("/api/dashboard/agent-plugins/{name:path}/update")
    async def post_agent_plugin_update(request: Request, name: str):
        ctx._require_token(request)
        name = ctx._validate_plugin_name(name)
        from alice_cli.plugins_cmd import dashboard_update_user_plugin

        result = dashboard_update_user_plugin(name)
        if not result.get("ok"):
            raise ctx.HTTPException(status_code=400, detail=result.get("error") or "Update failed.")
        ctx._get_dashboard_plugins(force_rescan=True)
        return result

    @app.delete("/api/dashboard/agent-plugins/{name:path}")
    async def delete_agent_plugin(request: Request, name: str):
        ctx._require_token(request)
        name = ctx._validate_plugin_name(name)
        from alice_cli.plugins_cmd import dashboard_remove_user_plugin

        result = dashboard_remove_user_plugin(name)
        if not result.get("ok"):
            raise ctx.HTTPException(status_code=400, detail=result.get("error") or "Remove failed.")
        ctx._get_dashboard_plugins(force_rescan=True)
        return result

    @app.put("/api/dashboard/plugin-providers")
    async def put_plugin_providers(request: Request, body: _PluginProvidersPutBody):
        """Persist memory provider / context engine selection (writes config.yaml)."""
        ctx._require_token(request)
        from alice_cli.plugins_cmd import (
            _save_context_engine,
            _save_memory_provider,
        )

        if body.memory_provider is not None:
            _save_memory_provider(body.memory_provider)
        if body.context_engine is not None:
            _save_context_engine(body.context_engine)
        return {"ok": True}

    @app.post("/api/dashboard/plugins/{name:path}/visibility")
    async def post_plugin_visibility(request: Request, name: str, body: _PluginVisibilityBody):
        """Toggle a plugin's sidebar visibility (persists to config.yaml dashboard.hidden_plugins)."""
        ctx._require_token(request)
        name = ctx._validate_plugin_name(name)

        config = ctx.load_config()
        if "dashboard" not in config or not isinstance(config.get("dashboard"), dict):
            config["dashboard"] = {}
        hidden_list: list = config["dashboard"].get("hidden_plugins") or []
        if not isinstance(hidden_list, list):
            hidden_list = []

        if body.hidden and name not in hidden_list:
            hidden_list.append(name)
        elif not body.hidden and name in hidden_list:
            hidden_list.remove(name)

        config["dashboard"]["hidden_plugins"] = hidden_list
        ctx.save_config(config)
        return {"ok": True, "name": name, "hidden": body.hidden}

    @app.get("/dashboard-plugins/{plugin_name}/{file_path:path}")
    async def serve_plugin_asset(plugin_name: str, file_path: str):
        """Serve static assets from a dashboard plugin directory.

        Only serves files from the plugin's ``dashboard/`` subdirectory.
        Path traversal is blocked by checking ``resolve().is_relative_to()``.

        Restricted to a browser-fetchable suffix allowlist (JS/CSS/JSON/HTML/
        SVG/PNG/JPG/WOFF). The dashboard loads plugin JS via ``<script src>``
        and CSS via ``<link href>``, neither of which can attach a custom
        auth header — so this route stays unauthenticated to keep the SPA
        working. But user-installed plugins ship a ``plugin_api.py``
        backend module that the browser never fetches; it's only imported
        by :func:`_mount_plugin_api_routes` at startup. Without a suffix
        allowlist, anyone on the loopback port can curl the ``.py`` source
        of a private third-party plugin. Reject everything outside the
        browser-asset set.
        """
        plugins = ctx._get_dashboard_plugins()
        plugin = next((p for p in plugins if p["name"] == plugin_name), None)
        if not plugin:
            raise ctx.HTTPException(status_code=404, detail="Plugin not found")

        base = ctx.Path(plugin["_dir"])
        target = (base / file_path).resolve()

        if not target.is_relative_to(base.resolve()):
            raise ctx.HTTPException(status_code=403, detail="Path traversal blocked")
        if not target.exists() or not target.is_file():
            raise ctx.HTTPException(status_code=404, detail="File not found")

        # Browser-asset suffix allowlist. Everything outside this set is
        # rejected with 404 so we don't leak ``.py`` backend sources, README
        # files, ``.env.example`` templates, etc. — none of which the SPA
        # actually fetches. Add to this set deliberately when a new asset
        # type comes up; do NOT change the default fallback.
        suffix = target.suffix.lower()
        content_types = {
            ".js": "application/javascript",
            ".mjs": "application/javascript",
            ".css": "text/css",
            ".json": "application/json",
            ".html": "text/html",
            ".svg": "image/svg+xml",
            ".png": "image/png",
            ".jpg": "image/jpeg",
            ".jpeg": "image/jpeg",
            ".gif": "image/gif",
            ".webp": "image/webp",
            ".ico": "image/x-icon",
            ".woff2": "font/woff2",
            ".woff": "font/woff",
            ".ttf": "font/ttf",
            ".otf": "font/otf",
            ".map": "application/json",
        }
        if suffix not in content_types:
            raise ctx.HTTPException(
                status_code=404,
                detail="File not found",
            )
        media_type = content_types[suffix]
        return ctx.FileResponse(
            target,
            media_type=media_type,
            headers={"Cache-Control": "no-store, no-cache, must-revalidate"},
        )
    _handlers = locals()
    globals().update({name: _handlers[name] for name in ('get_media', 'list_managed_files', 'read_managed_file', 'download_managed_file', 'upload_managed_file', 'upload_managed_file_stream', 'create_managed_directory', 'delete_managed_file', 'fs_list', 'fs_read_text', 'fs_write_text', 'fs_read_data_url', 'fs_git_root', 'fs_default_cwd', 'git_status_route', 'git_askpass_route', 'git_askpass_respond_route', 'git_remote_route', 'git_worktrees_route', 'git_branches_route', 'git_review_list_route', 'git_review_diff_route', 'git_file_diff_route', 'git_commit_context_route', 'git_rev_parse_route', 'git_ship_info_route', 'git_stage_route', 'git_unstage_route', 'git_revert_route', 'git_commit_route', 'git_push_route', 'git_create_pr_route', 'git_worktree_add_route', 'git_worktree_remove_route', 'git_branch_switch_route', 'get_status', 'get_system_stats', 'restart_gateway', 'gateway_drain', 'api_setup_status', 'api_setup_terminal_backend', 'api_setup_provider', 'setup_omniroute_start', 'api_free_endpoints', 'api_setup_free_endpoint', 'setup_omniroute_status', 'api_help_topics', 'api_help_task', 'api_providers_custom_list', 'api_providers_custom_add', 'api_providers_custom_delete', 'api_providers_custom_test', 'update_alice', 'check_alice_update', 'get_action_status', 'get_memory_provider_config', 'update_memory_provider_config', 'get_config', 'get_defaults', 'get_schema', 'get_model_info', 'add_model_to_provider', 'get_model_options', 'get_recommended_default_model', 'get_auxiliary_models', 'get_moa_models', 'set_moa_models', 'set_model_assignment', 'update_config', 'get_env_vars', 'set_env_var', 'validate_provider_credential', 'remove_env_var', 'reveal_env_var', 'start_telegram_onboarding', 'get_telegram_onboarding_status', 'apply_telegram_onboarding', 'cancel_telegram_onboarding', 'get_messaging_platforms', 'update_messaging_platform', 'test_messaging_platform', 'list_oauth_providers', 'disconnect_oauth_provider', 'start_oauth_login', 'submit_oauth_code', 'poll_oauth_session', 'cancel_oauth_session', 'list_pairing', 'approve_pairing', 'revoke_pairing', 'clear_pending_pairing', 'list_webhooks', 'enable_webhooks', 'create_webhook', 'delete_webhook', 'set_webhook_enabled', 'start_gateway', 'stop_gateway', 'list_credential_pool', 'add_credential_pool_entry', 'remove_credential_pool_entry', 'get_memory_status', 'set_memory_provider', 'reset_memory', 'run_doctor', 'run_security_audit', 'run_backup', 'download_dashboard_backup', 'run_import', 'run_import_upload', 'list_hooks', 'create_hook', 'delete_hook', 'list_checkpoints', 'prune_checkpoints', 'get_config_raw', 'update_config_raw', 'browser_stream_ws', 'pub_ws', 'get_dashboard_themes', 'set_dashboard_theme', 'get_dashboard_font', 'set_dashboard_font', 'get_dashboard_plugins', 'rescan_dashboard_plugins', 'get_plugins_hub', 'post_agent_plugin_install', 'post_agent_plugin_enable', 'post_agent_plugin_disable', 'post_agent_plugin_update', 'delete_agent_plugin', 'put_plugin_providers', 'post_plugin_visibility', 'serve_plugin_asset')})
