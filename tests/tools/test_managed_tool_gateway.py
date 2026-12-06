"""Managed tool gateway is retired; helpers stay inert."""

from tools.managed_tool_gateway import (
    is_managed_tool_gateway_ready,
    resolve_managed_tool_gateway,
)


def test_resolve_managed_tool_gateway_is_disabled():
    assert resolve_managed_tool_gateway("firecrawl") is None
    assert resolve_managed_tool_gateway("browser-use") is None


def test_is_managed_tool_gateway_ready_is_false():
    assert is_managed_tool_gateway_ready("firecrawl") is False
    assert is_managed_tool_gateway_ready("modal") is False
