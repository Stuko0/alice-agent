"""Generic MCP/HTTP memory adapter (replaces in-tree provider plugins)."""

import json
from unittest.mock import patch

from agent.mcp_memory_provider import MCPMemoryProvider


class _FakeResponse:
    def __init__(self, payload, headers=None):
        self.text = json.dumps(payload)
        self.headers = headers or {}
        self.content = self.text.encode()

    def raise_for_status(self):
        pass


class _FakeClient:
    all_calls = []

    def __init__(self, **kw):
        self.calls = _FakeClient.all_calls

    def post(self, url, json=None, headers=None):
        self.calls.append((url, json))
        method = (json or {}).get("method")
        params = (json or {}).get("params") or {}
        if method == "initialize":
            return _FakeResponse({"result": {"protocolVersion": "2024-11-05"}})
        if method == "tools/call":
            name = params.get("name")
            if name == "memory_search":
                return _FakeResponse({"result": {"content": [{"type": "text", "text": "recalled fact"}]}})
            if name == "memory_store":
                return _FakeResponse({"result": {"content": [{"type": "text", "text": "stored"}]}})
            if name == "get_context":
                return _FakeResponse({"result": {"content": [{"type": "text", "text": "context block"}]}})
        raise AssertionError(f"unexpected MCP call: {method} {params}")

    def close(self):
        pass


def test_mcp_memory_availability_gated_by_proxy():
    assert MCPMemoryProvider({"url": ""}).is_available() is False
    assert MCPMemoryProvider({"url": "http://192.168.1.5/mcp"}).is_available() is False
    assert MCPMemoryProvider({"url": "https://memory.example.com/mcp"}).is_available() is True


def test_mcp_memory_lifecycle():
    provider = MCPMemoryProvider({"url": "https://memory.example.com/mcp"})
    _FakeClient.all_calls = []
    with patch("agent.mcp_memory_provider.httpx.Client", _FakeClient):
        provider.initialize("sess-1")
        assert provider.prefetch("what did I study?") == "recalled fact"
        provider.sync_turn("hello", "hi")
        assert provider.get_context() == "context block"
        assert provider.get_tool_schemas() == []
        assert provider.name == "mcp"
        calls = list(_FakeClient.all_calls)
        provider.shutdown()
    assert calls[0][1]["method"] == "initialize"
    assert any(c[1].get("params", {}).get("name") == "memory_store" for c in calls)


def test_plugin_loader_exposes_generic_mcp_adapter():
    from plugins.memory import discover_memory_providers, load_memory_provider

    names = {n for n, _d, _a in discover_memory_providers()}
    assert "mcp" in names
    with patch("agent.mcp_memory_provider.MCPMemoryProvider.is_available", lambda self: True):
        provider = load_memory_provider("mcp")
    assert provider is not None and provider.name == "mcp"
