"""Tests for the declarative memory-provider registry."""

from alice_cli.memory_providers import (
    KIND_SECRET,
    KIND_TEXT,
    get_memory_provider,
)


def test_mcp_is_declared():
    provider = get_memory_provider("mcp")

    assert provider is not None
    assert provider.label == "External Memory MCP Server"
    assert {field.key for field in provider.fields} == {"url", "server_name", "auth_token"}
    fields = {field.key: field for field in provider.fields}
    assert fields["url"].kind == KIND_TEXT
    assert fields["server_name"].kind == KIND_TEXT
    assert fields["auth_token"].kind == KIND_SECRET
    assert fields["auth_token"].env_key == "MCP_MEMORY_AUTH_TOKEN"


def test_unknown_provider_is_none():
    assert get_memory_provider("builtin") is None
    assert get_memory_provider("hindsight") is None
