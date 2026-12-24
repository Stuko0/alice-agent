"""Regression tests for OpenCode /v1 stripping during /model switch.

When switching to an Anthropic-routed OpenCode model mid-session (e.g.
``/model minimax-m2.7`` on opencode-go, or ``/model claude-sonnet-4-6``
on opencode-zen), the resolved base_url must have its trailing ``/v1``
stripped before being handed to the Anthropic SDK.

Without the strip, the SDK prepends its own ``/v1/messages`` path and
requests hit ``https://opencode.ai/zen/go/v1/v1/messages`` — a double
``/v1`` that returns OpenCode's website 404 page with HTML body.

``alice_cli.runtime_provider.resolve_runtime_provider`` already strips
``/v1`` at fresh agent init (PR #4918), but the ``/model`` mid-session
switch path in ``alice_cli.model_switch.switch_model`` was missing the
same logic — these tests guard against that regression.
"""

from unittest.mock import patch

import pytest

from alice_cli.model_switch import switch_model


_MOCK_VALIDATION = {
    "accepted": True,
    "persist": True,
    "recognized": True,
    "message": None,
}


def _run_opencode_switch(
    raw_input: str,
    current_provider: str,
    current_model: str,
    current_base_url: str,
    explicit_provider: str = "",
    runtime_base_url: str = "",
):
    """Run switch_model with OpenCode mocks and return the result.

    runtime_base_url defaults to current_base_url; tests can override it
    to simulate the credential resolver returning a base_url different
    from the session's current one.
    """
    effective_runtime_base = runtime_base_url or current_base_url
    with (
        patch("alice_cli.model_switch.resolve_alias", return_value=None),
        patch("alice_cli.model_switch.list_provider_models", return_value=[]),
        patch(
            "alice_cli.runtime_provider.resolve_runtime_provider",
            return_value={
                "api_key": "sk-opencode-fake",
                "base_url": effective_runtime_base,
                "api_mode": "chat_completions",
            },
        ),
        patch(
            "alice_cli.models.validate_requested_model",
            return_value=_MOCK_VALIDATION,
        ),
        patch("alice_cli.model_switch.get_model_info", return_value=None),
        patch("alice_cli.model_switch.get_model_capabilities", return_value=None),
        patch("alice_cli.models.detect_provider_for_model", return_value=None),
    ):
        return switch_model(
            raw_input=raw_input,
            current_provider=current_provider,
            current_model=current_model,
            current_base_url=current_base_url,
            current_api_key="sk-opencode-fake",
            explicit_provider=explicit_provider,
        )




class TestOpenCodeZenV1Strip:
    """OpenCode Zen: ``/model claude-*`` must strip /v1."""

    def test_switch_to_claude_sonnet_strips_v1(self):
        """Gemini → Claude on opencode-zen: /v1 stripped."""
        result = _run_opencode_switch(
            raw_input="claude-sonnet-4-6",
            current_provider="opencode-zen",
            current_model="gemini-3-flash",
            current_base_url="https://opencode.ai/zen/v1",
        )

        assert result.success
        assert result.api_mode == "anthropic_messages"
        assert result.base_url == "https://opencode.ai/zen"

    def test_switch_to_gemini_leaves_v1_intact(self):
        """Gemini on opencode-zen stays on chat_completions with /v1."""
        result = _run_opencode_switch(
            raw_input="gemini-3-flash",
            current_provider="opencode-zen",
            current_model="claude-sonnet-4-6",
            current_base_url="https://opencode.ai/zen",  # stripped from previous Claude
            runtime_base_url="https://opencode.ai/zen/v1",
        )

        assert result.success
        assert result.api_mode == "chat_completions"
        assert result.base_url == "https://opencode.ai/zen/v1"

    def test_switch_to_gpt_uses_codex_responses_keeps_v1(self):
        """GPT on opencode-zen uses codex_responses api_mode — /v1 kept."""
        result = _run_opencode_switch(
            raw_input="gpt-5.4",
            current_provider="opencode-zen",
            current_model="claude-sonnet-4-6",
            current_base_url="https://opencode.ai/zen",
            runtime_base_url="https://opencode.ai/zen/v1",
        )

        assert result.success
        assert result.api_mode == "codex_responses"
        assert result.base_url == "https://opencode.ai/zen/v1"





