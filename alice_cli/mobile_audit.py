"""Audit trail for actions performed from the paired Alice Mobile app.

The desktop's Settings → Mobile view reads this to answer "what has been done
from the phone?". One JSON line per user-visible action, appended to
``<ALICE_HOME>/mobile_audit.jsonl`` (0600, 5 MB rotation).

Design notes:

* Only requests that arrive over a WebSocket authenticated with a **device
  token** are recorded. The desktop's own connection (session token) is not.
* Payloads are minimized: prompts keep a short preview, approvals keep the
  choice, images keep the file name. Credential answers (``secret.respond``,
  ``sudo.respond``) and clarify answers are never stored — only that they
  happened.
* Everything stays local: no network, no telemetry.
"""

from __future__ import annotations

import json
import os
import threading
import time
from collections import OrderedDict
from pathlib import Path
from typing import Any, Dict, List, Optional

AUDIT_MAX_BYTES = 5_000_000
_SESSION_MAP_MAX = 5_000

# method -> action label shown in the audit view
_ACTIONS: Dict[str, str] = {
    "prompt.submit": "prompt",
    "prompt.background": "prompt (background)",
    "session.create": "session.create",
    "session.resume": "session.open",
    "session.delete": "session.delete",
    "session.title": "session.rename",
    "session.branch": "session.branch",
    "session.compress": "session.compress",
    "session.interrupt": "session.stop",
    "session.steer": "steer",
    "approval.respond": "approval",
    "clarify.respond": "answer",
    "sudo.respond": "sudo",
    "secret.respond": "secret",
    "image.attach": "image",
    "image.attach_bytes": "image",
    "image.detach": "image.remove",
    "process.kill": "process.stop",
    "config.set": "config",
}

_SENSITIVE = frozenset({"sudo.respond", "secret.respond", "clarify.respond"})

_write_lock = threading.Lock()
_map_lock = threading.Lock()
_session_map: "OrderedDict[str, str]" = OrderedDict()


# ── session id mapping ───────────────────────────────────────────────────


def remember_session(live_id: str, stored_id: Optional[str]) -> None:
    """Map a process-local live id to the persistent session id.

    The app opens a session with the stored id, then talks to it with the live
    id. Auditing only the live id would make rows unlinkable from the desktop,
    so we translate on read.
    """
    live = str(live_id or "").strip()
    stored = str(stored_id or "").strip()
    if not live or not stored or live == stored:
        return
    with _map_lock:
        _session_map[live] = stored
        _session_map.move_to_end(live)
        while len(_session_map) > _SESSION_MAP_MAX:
            _session_map.popitem(last=False)


def resolve_session(session_id: str) -> str:
    sid = str(session_id or "").strip()
    if not sid:
        return ""
    with _map_lock:
        return _session_map.get(sid, sid)


# ── writing ──────────────────────────────────────────────────────────────


def _audit_path() -> Path:
    from alice_constants import get_alice_home

    return get_alice_home() / "mobile_audit.jsonl"


def _preview(value: Any, limit: int = 120) -> str:
    text = " ".join(str(value or "").split())
    return text[:limit] + ("…" if len(text) > limit else "")


def _detail(method: str, params: Dict[str, Any]) -> Dict[str, Any]:
    if method in {"prompt.submit", "prompt.background"}:
        text = str(params.get("text") or "")
        return {"chars": len(text), "preview": _preview(text)}
    if method in _SENSITIVE:
        # Never store the value: passwords, API keys and free-form answers.
        return {"provided": True}
    if method == "approval.respond":
        return {"choice": str(params.get("choice") or ""), "all": bool(params.get("all"))}
    if method in {"image.attach", "image.attach_bytes", "image.detach"}:
        raw = str(params.get("path") or "")
        return {"name": os.path.basename(raw) or ("image" if method == "image.attach_bytes" else "")}
    if method == "process.kill":
        return {"process_id": str(params.get("process_id") or "")}
    if method == "config.set":
        return {"key": str(params.get("key") or "")}
    if method == "session.title":
        return {"chars": len(str(params.get("title") or ""))}
    if method == "session.steer":
        return {"chars": len(str(params.get("text") or ""))}
    return {}


def record_request(device: Optional[Dict[str, Any]], req: Any, peer: str = "") -> None:
    """Record one device-authenticated request. Best-effort, never raises."""
    try:
        if not isinstance(device, dict) or not device.get("id"):
            return
        if not isinstance(req, dict):
            return
        method = str(req.get("method") or "")
        action = _ACTIONS.get(method)
        if not action:
            return
        params = req.get("params") if isinstance(req.get("params"), dict) else {}
        session_id = str(params.get("session_id") or "")
        entry = {
            "ts": time.time(),
            "device_id": str(device.get("id") or ""),
            "device_name": str(device.get("name") or ""),
            "action": action,
            "method": method,
            "session_id": session_id,
            "stored_session_id": resolve_session(session_id) if session_id else "",
            "detail": _detail(method, params),
            "peer": peer,
        }
        _append(entry)
    except Exception:
        pass


def _append(entry: Dict[str, Any]) -> None:
    path = _audit_path()
    with _write_lock:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            try:
                if path.exists() and path.stat().st_size > AUDIT_MAX_BYTES:
                    os.replace(path, path.with_suffix(".jsonl.1"))
            except OSError:
                pass
            created = not path.exists()
            with path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(entry, ensure_ascii=False, separators=(",", ":")) + "\n")
            if created:
                try:
                    os.chmod(path, 0o600)
                except OSError:
                    pass
        except OSError:
            pass


# ── reading ──────────────────────────────────────────────────────────────


def read_audit(
    device_id: str = "",
    session_id: str = "",
    limit: int = 200,
) -> List[Dict[str, Any]]:
    """Newest-first audit entries, optionally filtered by device/session."""
    path = _audit_path()
    try:
        with path.open("r", encoding="utf-8") as fh:
            lines = fh.readlines()
    except (FileNotFoundError, OSError):
        return []

    device = str(device_id or "").strip()
    session = str(session_id or "").strip()
    out: List[Dict[str, Any]] = []
    for line in reversed(lines):
        line = line.strip()
        if not line:
            continue
        try:
            entry = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(entry, dict):
            continue
        if device and entry.get("device_id") != device:
            continue
        if session and session not in {
            entry.get("session_id"),
            entry.get("stored_session_id"),
        }:
            continue
        out.append(entry)
        if len(out) >= max(1, min(int(limit or 200), 1_000)):
            break
    return out


def audit_stats(entries: List[Dict[str, Any]]) -> Dict[str, Any]:
    by_action: Dict[str, int] = {}
    by_device: Dict[str, int] = {}
    for entry in entries:
        action = str(entry.get("action") or "?")
        device = str(entry.get("device_name") or entry.get("device_id") or "?")
        by_action[action] = by_action.get(action, 0) + 1
        by_device[device] = by_device.get(device, 0) + 1
    return {
        "total": len(entries),
        "by_action": dict(sorted(by_action.items(), key=lambda kv: -kv[1])),
        "by_device": dict(sorted(by_device.items(), key=lambda kv: -kv[1])),
    }


__all__ = [
    "audit_stats",
    "read_audit",
    "record_request",
    "remember_session",
    "resolve_session",
]
