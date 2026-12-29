"""Teams direct Bot Framework REST transport (no microsoft-teams-apps SDK)."""

import asyncio
from unittest.mock import AsyncMock, patch

import pytest

from plugins.platforms.teams import rest_transport as rt


def test_service_url_allowlist():
    assert rt.validate_service_url("https://smba.trafficmanager.net/teams") == "https://smba.trafficmanager.net/teams/"
    with pytest.raises(ValueError, match="not allowlisted"):
        rt.validate_service_url("https://evil.example.com/")
    with pytest.raises(ValueError):
        rt.validate_conversation_id("bad/../id")


def test_normalize_activity_exposes_adapter_shape():
    payload = {
        "type": "message",
        "id": "act-1",
        "text": "<at>Alice</at> hello",
        "from": {"id": "29:user", "aadObjectId": "aad-1", "name": "Stuko"},
        "conversation": {"id": "19:conv@thread.tacv2", "conversationType": "groupChat"},
        "recipient": {"id": "28:bot"},
        "serviceUrl": "https://smba.trafficmanager.net/teams/",
        "channelId": "msteams",
    }
    ctx = rt.normalize_activity(payload, bot_id="28:bot")
    assert ctx.activity.id == "act-1"
    assert ctx.activity.from_.aad_object_id == "aad-1"
    assert ctx.activity.conversation.conversation_type == "groupChat"
    assert ctx.conversation_ref["serviceUrl"] == payload["serviceUrl"]
    assert ctx.bot_id == "28:bot"


@pytest.mark.asyncio
async def test_rest_client_caches_token_and_posts_activity():
    posted = []

    class _Resp:
        status = 200

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        def raise_for_status(self):
            pass

        async def json(self):
            return {"access_token": "tok-1", "expires_in": 3600, "id": "sent-1"}

    class _Session:
        closed = False

        def post(self, url, json=None, data=None, headers=None, timeout=None):
            posted.append((url, json, data, headers))
            return _Resp()

        async def close(self):
            self.closed = True

    session = _Session()
    client = rt.TeamsRestClient("cid", "secret", "tid", session=session)
    event_id = await client.send_activity("19:conv@thread.tacv2", text="hello", reply_to="act-1")
    assert event_id == "sent-1"
    assert len(posted) == 2  # token + activity
    token_url, _, token_data, _ = posted[0]
    assert "oauth2/v2.0/token" in token_url
    assert token_data["scope"] == rt.TOKEN_SCOPE
    act_url, act_body, _, act_headers = posted[1]
    assert act_url.endswith("/v3/conversations/19:conv@thread.tacv2/activities")
    assert act_body["text"] == "hello"
    assert act_body["replyToId"] == "act-1"
    assert act_headers["Authorization"] == "Bearer tok-1"

    # second call reuses cached token
    await client.send_activity("19:conv@thread.tacv2", text="again")
    assert len(posted) == 3


def test_adapter_uses_rest_transport_when_active():
    from gateway.config import PlatformConfig
    from plugins.platforms.teams.adapter import SendResult, TeamsAdapter

    adapter = TeamsAdapter(PlatformConfig(enabled=True))
    fake_rest = AsyncMock()
    fake_rest.send_activity.return_value = "evt-99"
    adapter._rest = fake_rest
    result = asyncio.run(adapter.send("19:conv@thread.tacv2", "hi"))
    assert isinstance(result, SendResult)
    assert result.success is True
    assert result.message_id == "evt-99"
    fake_rest.send_activity.assert_awaited_once()
