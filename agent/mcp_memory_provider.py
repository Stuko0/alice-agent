"""Generic MCP/HTTP adapter for external memory servers.

Maps Alice's ``MemoryProvider`` lifecycle onto four standard MCP tools:
``memory_store``, ``memory_search``, ``memory_delete`` and ``get_context``.
Any standalone memory MCP server implementing those tools can replace an
in-tree memory plugin without changing the core agent or its tool schemas.

Configuration in ``config.yaml`` (no new ``ALICE_*`` non-secret env vars)::

    memory:
      provider: mcp
      mcp:
        url: https://memory.example.com/mcp
        # server_name: memory
        # tools:
        #   store: memory_store
        #   search: memory_search
        #   delete: memory_delete
        #   context: get_context

SSRF policy and OAuth credentials come from the unified MCP security proxy
(``gateway.mcp_proxy``).
"""

from __future__ import annotations

import json
import logging
import os
from typing import Any, Dict, List, Optional

import httpx

from agent.memory_provider import MemoryProvider

logger = logging.getLogger(__name__)

DEFAULT_TOOLS = {
    "store": "memory_store",
    "search": "memory_search",
    "delete": "memory_delete",
    "context": "get_context",
}


def mcp_memory_config() -> Dict[str, Any]:
    try:
        from alice_cli.config import read_raw_config
        section = (read_raw_config() or {}).get("memory") or {}
        cfg = section.get("mcp") if isinstance(section, dict) else None
        return dict(cfg) if isinstance(cfg, dict) else {}
    except Exception as exc:
        logger.debug("Could not read memory.mcp config: %s", exc)
        return {}


def _text_of(result: Dict[str, Any]) -> str:
    blocks = result.get("content") or []
    parts = [
        str(block.get("text", "")) for block in blocks
        if isinstance(block, dict) and block.get("type") == "text"
    ]
    return "\n".join(p for p in parts if p).strip()


class MCPMemoryProvider(MemoryProvider):
    """MemoryProvider backed by an external MCP server over Streamable-HTTP."""

    def __init__(self, config: Optional[Dict[str, Any]] = None) -> None:
        self._config = dict(config if config is not None else mcp_memory_config())
        self._server_name = str(self._config.get("server_name") or "memory")
        self._url = str(self._config.get("url") or "").strip()
        self._tools = {**DEFAULT_TOOLS, **(self._config.get("tools") or {})}
        self._request_id = 0
        self._session_id = ""
        self._headers: Dict[str, str] = {}
        self._client: Optional[httpx.Client] = None

    @property
    def name(self) -> str:
        return "mcp"

    def is_available(self) -> bool:
        if not self._url:
            return False
        from gateway.mcp_proxy import MCPProxyDenied, validate_remote_url
        try:
            self._url = validate_remote_url(self._server_name, self._url)
        except MCPProxyDenied as exc:
            logger.warning("MCP memory endpoint rejected: %s", exc)
            return False
        return True

    def initialize(self, session_id: str, **kwargs) -> None:
        self._session_id = session_id
        from gateway.mcp_proxy import oauth_provider

        oauth_cfg = self._config.get("oauth")
        if oauth_cfg:
            provider = oauth_provider(self._server_name, self._url, oauth_cfg)
            token = getattr(provider, "access_token", None) if provider else None
            if token:
                self._headers["Authorization"] = f"Bearer {token}"
        for k, v in (self._config.get("headers") or {}).items():
            self._headers[str(k)] = str(v)
        if "Authorization" not in self._headers:
            token = os.getenv("MCP_MEMORY_AUTH_TOKEN", "").strip()
            if token:
                self._headers["Authorization"] = f"Bearer {token}"
        self._client = httpx.Client(timeout=20.0, headers=self._headers)
        try:
            self._rpc("initialize", {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "alice-agent", "version": "1.0"},
            })
        except Exception as exc:
            logger.warning("MCP memory initialize failed: %s", exc)

    def _rpc(self, method: str, params: Dict[str, Any]) -> Dict[str, Any]:
        if self._client is None:
            self._client = httpx.Client(timeout=20.0, headers=self._headers)
        self._request_id += 1
        payload: Dict[str, Any] = {
            "jsonrpc": "2.0", "id": self._request_id, "method": method, "params": params,
        }
        headers = dict(self._headers)
        headers.setdefault("Accept", "application/json, text/event-stream")
        res = self._client.post(self._url, json=payload, headers=headers)
        res.raise_for_status()
        session_header = res.headers.get("Mcp-Session-Id")
        if session_header:
            self._headers["Mcp-Session-Id"] = session_header
        body = res.text.strip()
        if body.startswith("data:"):  # SSE single-frame response
            body = "\n".join(line[5:].strip() for line in body.splitlines() if line.startswith("data:"))
        data = json.loads(body) if body else {}
        if "error" in data:
            raise RuntimeError(f"MCP memory {method} error: {data['error']}")
        return data.get("result") or {}

    def _call_tool(self, tool_key: str, arguments: Dict[str, Any]) -> str:
        tool = str(self._tools.get(tool_key) or "")
        if not tool:
            return ""
        try:
            result = self._rpc("tools/call", {"name": tool, "arguments": arguments})
        except Exception as exc:
            logger.warning("MCP memory tool %s failed: %s", tool, exc)
            return ""
        return _text_of(result)

    def prefetch(self, query: str, *, session_id: str = "") -> str:
        return self._call_tool("search", {"query": query, "session_id": session_id or self._session_id})

    def sync_turn(
        self,
        user_content: str,
        assistant_content: str,
        *,
        session_id: str = "",
        messages: Optional[List[Dict[str, Any]]] = None,
    ) -> None:
        self._call_tool("store", {
            "user_content": user_content,
            "assistant_content": assistant_content,
            "session_id": session_id or self._session_id,
        })

    def on_memory_write(self, content: str, *, source: str = "", **kwargs) -> None:
        self._call_tool("store", {"content": content, "source": source})

    def get_context(self) -> str:
        return self._call_tool("context", {"session_id": self._session_id})

    def get_tool_schemas(self) -> List[Dict[str, Any]]:
        # Context-only by default: core tool schemas stay byte-stable; external
        # memory operations are available to the standalone server's clients.
        return []

    def shutdown(self) -> None:
        if self._client is not None:
            self._client.close()
            self._client = None
