"""Runaway-token guards for compact/capped free endpoints.

Character-capped endpoints route to small models that can loop on repeated
idempotent tool calls (session 20261225_222333_ca5a6b burned 816k prompt
tokens across 253 API calls, mostly repeated read_file/search_files). Compact
mode must enable tool-loop hard stops, bound iterations and cap goal turns.
"""

from __future__ import annotations

import pytest

import alice_cli.config as config_mod
from run_agent import AIAgent
from tui_gateway import server as tui_server


@pytest.fixture
def fake_config(monkeypatch):
    def _install(cfg):
        monkeypatch.setattr(config_mod, "load_config", lambda: cfg)
        monkeypatch.setattr(tui_server, "_load_cfg", lambda: cfg)
        return cfg

    return _install


def test_compact_mode_enables_hard_stops_and_iteration_cap(fake_config):
    fake_config({
        "model": {
            "provider": "custom",
            "base_url": "https://text.pollinations.ai/openai",
            "max_request_chars": 16000,
        },
        "tool_loop_guardrails": {"warnings_enabled": True, "hard_stop_enabled": False},
    })
    agent = AIAgent(
        base_url="https://text.pollinations.ai/openai",
        api_key="not-needed",
        provider="custom",
        model="openai-fast",
        quiet_mode=True,
        skip_memory=True,
        skip_context_files=True,
    )

    assert agent._lean_prompt is True
    assert agent.max_iterations == 25
    assert agent.iteration_budget.max_total == 25
    assert agent._tool_guardrails.config.hard_stop_enabled is True


def test_normal_mode_keeps_soft_warning_default(fake_config):
    fake_config({
        "tool_loop_guardrails": {"warnings_enabled": True, "hard_stop_enabled": False}
    })
    agent = AIAgent(
        base_url="https://opencode.ai/zen/go/v1",
        api_key="test-key",
        provider="opencode-go",
        model="hy4-flash",
        quiet_mode=True,
        skip_memory=True,
        skip_context_files=True,
    )

    assert agent._lean_prompt is False
    assert agent.max_iterations == 90
    assert agent._tool_guardrails.config.hard_stop_enabled is False


def test_stale_cap_does_not_force_compact_mode_on_other_custom_endpoint(fake_config):
    """Regression for session 20261226_023440_98b4d2: max_request_chars left
    over from Pollinations must not strip tools when the model switches to
    opencode-go (also provider=custom).
    """
    fake_config({
        "model": {
            "provider": "custom",
            "base_url": "https://text.pollinations.ai/openai",
            "api_key": "not-needed",
            "default": "openai-fast",
            "max_request_chars": 16000,
        },
        "tool_loop_guardrails": {"warnings_enabled": True, "hard_stop_enabled": False},
    })
    agent = AIAgent(
        base_url="https://opencode.ai/zen/go/v1",
        api_key="test-key",
        provider="opencode-go",
        model="hy4-flash",
        quiet_mode=True,
        skip_memory=True,
        skip_context_files=True,
    )
    assert agent._lean_prompt is False
    assert agent.max_request_chars is None
    assert agent._compact_mode == "auto"
    assert agent._compact_mode_active is False
    assert len(agent.tools) > 4


def test_explicit_compact_mode_overrides_endpoint(fake_config):
    fake_config({
        "model": {
            "provider": "custom",
            "base_url": "https://opencode.ai/zen/go/v1",
            "max_request_chars": 16000,
            "compact_mode": "on",
        },
        "tool_loop_guardrails": {"warnings_enabled": True, "hard_stop_enabled": False},
    })
    agent = AIAgent(
        base_url="https://opencode.ai/zen/go/v1",
        api_key="test-key",
        provider="opencode-go",
        model="hy4-flash",
        quiet_mode=True,
        skip_memory=True,
        skip_context_files=True,
    )
    assert agent._lean_prompt is True
    assert agent.max_request_chars == 16000
    assert agent._compact_mode == "on"
    assert agent._compact_mode_active is True


def test_goal_turns_capped_in_compact_mode(fake_config):
    fake_config({"goals": {"max_turns": 20}})
    assert tui_server._goal_max_turns(config_mod.load_config()) == 20

    fake_config({
        "goals": {"max_turns": 20},
        "model": {"max_request_chars": 16000},
    })
    assert tui_server._goal_max_turns(config_mod.load_config()) == 5
