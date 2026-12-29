"""Chat-first WhatsApp gateway behavior: final answer, no tool-log bubbles."""

from gateway.config import Platform
from gateway.display_config import is_chat_first_platform, resolve_display_setting
from gateway.run import _prepare_gateway_status_message


def test_whatsapp_is_chat_first():
    assert is_chat_first_platform("whatsapp") is True
    assert is_chat_first_platform("whatsapp_cloud") is True
    assert is_chat_first_platform("telegram") is False
    assert is_chat_first_platform("discord") is False


def test_chat_first_suppresses_status_chatter_but_keeps_provider_errors():
    """Guardrail / lifecycle messages must not become standalone WhatsApp
    messages; actionable provider-error replies still reach the user.
    """
    assert _prepare_gateway_status_message(
        Platform.WHATSAPP, "lifecycle", "⚠️ Tool guardrail halted terminal: identical_repeat_halt"
    ) is None
    assert _prepare_gateway_status_message(
        Platform.WHATSAPP, "lifecycle", "Session compressed"
    ) is None

    reply = _prepare_gateway_status_message(
        Platform.WHATSAPP,
        "lifecycle",
        "API call failed: provider authentication failed (HTTP 401)",
    )
    assert reply is not None and "Provider authentication failed" in reply

    # Non-chat-first platforms still surface lifecycle status.
    assert _prepare_gateway_status_message(
        Platform.DISCORD, "lifecycle", "⚠️ Tool guardrail halted terminal: identical_repeat_halt"
    ) is not None


def test_verbose_global_config_keeps_whatsapp_quiet_end_to_end():
    """Reproduces the user's config.yaml (display.tool_progress: verbose):
    every intermediate channel is quiet on WhatsApp, while verbose remains
    active on CLI-oriented platforms.
    """
    config = {
        "display": {
            "tool_progress": "verbose",
            "tool_progress_grouping": "accumulate",
            "interim_assistant_messages": True,
            "long_running_notifications": True,
            "busy_ack_detail": True,
        }
    }
    assert resolve_display_setting(config, "whatsapp", "tool_progress") == "off"
    assert resolve_display_setting(config, "whatsapp", "interim_assistant_messages") is False
    assert resolve_display_setting(config, "whatsapp", "long_running_notifications") is False
    assert resolve_display_setting(config, "whatsapp", "busy_ack_detail") is False
    assert resolve_display_setting(config, "whatsapp", "streaming") is False
    assert resolve_display_setting(config, "discord", "tool_progress") == "verbose"


def test_explicit_whatsapp_opt_in_restores_tool_progress():
    config = {
        "display": {
            "tool_progress": "verbose",
            "platforms": {"whatsapp": {"tool_progress": "new"}},
        }
    }
    assert resolve_display_setting(config, "whatsapp", "tool_progress") == "new"
