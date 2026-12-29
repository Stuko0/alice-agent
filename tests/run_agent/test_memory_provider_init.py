"""Regression tests for memory provider selection during AIAgent init."""

from types import SimpleNamespace
from unittest.mock import patch


class RecordingMemoryProvider:
    name = "recording"

    def __init__(self):
        self.init_kwargs = None
        self.init_session_id = None

    def is_available(self):
        return True

    def initialize(self, session_id, **kwargs):
        self.init_session_id = session_id
        self.init_kwargs = dict(kwargs)

    def get_tool_schemas(self):
        return []

    def shutdown(self):
        pass


def test_blank_memory_provider_does_not_auto_enable_mcp(monkeypatch):
    """Blank memory.provider should remain opt-out (no external provider)."""
    cfg = {"memory": {"provider": ""}, "agent": {}}
    monkeypatch.setattr("alice_cli.config.load_config", lambda: cfg)
    monkeypatch.setattr("alice_cli.config.save_config", lambda *a, **kw: None)
    monkeypatch.setattr("agent.model_metadata.get_model_context_length", lambda *a, **kw: 204800)
    monkeypatch.setattr("run_agent.get_tool_definitions", lambda *a, **kw: [])
    monkeypatch.setattr("run_agent.check_toolset_requirements", lambda *a, **kw: {})
    monkeypatch.setattr("run_agent.OpenAI", lambda *a, **kw: object())
    with patch("plugins.memory.load_memory_provider") as load_memory_provider:
        from run_agent import AIAgent
        agent = AIAgent(
            api_key="test-key-1234567890",
            base_url="https://openrouter.ai/api/v1",
            quiet_mode=True,
            skip_context_files=True,
            skip_memory=False,
        )
    assert agent._memory_manager is None
    load_memory_provider.assert_not_called()
