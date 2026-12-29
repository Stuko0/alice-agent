"""Direct Bot Framework REST transport for the Microsoft Teams adapter.

Replaces the heavy ``microsoft-teams-apps`` SDK (FastAPI/uvicorn +
microsoft-teams-api tree) with ``aiohttp`` (already a core messaging dep):

* Inbound: ``POST /api/messages`` Bot Framework Activity JSON normalized into
  the duck-typed context expected by ``TeamsAdapter._on_message``.
* Outbound: OAuth2 ``client_credentials`` token from Microsoft Entra ID plus
  ``POST {service_url}v3/conversations/{chat_id}/activities`` for text,
  typing and adaptive-card activities.

SSRF protection: ``service_url`` must be HTTPS on the Bot Framework host
allowlist, and conversation IDs are restricted to the documented charset.
"""

from __future__ import annotations

import logging
import re
import time
from types import SimpleNamespace
from typing import Any, Dict, Optional

import aiohttp

logger = logging.getLogger(__name__)

DEFAULT_SERVICE_URL = "https://smba.trafficmanager.net/teams/"
ALLOWED_SERVICE_HOSTS = frozenset({
    "smba.trafficmanager.net",
    "smba.trafficmanager.cn",
    "apis.skype.com",
    "directline.botframework.com",
})
CONV_ID_RE = re.compile(r"^[A-Za-z0-9:@\-_.]+$")
TOKEN_SCOPE = "https://api.botframework.com/.default"


def validate_service_url(raw: str) -> str:
    url = (raw or DEFAULT_SERVICE_URL).strip()
    if not url.endswith("/"):
        url += "/"
    parsed = __import__("urllib.parse", fromlist=["urlparse"]).urlparse(url)
    if parsed.scheme != "https" or parsed.hostname not in ALLOWED_SERVICE_HOSTS:
        raise ValueError(f"Teams service URL host is not allowlisted: {url}")
    return url


def validate_conversation_id(chat_id: str) -> str:
    chat_id = str(chat_id or "").strip()
    if not chat_id or not CONV_ID_RE.match(chat_id):
        raise ValueError("Invalid Bot Framework conversation ID")
    return chat_id


def normalize_activity(payload: Dict[str, Any], bot_id: str = "") -> SimpleNamespace:
    """Wrap raw Bot Framework Activity JSON in the adapter's context shape."""
    if not isinstance(payload, dict):
        raise ValueError("Activity payload must be a JSON object")
    activity = payload.get("activity") if isinstance(payload.get("activity"), dict) else payload
    from_raw = activity.get("from") or {}
    conv_raw = activity.get("conversation") or {}
    recipient_raw = activity.get("recipient") or {}

    from_obj = SimpleNamespace(
        id=str(from_raw.get("id") or ""),
        name=str(from_raw.get("name") or ""),
        aad_object_id=from_raw.get("aadObjectId"),
    )
    conv_obj = SimpleNamespace(
        id=validate_conversation_id(str(conv_raw.get("id") or "")),
        name=conv_raw.get("name"),
        conversation_type=conv_raw.get("conversationType"),
        tenant_id=conv_raw.get("tenantId"),
    )
    attachments = [
        SimpleNamespace(
            content_url=att.get("contentUrl"),
            content_type=att.get("contentType"),
            name=att.get("name"),
            content=att.get("content"),
        )
        for att in (activity.get("attachments") or [])
        if isinstance(att, dict)
    ]
    act_obj = SimpleNamespace(
        id=str(activity.get("id") or ""),
        type=str(activity.get("type") or "message"),
        text=activity.get("text") or "",
        from_=from_obj,
        conversation=conv_obj,
        recipient=SimpleNamespace(id=str(recipient_raw.get("id") or "")),
        attachments=attachments,
        channel_id=activity.get("channelId"),
        service_url=activity.get("serviceUrl"),
        reply_to_id=(activity.get("replyToId") or ""),
        value=activity.get("value"),
    )
    conv_ref = {
        "activityId": act_obj.id,
        "serviceUrl": activity.get("serviceUrl") or "",
        "channelId": activity.get("channelId") or "",
        "from": from_raw,
        "conversation": conv_raw,
        "recipient": recipient_raw,
    }
    return SimpleNamespace(
        activity=act_obj,
        conversation_ref=conv_ref,
        bot_id=bot_id,
    )


class TeamsRestClient:
    """Minimal Bot Framework REST client with cached OAuth tokens."""

    def __init__(
        self,
        client_id: str,
        client_secret: str,
        tenant_id: str,
        service_url: str = DEFAULT_SERVICE_URL,
        *,
        session: Optional[aiohttp.ClientSession] = None,
    ) -> None:
        if not (client_id and client_secret and tenant_id):
            raise ValueError("TEAMS_CLIENT_ID, TEAMS_CLIENT_SECRET and TEAMS_TENANT_ID are required")
        validate_conversation_id(tenant_id)
        self.client_id = client_id
        self.client_secret = client_secret
        self.tenant_id = tenant_id
        self.service_url = validate_service_url(service_url)
        self._session = session
        self._owns_session = session is None
        self._token: str = ""
        self._token_expiry: float = 0.0

    async def _get_session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession()
            self._owns_session = True
        return self._session

    async def get_token(self) -> str:
        if self._token and time.monotonic() < self._token_expiry:
            return self._token
        session = await self._get_session()
        url = f"https://login.microsoftonline.com/{self.tenant_id}/oauth2/v2.0/token"
        async with session.post(
            url,
            data={
                "grant_type": "client_credentials",
                "client_id": self.client_id,
                "client_secret": self.client_secret,
                "scope": TOKEN_SCOPE,
            },
            timeout=aiohttp.ClientTimeout(total=15),
        ) as resp:
            resp.raise_for_status()
            payload = await resp.json()
        token = str(payload.get("access_token") or "")
        if not token:
            raise RuntimeError("Teams OAuth token response missing access_token")
        self._token = token
        self._token_expiry = time.monotonic() + max(60, int(payload.get("expires_in") or 3600) - 120)
        return token

    async def send_activity(
        self,
        chat_id: str,
        *,
        text: str = "",
        reply_to: Optional[str] = None,
        channel_data: Optional[Dict[str, Any]] = None,
        attachments: Optional[list[Dict[str, Any]]] = None,
        activity_type: str = "message",
    ) -> Optional[str]:
        chat_id = validate_conversation_id(chat_id)
        token = await self.get_token()
        activity: Dict[str, Any] = {
            "type": activity_type,
            "text": text,
            "textFormat": "markdown",
        }
        if reply_to:
            activity["replyToId"] = reply_to
        if channel_data is not None:
            activity["channelData"] = channel_data
        if attachments is not None:
            activity["attachments"] = attachments
        url = f"{self.service_url}v3/conversations/{chat_id}/activities"
        session = await self._get_session()
        async with session.post(
            url,
            json=activity,
            headers={"Authorization": f"Bearer {token}"},
            timeout=aiohttp.ClientTimeout(total=30),
        ) as resp:
            resp.raise_for_status()
            payload = await resp.json()
            return str(payload.get("id") or "") or None

    async def send_typing(self, chat_id: str) -> None:
        await self.send_activity(chat_id, activity_type="typing")

    async def close(self) -> None:
        if self._owns_session and self._session and not self._session.closed:
            await self._session.close()
            self._session = None
