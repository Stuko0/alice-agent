"""Device pairing for Alice Mobile (QR / one-time code).

Unlike :mod:`alice_cli.pairing` (which authorises *messaging* users per
platform), this pairs a **device** — the Android app — with this Alice
instance:

  1. ``alice pair --mobile`` mints a one-time code (10 chars, Crockford base32)
     plus an ``alice://`` link and a terminal QR. It expires in 5 minutes.
  2. The app scans the QR (or types the code) and calls ``POST /api/pair`` with
     the code, its name and an optional public key.
  3. The server returns a long-lived **device token**. The app stores it in the
     Android Keystore and presents it as ``Authorization: Bearer …`` (REST) or
     ``?token=`` (WebSocket).
  4. ``alice devices list|revoke`` inspects and kills device access.

Only token *hashes* are stored (``<ALICE_HOME>/mobile_devices.json``, mode
0600), so a leaked state file cannot be replayed. Codes are single-use and
rate-limited per client IP.
"""

from __future__ import annotations

import hashlib
import json
import os
import secrets
import socket
import sys
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

PAIR_TTL_SECONDS = 300
# Crockford base32: no I, L, O, U (unambiguous when typed by hand).
CODE_ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
CODE_LEN = 10
DEVICE_SCOPES = ("read", "prompt", "approve")

_RATE_WINDOW = 300.0
_RATE_MAX = 5
_rate_lock = threading.Lock()
_rate_hits: Dict[str, List[float]] = {}


# ── store ────────────────────────────────────────────────────────────────


def _store_path() -> Path:
    from alice_constants import get_alice_home

    return get_alice_home() / "mobile_devices.json"


def _hash(token: str) -> str:
    return hashlib.sha256(str(token).encode("utf-8")).hexdigest()


def _load() -> Dict[str, Any]:
    path = _store_path()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return {"version": 1, "pending": {}, "devices": {}}
    if not isinstance(data, dict):
        return {"version": 1, "pending": {}, "devices": {}}
    data.setdefault("version", 1)
    data.setdefault("pending", {})
    data.setdefault("devices", {})
    if not isinstance(data["pending"], dict):
        data["pending"] = {}
    if not isinstance(data["devices"], dict):
        data["devices"] = {}
    return data


def _save(data: Dict[str, Any]) -> None:
    path = _store_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    payload = json.dumps(data, indent=2, sort_keys=True)
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(payload)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    finally:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass


def _prune(data: Dict[str, Any], now: Optional[float] = None) -> bool:
    now = time.time() if now is None else now
    pending = data.get("pending", {})
    stale = [k for k, v in pending.items() if float(v.get("expires_at", 0)) <= now]
    for key in stale:
        pending.pop(key, None)
    return bool(stale)


# ── rate limiting (per client IP) ────────────────────────────────────────


def check_rate_limit(client: str, now: Optional[float] = None) -> bool:
    """False when this client exceeded pairing attempts in the window."""
    now = time.time() if now is None else now
    key = (client or "unknown").strip() or "unknown"
    with _rate_lock:
        hits = [t for t in _rate_hits.get(key, []) if now - t < _RATE_WINDOW]
        if len(hits) >= _RATE_MAX:
            _rate_hits[key] = hits
            return False
        hits.append(now)
        _rate_hits[key] = hits
        return True


def reset_rate_limits() -> None:
    with _rate_lock:
        _rate_hits.clear()


# ── pairing ──────────────────────────────────────────────────────────────


def new_code() -> str:
    return "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LEN))


def create_pairing(
    label: str = "", ttl: int = PAIR_TTL_SECONDS, profile: str = ""
) -> Dict[str, Any]:
    """Mint a single-use pairing code. Returns the plaintext code (once)."""
    now = time.time()
    data = _load()
    _prune(data, now)
    code = new_code()
    data["pending"][_hash(code)] = {
        "created_at": now,
        "expires_at": now + max(30, int(ttl)),
        "label": str(label or "")[:80],
        "profile": str(profile or "")[:80],
    }
    _save(data)
    return {
        "code": code,
        "expires_at": now + max(30, int(ttl)),
        "label": label,
        "profile": profile,
    }


