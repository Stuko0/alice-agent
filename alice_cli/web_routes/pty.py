"""Dashboard API routes: pty (extracted from web_server.py with injected ctx)."""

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
    @app.post("/api/audio/transcribe")
    async def transcribe_audio_upload(payload: AudioTranscriptionRequest):
        data_url = (payload.data_url or "").strip()
        if not data_url.startswith("data:") or "," not in data_url:
            raise ctx.HTTPException(status_code=400, detail="Invalid audio payload")

        header, encoded = data_url.split(",", 1)
        if ";base64" not in header:
            raise ctx.HTTPException(
                status_code=400, detail="Audio payload must be base64 encoded"
            )

        mime_type = (
            payload.mime_type or header[5:].split(";", 1)[0] or "audio/webm"
        ).strip()
        normalized_mime_type = mime_type.split(";", 1)[0].lower()
        if not (
            normalized_mime_type.startswith("audio/")
            or normalized_mime_type == "video/webm"
        ):
            raise ctx.HTTPException(
                status_code=400, detail="Payload must be an audio recording"
            )

        try:
            audio_bytes = ctx.base64.b64decode(encoded, validate=True)
        except (ctx.binascii.Error, ValueError):
            raise ctx.HTTPException(status_code=400, detail="Audio payload is not valid base64")

        if not audio_bytes:
            raise ctx.HTTPException(status_code=400, detail="Audio recording is empty")
        if len(audio_bytes) > ctx._MAX_TRANSCRIPTION_UPLOAD_BYTES:
            raise ctx.HTTPException(status_code=413, detail="Audio recording is too large")

        temp_path = ""
        try:
            suffix = ctx._audio_extension_for_mime(mime_type)
            with ctx.tempfile.NamedTemporaryFile(
                prefix="alice-desktop-voice-",
                suffix=suffix,
                delete=False,
            ) as tmp:
                tmp.write(audio_bytes)
                temp_path = tmp.name

            from tools.transcription_tools import transcribe_audio

            loop = ctx.asyncio.get_running_loop()
            result = await loop.run_in_executor(None, transcribe_audio, temp_path)
        except ctx.HTTPException:
            raise
        except Exception as exc:
            ctx._log.exception("Desktop voice transcription failed")
            raise ctx.HTTPException(status_code=500, detail=f"Transcription failed: {exc}")
        finally:
            if temp_path:
                try:
                    ctx.os.unlink(temp_path)
                except OSError:
                    pass

        if not result.get("success"):
            raise ctx.HTTPException(
                status_code=400,
                detail=result.get("error") or "Transcription failed",
            )

        return {
            "ok": True,
            "transcript": str(result.get("transcript") or "").strip(),
            "provider": result.get("provider"),
        }

    @app.get("/api/audio/elevenlabs/voices")
    async def get_elevenlabs_voices():
        """Return ElevenLabs voices when an API key is configured.

        The desktop UI uses this for the ``tts.elevenlabs.voice_id`` dropdown.
        Only non-secret voice metadata is returned; the API key stays server-side.
        """
        api_key = (ctx.load_env().get("ELEVENLABS_API_KEY") or ctx.os.environ.get("ELEVENLABS_API_KEY") or "").strip()
        if not api_key:
            return {"available": False, "voices": []}

        request = ctx.urllib.request.Request(
            "https://api.elevenlabs.io/v1/voices",
            headers={
                "Accept": "application/json",
                "xi-api-key": api_key,
            },
        )

        try:
            loop = ctx.asyncio.get_running_loop()

            def _fetch() -> Dict[str, Any]:
                with ctx.urllib.request.urlopen(request, timeout=10) as response:
                    return ctx.json.loads(response.read().decode("utf-8"))

            payload = await loop.run_in_executor(None, _fetch)
        except ctx.urllib.error.HTTPError as exc:
            # An auth failure (bad/expired/scoped key) is a persistent,
            # user-fixable state, not a transient blip — the desktop polls this on
            # every settings open/focus, so a per-poll WARNING floods the log
            # (#voice-list-401-spam). Treat 401/403 as "integration unavailable":
            # report it to the UI with a 200 and log at most once until the error
            # signature changes (see _voice_list_error_logged_once).
            if exc.code in (401, 403):
                if ctx._voice_list_error_logged_once(f"http-{exc.code}"):
                    ctx._log.info(
                        "ElevenLabs voices unavailable: %s — check ELEVENLABS_API_KEY", exc
                    )
                return {"available": False, "voices": [], "error": "unauthorized"}
            if ctx._voice_list_error_logged_once(f"http-{exc.code}"):
                ctx._log.warning("ElevenLabs voice list failed: %s", exc)
            raise ctx.HTTPException(status_code=502, detail="Could not load ElevenLabs voices")
        except Exception as exc:
            if ctx._voice_list_error_logged_once(str(exc)):
                ctx._log.warning("ElevenLabs voice list failed: %s", exc)
            raise ctx.HTTPException(status_code=502, detail="Could not load ElevenLabs voices")
        ctx._voice_list_error_logged_once(None)  # success — re-arm logging for next failure

        voices = []
        for voice in payload.get("voices") or []:
            if not isinstance(voice, dict):
                continue

            voice_id = str(voice.get("voice_id") or "").strip()
            if not voice_id:
                continue

            voices.append({
                "voice_id": voice_id,
                "name": str(voice.get("name") or voice_id),
                "label": ctx._elevenlabs_voice_label(voice),
            })

        voices.sort(key=lambda item: str(item.get("label") or "").lower())
        return {"available": True, "voices": voices}

    @app.post("/api/audio/speak")
    async def speak_text(payload: TTSSpeakRequest):
        """Synthesize speech and return audio as base64 data URL.

        Used by the desktop voice-conversation mode to play back assistant
        responses without exposing the on-disk file path. Reuses the
        existing TTS provider chain (Edge / OpenAI / ElevenLabs / etc.)
        configured in ``~/.alice/config.yaml`` under ``tts.``.
        """
        text = (payload.text or "").strip()
        if not text:
            raise ctx.HTTPException(status_code=400, detail="Text is required")

        try:
            from tools.tts_tool import text_to_speech_tool
            loop = ctx.asyncio.get_running_loop()
            result_json = await loop.run_in_executor(None, text_to_speech_tool, text)
        except Exception as exc:
            ctx._log.exception("Desktop voice TTS failed")
            raise ctx.HTTPException(status_code=500, detail=f"Speech synthesis failed: {exc}")

        try:
            result = ctx.json.loads(result_json) if isinstance(result_json, str) else result_json
        except Exception:
            raise ctx.HTTPException(status_code=500, detail="Invalid TTS response")

        if not result.get("success"):
            raise ctx.HTTPException(
                status_code=400,
                detail=result.get("error") or "Speech synthesis failed",
            )

        file_path = result.get("file_path")
        if not file_path or not ctx.os.path.isfile(file_path):
            raise ctx.HTTPException(status_code=500, detail="Audio file missing")

        ext = ctx.os.path.splitext(file_path)[1].lower()
        mime_type = {
            ".mp3": "audio/mpeg",
            ".ogg": "audio/ogg",
            ".opus": "audio/ogg",
            ".wav": "audio/wav",
            ".flac": "audio/flac",
        }.get(ext, "audio/mpeg")

        try:
            with open(file_path, "rb") as fh:
                audio_bytes = fh.read()
        except OSError as exc:
            raise ctx.HTTPException(status_code=500, detail=f"Could not read audio: {exc}")
        finally:
            try:
                ctx.os.unlink(file_path)
            except OSError:
                pass

        encoded = ctx.base64.b64encode(audio_bytes).decode("ascii")
        return {
            "ok": True,
            "data_url": f"data:{mime_type};base64,{encoded}",
            "mime_type": mime_type,
            "provider": result.get("provider"),
        }

    @app.websocket("/api/pty")
    async def pty_ws(ws: WebSocket) -> None:
        peer = ws.client.host if ws.client else "?"

        if not ctx._DASHBOARD_EMBEDDED_CHAT_ENABLED:
            ctx._log.info("pty refused: embedded chat disabled peer=%s", peer)
            await ws.close(code=4404, reason="embedded chat disabled")
            return

        # --- auth + host/origin/peer check (before accept so we can close
        #     cleanly AND tell the client WHY via the close code + reason).
        #     Each gate maps to a distinct close code so the log and the
        #     browser banner agree on the cause:
        #       4401 bad credential   4403 host/origin mismatch
        #       4408 peer not allowed  4404 chat disabled
        auth_reason, cred = ctx._ws_auth_reason(ws)
        mode = ctx._ws_auth_mode()
        if auth_reason is not None:
            ctx._log.warning(
                "pty auth rejected reason=%s mode=%s cred=%s peer=%s",
                auth_reason, mode, cred, peer,
            )
            await ws.close(code=4401, reason=ctx._ws_close_reason(f"auth: {auth_reason}"))
            return

        host_origin_reason = ctx._ws_host_origin_reason(ws)
        if host_origin_reason is not None:
            ctx._log.warning("pty refused: %s peer=%s", host_origin_reason, peer)
            await ws.close(code=4403, reason=ctx._ws_close_reason(host_origin_reason))
            return

        client_reason = ctx._ws_client_reason(ws)
        if client_reason is not None:
            ctx._log.warning("pty refused: %s", client_reason)
            await ws.close(code=4408, reason=ctx._ws_close_reason(client_reason))
            return

        await ws.accept()
        ctx._log.info("pty accepted peer=%s mode=%s cred=%s", peer, mode, cred)

        # On native Windows, the POSIX PTY bridge can't be imported.  Tell the
        # client and close cleanly rather than pretending the feature works.
        if not ctx._PTY_BRIDGE_AVAILABLE:
            await ws.send_text(
                "\r\n\x1b[31mChat unavailable: the embedded terminal requires a "
                "POSIX PTY, which native Windows Python doesn't provide.\x1b[0m\r\n"
                "\x1b[33mInstall Alice inside WSL2 to use the dashboard's /chat "
                "tab — the rest of the dashboard works here.\x1b[0m\r\n"
            )
            await ws.close(code=1011)
            return

        # --- spawn PTY ------------------------------------------------------
        resume = ws.query_params.get("resume") or None
        profile = ws.query_params.get("profile") or None
        channel = ctx._channel_or_close_code(ws)
        sidecar_url = ctx._build_sidecar_url(channel) if channel else None
        force_fresh = (ws.query_params.get("fresh") or "").strip().lower() in {
            "1",
            "true",
            "yes",
            "on",
        }
        active_session_file: Optional[Path] = None

        if channel:
            active_session_file = ctx._active_session_file_for_channel(ws.app, channel)
            if force_fresh:
                resume = None
                ctx._forget_active_session_file(active_session_file)
            elif not resume:
                resume = ctx._read_active_session_file(active_session_file)

        resolve_kwargs = {
            "resume": resume,
            "sidecar_url": sidecar_url,
            "profile": profile,
        }
        if active_session_file is not None:
            resolve_kwargs["active_session_file"] = str(active_session_file)

        try:
            argv, cwd, env = await ctx._resolve_chat_argv_async(**resolve_kwargs)
        except ctx.HTTPException as exc:
            # Unknown/invalid profile from _resolve_profile_dir.
            await ws.send_text(f"\r\n\x1b[31mChat unavailable: {exc.detail}\x1b[0m\r\n")
            await ws.close(code=1011)
            return
        except SystemExit as exc:
            # _make_tui_argv calls sys.exit(1) when node/npm is missing.
            await ws.send_text(f"\r\n\x1b[31mChat unavailable: {exc}\x1b[0m\r\n")
            await ws.close(code=1011)
            return


        try:
            bridge = await ctx.asyncio.to_thread(ctx.PtyBridge.spawn, argv, cwd=cwd, env=env)
        except ctx.PtyUnavailableError as exc:
            await ws.send_text(f"\r\n\x1b[31mChat unavailable: {exc}\x1b[0m\r\n")
            await ws.close(code=1011)
            return
        except (FileNotFoundError, OSError) as exc:
            await ws.send_text(f"\r\n\x1b[31mChat failed to start: {exc}\x1b[0m\r\n")
            await ws.close(code=1011)
            return

        loop = ctx.asyncio.get_running_loop()

        # --- reader task: PTY master → WebSocket ----------------------------
        async def pump_pty_to_ws() -> None:
            try:
                while True:
                    chunk = await loop.run_in_executor(
                        None, bridge.read, ctx._PTY_READ_CHUNK_TIMEOUT
                    )
                    if chunk is None:  # EOF
                        return
                    if not chunk:  # no data this tick; yield control and retry
                        await ctx.asyncio.sleep(0)
                        continue
                    try:
                        await ws.send_bytes(chunk)
                    except Exception:
                        return
            finally:
                # The child has exited (EOF) or the send side broke.  Close the
                # WebSocket so the writer loop's ``ws.receive()`` returns instead
                # of blocking forever — otherwise, when the browser's socket is
                # half-open (no FIN delivered, common on macOS/launchd) the
                # handler never reaches its ``finally`` and the PTY's fds leak.
                # With dashboard auto-reconnect (#52962) every dropped socket then
                # stacks a fresh PTY on top of the orphaned one, exhausting fds.
                #
                # Reap the bridge here too (close() is idempotent): on child EOF the
                # writer loop's ``finally`` is the usual closer, but if the handler
                # task is cancelled the instant we close the WS, that ``finally``
                # can be skipped, leaking the PTY. Closing from the EOF path makes
                # the reap independent of that cancellation race (#54028).
                try:
                    await ctx.asyncio.to_thread(bridge.close)
                except Exception:
                    pass
                try:
                    await ws.close()
                except Exception:
                    pass

        reader_task = ctx.asyncio.create_task(pump_pty_to_ws())

        # --- writer loop: WebSocket → PTY master ----------------------------
        try:
            while True:
                try:
                    msg = await ws.receive()
                except RuntimeError:
                    # Raised when ws.receive() is called after the socket is
                    # already disconnected (e.g. closed by the reader task above).
                    break
                msg_type = msg.get("type")
                if msg_type == "websocket.disconnect":
                    break
                raw = msg.get("bytes")
                if raw is None:
                    text = msg.get("text")
                    raw = text.encode("utf-8") if isinstance(text, str) else b""
                if not raw:
                    continue

                # Resize escape is consumed locally, never written to the PTY.
                match = ctx._RESIZE_RE.match(raw)
                if match and match.end() == len(raw):
                    cols = int(match.group(1))
                    rows = int(match.group(2))
                    bridge.resize(cols=cols, rows=rows)
                    continue

                bridge.write(raw)
        except ctx.WebSocketDisconnect:
            pass
        finally:
            reader_task.cancel()
            try:
                await reader_task
            except (ctx.asyncio.CancelledError, Exception):
                pass
            await ctx.asyncio.to_thread(bridge.close)

    @app.post("/api/upload")
    async def api_upload(request: "Request", name: str = "") -> "JSONResponse":
        """Accept raw attachment bytes from a paired phone and return a server path.

        The mobile app uploads binary here instead of base64 through the WebSocket:
        base64 costs +33% bytes for every image. The returned path is passed to
        ``image.attach`` (same machine), so nothing is re-encoded again.
        """
        import uuid as _uuid

        from alice_cli.dashboard_auth.device_auth import bearer_token, verify_token

        token = bearer_token(request.headers, request.query_params)
        device = verify_token(token)
        if device is None and not ctx.hmac.compare_digest(str(token or "").encode(), ctx._SESSION_TOKEN.encode()):
            return ctx.JSONResponse({"ok": False, "error": "unauthorized"}, status_code=401)

        raw_name = str(name or "").strip() or "upload.bin"
        suffix = ctx.Path(raw_name).suffix.lower()
        if suffix not in ctx._UPLOAD_EXTENSIONS:
            return ctx.JSONResponse(
                {"ok": False, "error": f"unsupported file type: {suffix or '(none)'}"},
                status_code=415,
            )
        try:
            body = await request.body()
        except Exception as exc:
            return ctx.JSONResponse({"ok": False, "error": str(exc)}, status_code=400)
        if not body:
            return ctx.JSONResponse({"ok": False, "error": "empty body"}, status_code=400)
        if len(body) > ctx._UPLOAD_MAX_BYTES:
            return ctx.JSONResponse({"ok": False, "error": "file too large (max 25 MB)"}, status_code=413)

        from alice_constants import get_alice_home

        target_dir = get_alice_home() / "uploads"
        target_dir.mkdir(parents=True, exist_ok=True)
        target = target_dir / f"{_uuid.uuid4().hex}{suffix}"
        try:
            target.write_bytes(body)
            ctx.os.chmod(target, 0o600)
        except OSError as exc:
            return ctx.JSONResponse({"ok": False, "error": str(exc)}, status_code=500)

        return ctx.JSONResponse(
            {
                "ok": True,
                "path": str(target),
                "bytes": len(body),
                "name": ctx.Path(raw_name).name,
                "device_id": device.get("id") if device else None,
            }
        )

    @app.websocket("/api/ws")
    async def gateway_ws(ws: WebSocket) -> None:
        if not ctx._DASHBOARD_EMBEDDED_CHAT_ENABLED:
            await ws.close(code=4403)
            return

        if not ctx._ws_auth_ok(ws):
            await ws.close(code=4401)
            return

        if not ctx._ws_request_is_allowed(ws):
            await ws.close(code=4403)
            return

        # Tag the connection with the paired device (if any) so the gateway can
        # audit what the mobile app does. Desktop/dashboard connections carry the
        # session token instead and are intentionally left untagged.
        try:
            from alice_cli.dashboard_auth.device_auth import bearer_token, verify_token

            device = verify_token(bearer_token(ws.headers, ws.query_params))
            if device is not None:
                ws._alice_device = {
                    "id": device.get("id"),
                    "name": device.get("name"),
                    "scopes": device.get("scopes") or [],
                }
        except Exception:
            pass

        from tui_gateway.ws import handle_ws

        await handle_ws(ws)

    @app.websocket("/api/events")
    async def events_ws(ws: WebSocket) -> None:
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

        event_channels, event_lock = ctx._get_event_state(ws.app)
        async with event_lock:
            event_channels.setdefault(channel, set()).add(ws)

        try:
            while True:
                # Subscribers don't speak — the receive() just blocks until
                # disconnect so the connection stays open as long as the
                # browser holds it.
                await ws.receive_text()
        except ctx.WebSocketDisconnect:
            pass
        finally:
            async with event_lock:
                subs = event_channels.get(channel)

                if subs is not None:
                    subs.discard(ws)

                    if not subs:
                        event_channels.pop(channel, None)
    _handlers = locals()
    globals().update({name: _handlers[name] for name in ('transcribe_audio_upload', 'get_elevenlabs_voices', 'speak_text', 'pty_ws', 'api_upload', 'gateway_ws', 'events_ws')})
