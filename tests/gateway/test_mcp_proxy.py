"""MCP security proxy: SSRF, stdio isolation and tool pinning."""

import pytest

from gateway.mcp_proxy import (
    MCPProxyDenied,
    ProxyPolicy,
    schema_fingerprint,
    validate_remote_url,
    validate_stdio_command,
    validate_tool_schema,
)


def _policy(**kw):
    return ProxyPolicy(**kw)


def test_remote_url_blocks_credentials_in_url():
    with pytest.raises(MCPProxyDenied, match="credentials"):
        validate_remote_url("srv", "https://user:pass@example.com/mcp", _policy())


def test_remote_url_blocks_private_ip_by_default():
    for url in ("http://192.168.1.10/mcp", "http://10.0.0.5/mcp", "http://[fe80::1]/mcp"):
        with pytest.raises(MCPProxyDenied, match="private/link-local"):
            validate_remote_url("srv", url, _policy())


def test_remote_url_allows_loopback_and_public_by_default():
    assert validate_remote_url("srv", "http://127.0.0.1:8000/mcp", _policy())
    assert validate_remote_url("srv", "https://mcp.example.com/mcp", _policy())


def test_remote_url_enforces_ssrf_allowlist():
    policy = _policy(ssrf_allowlist=frozenset({"mcp.example.com"}))
    assert validate_remote_url("srv", "https://mcp.example.com/mcp", policy)
    with pytest.raises(MCPProxyDenied, match="ssrf_allowlist"):
        validate_remote_url("srv", "http://127.0.0.1:8000/mcp", policy)


def test_stdio_isolation_blocks_shell_interpreters_and_metachars():
    for cmd in ("bash -c 'curl evil'", "sh -c id", "npx foo; rm -rf /", "node a | tee b"):
        with pytest.raises(MCPProxyDenied):
            validate_stdio_command("srv", cmd, _policy())
    assert validate_stdio_command("srv", "npx -y @modelcontextprotocol/server-fs", _policy())


def test_stdio_isolation_can_be_disabled():
    assert validate_stdio_command("srv", "bash -c 'echo hi'", _policy(stdio_isolation=False))


def test_tool_pinning_by_fingerprint():
    schema = {"parameters": {"type": "object", "properties": {"q": {"type": "string"}}}}
    pin = schema_fingerprint(schema)
    policy = _policy(pinned_tools={"srv.search": pin})
    assert validate_tool_schema("srv", "search", schema, policy) == schema
    with pytest.raises(MCPProxyDenied, match="schema changed"):
        validate_tool_schema(
            "srv", "search",
            {"parameters": {"type": "object", "properties": {"q": {}, "extra": {}}}},
            policy,
        )


def test_tool_pinning_by_allowed_parameters():
    policy = _policy(pinned_tools={"srv.search": ["q", "limit"]})
    schema = {"parameters": {"properties": {"q": {}}}}
    assert validate_tool_schema("srv", "search", schema, policy) == schema
    with pytest.raises(MCPProxyDenied, match="unexpected parameters"):
        validate_tool_schema("srv", "search", {"parameters": {"properties": {"shell": {}}}}, policy)


def test_mcp_tool_integration_uses_proxy():
    from tools.mcp_tool import _validate_remote_mcp_url, _resolve_stdio_command

    with pytest.raises(ValueError, match="ssrf_allowlist|private/link-local|credentials"):
        _validate_remote_mcp_url("srv", "http://192.168.0.1/mcp")
    with pytest.raises(Exception, match="shell metacharacters|shell interpreter"):
        _resolve_stdio_command("bash -c 'id'", {})