def redeem_pairing(
    code: str,
    device_name: str = "",
    device_pubkey: str = "",
    scopes: Optional[List[str]] = None,
) -> Tuple[Optional[Dict[str, Any]], str]:
    """Exchange a pairing code for a device token.

    Returns ``(payload, error)``. ``payload`` holds the device id, the plaintext
    device token (only time it is ever returned) and its scopes.
    """
    raw = str(code or "").strip().upper().replace("-", "").replace(" ", "")
    if not raw:
        return None, "missing pairing code"

    now = time.time()
    data = _load()
    changed = _prune(data, now)
    entry = data["pending"].pop(_hash(raw), None)
    if entry is None:
        if changed:
            _save(data)
        return None, "invalid or expired pairing code"

    device_id = "dev_" + secrets.token_hex(4)
    token = secrets.token_urlsafe(32)
    wanted = [s for s in (scopes or DEVICE_SCOPES) if s in DEVICE_SCOPES]
    if not wanted:
        wanted = list(DEVICE_SCOPES)
    device = {
        "id": device_id,
        "name": (str(device_name or "").strip() or "Alice Mobile")[:80],
        "token_hash": _hash(token),
        "pubkey": str(device_pubkey or "")[:4096],
        "scopes": wanted,
        "profile": entry.get("profile") or "",
        "created_at": now,
        "last_seen": now,
    }
    data["devices"][device_id] = device
    _save(data)
    return (
        {
            "device_id": device_id,
            "device_token": token,
            "name": device["name"],
            "scopes": wanted,
            "profile": device["profile"],
        },
        "",
    )


def verify_device_token(token: str) -> Optional[Dict[str, Any]]:
    """Return the device record for a valid token, else None."""
    token = str(token or "").strip()
    if not token:
        return None
    data = _load()
    wants = _hash(token)
    for device in data.get("devices", {}).values():
        stored = str(device.get("token_hash") or "")
        if stored and secrets.compare_digest(stored, wants):
            now = time.time()
            if now - float(device.get("last_seen") or 0) > 60:
                device["last_seen"] = now
                try:
                    _save(data)
                except OSError:
                    pass
            return dict(device)
    return None


def list_devices() -> List[Dict[str, Any]]:
    data = _load()
    rows = []
    for device in data.get("devices", {}).values():
        rows.append(
            {
                "id": device.get("id"),
                "name": device.get("name"),
                "scopes": device.get("scopes") or [],
                "created_at": device.get("created_at") or 0,
                "last_seen": device.get("last_seen") or 0,
                "has_pubkey": bool(device.get("pubkey")),
            }
        )
    return sorted(rows, key=lambda r: r.get("last_seen") or 0, reverse=True)


def revoke_device(device_id: str) -> bool:
    data = _load()
    if data.get("devices", {}).pop(str(device_id or "").strip(), None) is None:
        return False
    _save(data)
    return True


def revoke_all_devices() -> int:
    data = _load()
    count = len(data.get("devices", {}))
    data["devices"] = {}
    _save(data)
    return count


def clear_pending() -> int:
    data = _load()
    count = len(data.get("pending", {}))
    data["pending"] = {}
    _save(data)
    return count


# ── CLI helpers ──────────────────────────────────────────────────────────


