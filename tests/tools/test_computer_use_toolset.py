"""computer_use is in the coding toolset and its visibility is electable."""

from __future__ import annotations

from unittest.mock import patch

import pytest

from toolsets import TOOLSETS


@pytest.fixture(autouse=True)
def _assume_computer_use_host(monkeypatch):
    """Hermetic availability: CI runners are headless with no compositor."""
    from tools.computer_use import wayland_backend as wb

    monkeypatch.setattr(wb, "wayland_backend_available", lambda: True)


@pytest.fixture(autouse=True)
def _clear_tool_defs_cache():
    import model_tools

    model_tools._tool_defs_cache.clear()
    yield
    model_tools._tool_defs_cache.clear()


def test_coding_toolset_includes_computer_use():
    assert "computer_use" in TOOLSETS["coding"]["tools"]


def test_deferred_by_default_lists_computer_use_in_catalog():
    from model_tools import get_last_deferred_tool_names, get_tool_definitions

    with patch(
        "alice_cli.config.load_config",
        return_value={"computer_use": {"expose": "deferred"}},
    ):
        defs = get_tool_definitions(enabled_toolsets=["coding"], quiet_mode=True)
        names = [d["function"]["name"] for d in defs]
        assert "computer_use" not in names
        assert "computer_use" in get_last_deferred_tool_names()
        assert "tool_search" in names


def test_expose_always_keeps_computer_use_in_schema():
    from model_tools import get_last_deferred_tool_names, get_tool_definitions

    with patch(
        "alice_cli.config.load_config",
        return_value={"computer_use": {"expose": "always"}},
    ):
        defs = get_tool_definitions(enabled_toolsets=["coding"], quiet_mode=True)
        names = [d["function"]["name"] for d in defs]
        assert "computer_use" in names
        assert "computer_use" not in get_last_deferred_tool_names()


def test_deferred_prompt_tells_model_to_search_first():
    from run_agent import AIAgent
    from agent.system_prompt import build_system_prompt

    with patch(
        "alice_cli.config.load_config",
        return_value={"computer_use": {"expose": "deferred"}},
    ):
        agent = AIAgent(
            model="deepseek-v4.1-flash",
            provider="opencode-go",
            base_url="https://opencode.ai/zen/go/v1",
            api_key="x",
            quiet_mode=True,
            platform="tui",
            enabled_toolsets=["coding"],
            skip_context_files=True,
            skip_memory=True,
        )
        prompt = build_system_prompt(agent)

    assert "# Computer Use (deferred)" in prompt
    assert "tool_search(query='computer use')" in prompt
    assert "tool_call(name='computer_use'" in prompt
