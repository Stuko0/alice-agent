"""Generic user-authorized OAuth connections (e.g. Google Cloud Console APIs).

Stores per-profile OAuth client + token material under
``get_alice_home()/connections/<provider>.json`` (mode 0600) using only the
stdlib. Tokens are never returned in model-visible tool output: skills and
scripts call :meth:`ConnectionStore.access_token` internally.

The flow matches the existing ``google-workspace`` skill (Desktop OAuth
client, localhost:1 redirect with manual code paste for headless sessions),
so Google Cloud Console credentials already created for that skill work here.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

from alice_constants import get_alice_home

GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_REVOKE_URL = "https://oauth2.googleapis.com/revoke"
REDIRECT_URI = "http://localhost:1"

# Least-privilege capability -> scope map. Callers request only what they need.
GOOGLE_CAPABILITIES: Dict[str, List[str]] = {
    "gmail_read": ["https://www.googleapis.com/auth/gmail.readonly"],
    "gmail_send": ["https://www.googleapis.com/auth/gmail.send"],
    "calendar": ["https://www.googleapis.com/auth/calendar"],
    "drive_read": ["https://www.googleapis.com/auth/drive.readonly"],
    "drive": ["https://www.googleapis.com/auth/drive"],
    "sheets": ["https://www.googleapis.com/auth/spreadsheets"],
    "docs": ["https://www.googleapis.com/auth/documents"],
    "contacts_read": ["https://www.googleapis.com/auth/contacts.readonly"],
    "bigquery": ["https://www.googleapis.com/auth/bigquery"],
    "cloud_run": ["https://www.googleapis.com/auth/cloud-platform"],
    "logging_read": ["https://www.googleapis.com/auth/logging.read"],
    "storage_read": ["https://www.googleapis.com/auth/devstorage.read_only"],
    "storage": ["https://www.googleapis.com/auth/devstorage.full_control"],
}

PROVIDERS: Dict[str, Dict[str, Any]] = {
    "google": {
        "auth_url": GOOGLE_AUTH_URL,
        "token_url": GOOGLE_TOKEN_URL,
        "revoke_url": GOOGLE_REVOKE_URL,
        "capabilities": GOOGLE_CAPABILITIES,
        "console_url": "https://console.cloud.google.com/apis/credentials",
    },
}


def resolve_scopes(provider: str, capabilities: Iterable[str]) -> List[str]:
    """Map capability names to OAuth scopes (deduplicated, order-preserving)."""
    if provider not in PROVIDERS:
        raise ValueError(f"Unsupported connection provider: {provider}")
    cap_map = PROVIDERS[provider]["capabilities"]
    scopes: List[str] = []
    for cap in capabilities:
        cap = cap.strip().lower()
        if cap == "all":
            for s in cap_map.values():
                for item in s:
                    if item not in scopes:
                        scopes.append(item)
            continue
        if cap not in cap_map:
            raise ValueError(
                f"Unknown capability '{cap}' for {provider}. "
                f"Valid: {', '.join(sorted(cap_map)) + ', all'}"
            )
        for item in cap_map[cap]:
            if item not in scopes:
                scopes.append(item)
    return scopes


def _pkce() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(
        hashlib.sha256(verifier.encode("ascii")).digest()
    ).rstrip(b"=").decode("ascii")
    return verifier, challenge


def _write_private(path: Path, data: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    os.chmod(path.parent, 0o700)
    fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2, ensure_ascii=False)
    os.chmod(path, 0o600)


def _read_private(path: Path) -> Dict[str, Any]:
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _post_form(url: str, fields: Dict[str, str]) -> Dict[str, Any]:
    body = urllib.parse.urlencode(fields).encode("utf-8")
    req = urllib.request.Request(
        url, data=body, headers={"Content-Type": "application/x-www-form-urlencoded"}
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))


class ConnectionStore:
    """Per-profile OAuth connection store with PKCE and token refresh."""

    def __init__(self, provider: str):
        if provider not in PROVIDERS:
            raise ValueError(f"Unsupported connection provider: {provider}")
        self.provider = provider
        self.spec = PROVIDERS[provider]
        root = get_alice_home() / "connections"
        self.path = root / f"{provider}.json"
        self.pending_path = root / f"{provider}.pending.json"

    def configure_client_secret(self, path: str) -> Dict[str, Any]:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
        installed = raw.get("installed") or raw.get("web") or raw
        client_id = installed.get("client_id")
        client_secret = installed.get("client_secret", "")
        if not client_id:
            raise ValueError("client_secret.json has no client_id")
        data = _read_private(self.path)
        data["client_id"] = client_id
        data["client_secret"] = client_secret
        _write_private(self.path, data)
        return {"client_id": client_id, "configured": True}

    def status(self) -> Dict[str, Any]:
        data = _read_private(self.path)
        token = data.get("token") or {}
        expires_at = float(token.get("expires_at", 0) or 0)
        return {
            "provider": self.provider,
            "client_configured": bool(data.get("client_id")),
            "authorized": bool(token.get("access_token") or token.get("refresh_token")),
            "scopes": data.get("granted_scopes", []),
            "expires_at": expires_at,
            "expired": bool(expires_at and expires_at <= time.time() + 60),
        }

    def authorization_url(self, capabilities: Iterable[str]) -> Dict[str, Any]:
        data = _read_private(self.path)
        client_id = data.get("client_id")
        if not client_id:
            raise RuntimeError(
                f"No OAuth client configured for {self.provider}. "
                f"Create a Desktop OAuth client at {self.spec['console_url']} "
                "and run `alice connect setup <provider> --client-secret PATH`."
            )
        scopes = resolve_scopes(self.provider, capabilities)
        if not scopes:
            raise ValueError("At least one capability is required")
        verifier, challenge = _pkce()
        state = secrets.token_urlsafe(16)
        params = {
            "client_id": client_id,
            "redirect_uri": REDIRECT_URI,
            "response_type": "code",
            "scope": " ".join(scopes),
            "state": state,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "access_type": "offline",
            "prompt": "consent",
        }
        url = self.spec["auth_url"] + "?" + urllib.parse.urlencode(params)
        _write_private(self.pending_path, {
            "verifier": verifier,
            "state": state,
            "scopes": scopes,
            "created_at": time.time(),
        })
        return {"auth_url": url, "scopes": scopes, "state": state}

    def exchange_code(self, code_or_url: str) -> Dict[str, Any]:
        pending = _read_private(self.pending_path)
        if not pending.get("verifier"):
            raise RuntimeError("No pending authorization; run `alice connect auth-url` first")
        text = (code_or_url or "").strip()
        parsed = urllib.parse.urlparse(text)
        qs = urllib.parse.parse_qs(parsed.query)
        code = (qs.get("code") or [text])[0].strip()
        if not code:
            raise ValueError("No authorization code found in input")
        if qs.get("state") and qs["state"][0] != pending.get("state"):
            raise ValueError("OAuth state mismatch — restart the authorization flow")

        data = _read_private(self.path)
        fields = {
            "code": code,
            "client_id": data["client_id"],
            "redirect_uri": REDIRECT_URI,
            "grant_type": "authorization_code",
            "code_verifier": pending["verifier"],
        }
        if data.get("client_secret"):
            fields["client_secret"] = data["client_secret"]
        token = _post_form(self.spec["token_url"], fields)
        self._save_token(token, pending.get("scopes", []))
        self.pending_path.unlink(missing_ok=True)
        return self.status()

    def _save_token(self, token: Dict[str, Any], scopes: List[str]) -> None:
        data = _read_private(self.path)
        saved = dict(token)
        saved["expires_at"] = time.time() + float(token.get("expires_in", 3600))
        data["token"] = saved
        data["granted_scopes"] = scopes
        _write_private(self.path, data)

    def access_token(self, capabilities: Iterable[str] = ()) -> Optional[str]:
        """Return a valid access token, refreshing if expired.

        Raises PermissionError if the granted scopes don't cover the requested
        capabilities, so least-privilege is enforced on use, not just at setup.
        """
        data = _read_private(self.path)
        token = data.get("token") or {}
        needed = resolve_scopes(self.provider, capabilities) if capabilities else []
        granted = set(data.get("granted_scopes") or [])
        missing = [s for s in needed if s not in granted]
        if missing:
            raise PermissionError(
                f"Connection '{self.provider}' is missing scopes: {', '.join(missing)}. "
                f"Re-authorize with `alice connect auth-url {self.provider} --capabilities ...`."
            )
        expires_at = float(token.get("expires_at", 0) or 0)
        if token.get("access_token") and (not expires_at or expires_at > time.time() + 60):
            return token["access_token"]
        refresh = token.get("refresh_token")
        if not refresh:
            return None
        fields = {
            "client_id": data["client_id"],
            "refresh_token": refresh,
            "grant_type": "refresh_token",
        }
        if data.get("client_secret"):
            fields["client_secret"] = data["client_secret"]
        fresh = _post_form(self.spec["token_url"], fields)
        fresh.setdefault("refresh_token", refresh)
        self._save_token(fresh, data.get("granted_scopes") or [])
        return fresh.get("access_token")

    def revoke(self) -> bool:
        data = _read_private(self.path)
        token = data.get("token") or {}
        refresh = token.get("refresh_token") or token.get("access_token")
        self.path.unlink(missing_ok=True)
        self.pending_path.unlink(missing_ok=True)
        if not refresh:
            return True
        try:
            req = urllib.request.Request(
                self.spec["revoke_url"],
                data=urllib.parse.urlencode({"token": refresh}).encode("utf-8"),
                headers={"Content-Type": "application/x-www-form-urlencoded"},
            )
            with urllib.request.urlopen(req, timeout=10):
                return True
        except Exception:
            return True  # local credentials already removed