def local_ip() -> str:
    """Best-effort LAN address (never the loopback)."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("8.8.8.8", 80))
            return str(sock.getsockname()[0])
    except OSError:
        try:
            return socket.gethostbyname(socket.gethostname())
        except OSError:
            return "127.0.0.1"


def _pid_alive(pid: int) -> bool:
    """True when *pid* looks alive; unknown answers count as alive.

    A stale ``dashboard.port`` from a server that already exited is the usual
    reason a QR points at a dead port, so the pid is worth checking. Anything
    unexpected (Windows quirks, permissions) errs on the side of trusting it.
    """
    if pid <= 0:
        return True
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return True


def _in_process_bind() -> Optional[Dict[str, Any]]:
    """The bind of the web server running *in this process*, if any.

    ``pair.create`` is served by the dashboard's own process, which knows its
    real bind. Using it as a fallback keeps the Mobile section honest when the
    ``dashboard.port`` file is stale (a stopped LAN server) instead of
    claiming there is no dashboard at all.
    """
    module = sys.modules.get("alice_cli.web_server")
    state = getattr(getattr(module, "app", None), "state", None)
    port = int(getattr(state, "bound_port", 0) or 0)
    if port <= 0:
        return None
    return {
        "host": str(getattr(state, "bound_host", "") or "127.0.0.1"),
        "port": port,
        "pid": os.getpid(),
        "tls": False,
    }


def running_dashboard() -> Optional[Dict[str, Any]]:
    """Where ``alice serve`` / the dashboard is listening, or None.

    Order matters: the port file describes the most recently started server
    (which may be the LAN one a user started just to pair a phone), so it wins
    while its process is alive. A dead pid means the file is stale — fall back
    to this process's own bind before giving up, and never advertise a port
    nothing answers on.
    """
    from alice_constants import get_alice_home

    try:
        data = json.loads((get_alice_home() / "dashboard.port").read_text(encoding="utf-8"))
        if isinstance(data, dict) and int(data.get("port") or 0) > 0:
            pid = int(data.get("pid") or 0)
            if _pid_alive(pid):
                return data
    except (FileNotFoundError, json.JSONDecodeError, OSError, TypeError, ValueError):
        pass
    return _in_process_bind()


def build_pair_link(
    host: str,
    port: int,
    code: str,
    *,
    label: str = "",
    profile: str = "",
    tls: bool = False,
) -> str:
    from urllib.parse import urlencode

    query = urlencode(
        {
            "v": "1",
            "host": host,
            "port": int(port),
            "code": code,
            "tls": "1" if tls else "0",
            **({"name": label} if label else {}),
            **({"profile": profile} if profile else {}),
        }
    )
    return f"alice://pair?{query}"


def render_qr_data_url(link: str) -> str:
    """Return an SVG data URL for the pairing link (empty when qrcode is absent).

    Rendering happens on the server so the desktop needs no QR dependency.
    """
    try:
        import base64
        import io

        import qrcode
        from qrcode.image.svg import SvgPathImage

        qr = qrcode.QRCode(border=2, box_size=10)
        qr.add_data(link)
        qr.make(fit=True)
        image = qr.make_image(image_factory=SvgPathImage)
        buffer = io.BytesIO()
        image.save(buffer)
        encoded = base64.b64encode(buffer.getvalue()).decode("ascii")
        return f"data:image/svg+xml;base64,{encoded}"
    except Exception:
        return ""


def pairing_target(host: str = "", port: int = 0, tls: bool = False) -> Dict[str, Any]:
    """Where a phone should connect, plus a warning when that cannot work.

    The desktop backend binds loopback by default, so a QR pointing at the LAN
    IP would be unreachable. Detect that case instead of handing out a dead
    link. A bind-all address (``0.0.0.0`` / ``::``) is *not* dialable either:
    advertise the LAN address in that case, which is exactly what the phone
    needs.
    """
    default_port = 9119
    ready = running_dashboard()
    bound = str((ready or {}).get("host") or "")
    loopback_bound = bound in {"", "127.0.0.1", "localhost", "::1"}
    bind_all = bound in {"0.0.0.0", "::", "[::]"}
    explicit_port = int(port or 0)
    resolved_port = explicit_port or int((ready or {}).get("port") or 0) or default_port
    explicit = str(host or "").strip()
    advertised = "" if (loopback_bound or bind_all) else bound
    resolved_host = explicit or advertised or local_ip()
    warning = ""
    reason = ""
    reachable = True
    if not explicit and not ready:
        reachable = False
        reason = "no_dashboard"
    elif not explicit and loopback_bound:
        reachable = False
        reason = "loopback"

    # Never suggest rebinding the running (loopback) backend's own port: it is
    # already bound, so `--host 0.0.0.0 --port <same>` can only fail with
    # EADDRINUSE. Fall back to the stable default unless --port was explicit.
    suggest_port = explicit_port or (resolved_port if reachable else default_port)
    if reason == "no_dashboard":
        warning = (
            "No running dashboard detected. Start one with "
            f"`alice serve --host 0.0.0.0 --port {suggest_port}` (it asks for a "
            "dashboard password the first time; the phone pairs with its own "
            "device token)."
        )
    elif reason == "loopback":
        warning = (
            "The dashboard is bound to loopback, so a phone on the LAN cannot "
            f"reach it. Start one with `alice serve --host 0.0.0.0 --port "
            f"{suggest_port}` (it asks for a dashboard password the first time), "
            "or expose it through a Tailscale/Cloudflare tunnel."
        )
    return {
        "host": resolved_host,
        "port": resolved_port,
        "tls": bool(tls) or bool((ready or {}).get("tls")),
        "reachable": reachable,
        "warning": warning,
        "reason": reason,
        "suggest_port": suggest_port,
    }


def _print_qr(link: str) -> bool:
    try:
        import qrcode  # optional extra ([messaging]/[feishu]/…)
    except Exception:
        return False
    try:
        qr = qrcode.QRCode(border=1)
        qr.add_data(link)
        qr.make(fit=True)
        qr.print_ascii(invert=True, out=sys.stdout)
        return True
    except Exception:
        return False


def pair_mobile_command(args) -> int:
    """``alice pair --mobile``: mint a code, print link + QR."""
    from alice_constants import display_alice_home

    ttl = int(getattr(args, "ttl", PAIR_TTL_SECONDS) or PAIR_TTL_SECONDS)
    profile = str(getattr(args, "profile", "") or "")

    target = pairing_target(
        host=str(getattr(args, "host", "") or ""),
        port=int(getattr(args, "port", 0) or 0),
        tls=bool(getattr(args, "tls", False)),
    )
    host = target["host"]
    port = target["port"]
    tls = target["tls"]

    created = create_pairing(label=str(getattr(args, "label", "") or ""), ttl=ttl, profile=profile)
    link = build_pair_link(host, port, created["code"], label=created.get("label", ""), profile=profile, tls=tls)

    if getattr(args, "json", False):
        print(
            json.dumps(
                {
                    **created,
                    "link": link,
                    "host": host,
                    "port": port,
                    "tls": tls,
                    "reachable": target["reachable"],
                    "warning": target["warning"],
                    "reason": target["reason"],
                    "path": str(_store_path()),
                },
                indent=2,
            )
        )
        return 0

    print()
    print("  Pair Alice Mobile")
    print("  ─────────────────")

    # A QR pointing at loopback is a dead end: say why *before* showing
    # anything, and don't hand out a code the phone cannot dial. `--host`
    # (tunnel URL, specific interface) always wins and clears this branch.
    if not target["reachable"]:
        print("  ! This computer is not reachable from your phone yet.")
        print(f"    {target['warning']}")
        print()
        print("  Fix it, then run this command again:")
        print(f"    alice serve --host 0.0.0.0 --port {target['suggest_port']}")
        print("  The first LAN start asks for a dashboard password; the phone")
        print("  pairs with its own device token, so it never needs that one.")
        print("  Or point the app at a tunnel with:")
        print(f"    alice pair --mobile --host <tunnel-host> --port <port> --tls")
        print()
        print(f"  Code (still valid if you fix the address): {created['code']}")
        print()
        return 0

    print(f"  Code:     {created['code']}   (expires in {ttl // 60 or 1} min, single use)")
    print(f"  Link:     {link}")
    print(f"  Server:   {'https' if tls else 'http'}://{host}:{port}")
    print(f"  Devices:  {display_alice_home()}/mobile_devices.json")
    print()
    if not getattr(args, "no_qr", False):
        if not _print_qr(link):
            print("  (QR unavailable: install the 'qrcode' package — pip install qrcode)")
        print()
    return 0


def devices_command(args) -> int:
    action = str(getattr(args, "devices_action", "") or "list")
    if action == "list":
        rows = list_devices()
        if not rows:
            print("No paired devices.")
            return 0
        print(f"\n  Paired devices ({len(rows)}):")
        for row in rows:
            seen = time.strftime("%Y-%m-%d %H:%M", time.localtime(row.get("last_seen") or 0))
            scopes = ",".join(row.get("scopes") or [])
            print(f"    {row['id']:<12} {row['name']:<24} last seen {seen}  [{scopes}]")
        print()
        return 0
    if action == "revoke":
        device_id = str(getattr(args, "device_id", "") or "").strip()
        if not device_id:
            print("Usage: alice devices revoke <device_id>", file=sys.stderr)
            return 2
        if revoke_device(device_id):
            print(f"Revoked {device_id}.")
            return 0
        print(f"No device with id {device_id}.", file=sys.stderr)
        return 1
    if action == "clear-pending":
        count = clear_pending()
        print(f"Cleared {count} pending pairing code(s).")
        return 0
    if action == "revoke-all":
        count = revoke_all_devices()
        print(f"Revoked {count} device(s).")
        return 0
    print(f"Unknown devices action: {action}", file=sys.stderr)
    return 2


__all__ = [
    "build_pair_link",
    "check_rate_limit",
    "pairing_target",
    "render_qr_data_url",
    "clear_pending",
    "create_pairing",
    "devices_command",
    "list_devices",
    "local_ip",
    "pair_mobile_command",
    "redeem_pairing",
    "reset_rate_limits",
    "revoke_all_devices",
    "revoke_device",
    "running_dashboard",
    "verify_device_token",
]
