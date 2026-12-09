"""Health, intake telemetry and config bridging for the WhatsApp adapter.

These cover the failure modes that produced a silently dead WhatsApp channel:
the adapter claimed to be connected while its poll task was gone, intake
policy drops left no trace, and behavioral settings only existed in .env.
"""

from __future__ import annotations

import os

from gateway.config import Platform, PlatformConfig


def _make_adapter(**extra):
    from plugins.platforms.whatsapp.adapter import WhatsAppAdapter

    adapter = object.__new__(WhatsAppAdapter)
    adapter.platform = Platform.WHATSAPP
    adapter.config = PlatformConfig(enabled=True, extra=extra)
    adapter._dm_policy = str(extra.get("dm_policy", "open")).strip().lower()
    adapter._allow_from = WhatsAppAdapter._coerce_allow_list(extra.get("allow_from"))
    adapter._group_policy = str(extra.get("group_policy", "open")).strip().lower()
    adapter._group_allow_from = WhatsAppAdapter._coerce_allow_list(
        extra.get("group_allow_from")
    )
    adapter._mention_patterns = adapter._compile_mention_patterns()
    adapter._whatsapp_stats = {"pulled": 0, "accepted": 0, "dropped": 0, "drops": {}}
    adapter._last_health = {"status": "connected"}
    return adapter


class _Task:
    def __init__(self, done: bool):
        self._done = done

    def done(self) -> bool:
        return self._done


def test_is_connected_is_false_without_a_live_poll_task():
    adapter = _make_adapter()
    adapter._running = True
    adapter._poll_task = _Task(done=True)
    assert adapter.is_connected is False


def test_is_connected_follows_bridge_health():
    adapter = _make_adapter()
    adapter._running = True
    adapter._poll_task = _Task(done=False)
    adapter._last_health = {"status": "disconnected"}
    assert adapter.is_connected is False

    adapter._last_health = {"status": "connected"}
    assert adapter.is_connected is True


def test_is_connected_requires_running():
    adapter = _make_adapter()
    adapter._running = False
    adapter._poll_task = _Task(done=False)
    assert adapter.is_connected is False


def test_group_policy_drop_is_counted():
    adapter = _make_adapter(group_policy="allowlist", group_allow_from=["111@g.us"])
    data = {"isGroup": True, "chatId": "222@g.us", "body": "hello"}
    assert adapter._should_process_message(data) is False
    assert adapter._whatsapp_stats["drops"]["group_not_allowed"] == 1


def test_dm_policy_drop_is_counted():
    adapter = _make_adapter(dm_policy="disabled")
    data = {"isGroup": False, "senderId": "333@s.whatsapp.net", "body": "hello"}
    assert adapter._should_process_message(data) is False
    assert adapter._whatsapp_stats["drops"]["dm_not_allowed"] == 1


def test_mention_required_drop_is_counted():
    adapter = _make_adapter(require_mention=True)
    data = {
        "isGroup": True,
        "chatId": "444@g.us",
        "body": "no trigger here",
        "mentionedIds": [],
        "botIds": ["555@s.whatsapp.net"],
    }
    assert adapter._should_process_message(data) is False
    assert adapter._whatsapp_stats["drops"]["mention_required"] == 1


def test_yaml_config_bridges_mode_and_agent_group(monkeypatch):
    from plugins.platforms.whatsapp.adapter import _apply_yaml_config

    for key in (
        "WHATSAPP_MODE",
        "WHATSAPP_AGENT_GROUP",
        "WHATSAPP_AGENT_GROUP_JID",
        "WHATSAPP_DEBUG",
        "WHATSAPP_REPLY_PREFIX",
    ):
        monkeypatch.delenv(key, raising=False)

    _apply_yaml_config(
        {},
        {
            "mode": "bot",
            "agent_group": "Alice Agent",
            "agent_group_jid": "120363430579268747@g.us",
            "debug": True,
            "reply_prefix": "Alice",
        },
    )

    assert os.environ["WHATSAPP_MODE"] == "bot"
    assert os.environ["WHATSAPP_AGENT_GROUP"] == "Alice Agent"
    assert os.environ["WHATSAPP_AGENT_GROUP_JID"] == "120363430579268747@g.us"
    assert os.environ["WHATSAPP_DEBUG"] == "true"
    assert os.environ["WHATSAPP_REPLY_PREFIX"] == "Alice"


def test_yaml_config_does_not_override_env(monkeypatch):
    from plugins.platforms.whatsapp.adapter import _apply_yaml_config

    monkeypatch.setenv("WHATSAPP_MODE", "self-chat")
    _apply_yaml_config({}, {"mode": "bot"})
    assert os.environ["WHATSAPP_MODE"] == "self-chat"
