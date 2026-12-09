"""Tests for ``alice whatsapp status`` runtime diagnostics."""

from __future__ import annotations

import json

import pytest

from alice_cli import whatsapp_status


def _health(**overrides):
    base = {
        "status": "connected",
        "mode": "self-chat",
        "queueLength": 0,
        "agentGroup": {
            "name": "Alice Agent",
            "jid": "120363430579268747@g.us",
            "source": "config-jid",
            "matches": [],
        },
        "stats": {
            "received": 3,
            "queued": 1,
            "delivered": 1,
            "dropped": 0,
            "droppedReasons": {},
            "lastInboundAt": "2026-12-07T15:00:00Z",
            "reconnects": 2,
            "lastDisconnectReason": 500,
        },
    }
    base.update(overrides)
    return base


@pytest.fixture
def status_env(monkeypatch):
    monkeypatch.setattr(whatsapp_status, "_bridge_port", lambda: 3000)
    monkeypatch.setattr(whatsapp_status, "_gateway_platform_state", lambda: {})
    monkeypatch.setattr(
        whatsapp_status,
        "_configured_group_allowlist",
        lambda: ["120363430579268747@g.us"],
    )
    return monkeypatch


def test_healthy_status_has_no_warnings(status_env):
    status_env.setattr(whatsapp_status, "_fetch_health", lambda port, timeout=3.0: _health())
    status = whatsapp_status.collect_status()
    assert status["warnings"] == []
    assert status["health"]["agentGroup"]["jid"] == "120363430579268747@g.us"


def test_unreachable_bridge_is_a_warning(status_env):
    status_env.setattr(whatsapp_status, "_fetch_health", lambda port, timeout=3.0: None)
    status = whatsapp_status.collect_status()
    assert any("no responde" in w for w in status["warnings"])


def test_recreated_group_not_in_allowlist_is_flagged(status_env):
    status_env.setattr(
        whatsapp_status,
        "_fetch_health",
        lambda port, timeout=3.0: _health(
            agentGroup={
                "name": "Alice Agent",
                "jid": "999999999999999@g.us",
                "source": "name",
                "matches": [],
            }
        ),
    )
    status = whatsapp_status.collect_status()
    assert any("group_allow_from" in w for w in status["warnings"])


def test_drops_are_surfaced_with_reasons(status_env):
    health = _health()
    health["stats"]["received"] = 10
    health["stats"]["delivered"] = 4
    health["stats"]["dropped"] = 6
    health["stats"]["droppedReasons"] = {"group_not_agent_group": 6}
    health["stats"]["droppedRelevant"] = 6
    health["stats"]["droppedRelevantReasons"] = {"group_not_agent_group": 6}
    status_env.setattr(whatsapp_status, "_fetch_health", lambda port, timeout=3.0: health)
    status = whatsapp_status.collect_status()
    assert any("group_not_agent_group" in w for w in status["warnings"])


def test_reconnect_storm_is_flagged(status_env):
    health = _health()
    health["stats"]["reconnects"] = 250
    status_env.setattr(whatsapp_status, "_fetch_health", lambda port, timeout=3.0: health)
    status = whatsapp_status.collect_status()
    assert any("Reconexiones" in w for w in status["warnings"])


def test_format_status_is_human_readable(status_env):
    health = _health()
    text = whatsapp_status.format_status(
        {
            "port": 3000,
            "health": health,
            "gateway": {"state": "connected", "updated_at": "now"},
            "configured_group_allowlist": ["120363430579268747@g.us"],
            "warnings": [],
        }
    )
    assert "WhatsApp (Baileys)" in text
    assert "connected" in text
    assert "120363430579268747@g.us" in text


def test_cmd_status_exit_codes(status_env):
    status_env.setattr(whatsapp_status, "_fetch_health", lambda port, timeout=3.0: _health())

    class Args:
        json = True

    assert whatsapp_status.cmd_whatsapp_status(Args()) == 0
    status_env.setattr(whatsapp_status, "_fetch_health", lambda port, timeout=3.0: None)
    assert whatsapp_status.cmd_whatsapp_status(Args()) == 1
