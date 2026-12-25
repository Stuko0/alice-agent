"""Regression: AIAgent accepts the desktop workbench callback."""

from __future__ import annotations

import pytest

from run_agent import AIAgent


def test_aiagent_accepts_workbench_callback(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    calls = []

    def callback(action, target=None, mode="keep", activate=True):
        calls.append((action, target, mode, activate))
        return '{"ok": true}'

    agent = AIAgent(
        model="openai/gpt-4.1-mini",
        provider="openrouter",
        api_key="test-key",
        quiet_mode=True,
        workbench_callback=callback,
        skip_memory=True,
        skip_context_files=True,
    )
    assert agent.workbench_callback is callback
    assert agent.workbench_callback("show", "chat", "keep", True) == '{"ok": true}'
    assert calls == [("show", "chat", "keep", True)]
