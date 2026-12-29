"""Security proxy for external MCP servers.

Single boundary for stdio and remote (Streamable-HTTP) MCP servers:

* **SSRF policy** — ``mcp.proxy.ssrf_allowlist`` in config.yaml restricts
  remote endpoints to configured hosts/origins. Even without an allowlist,
  credentials in URLs and non-loopback private/link-local IP literals are
  rejected. Loopback stays allowed by default for locally launched MCP
  servers; configuring an allowlist enforces it strictly.
* **Tool pinning** — ``mcp.proxy.pinned_tools`` maps ``"server.tool"`` to
  either a canonical schema SHA-256 fingerprint or a list of allowed
  parameter names. Drifted schemas are rejected before registration.
* **Stdio isolation** — ``mcp.proxy.stdio_isolation`` (default ``true``)
  rejects shell interpreters and shell metacharacters in stdio commands.

OAuth credential state is delegated to ``tools.mcp_oauth_manager``; URL and
stdio-command primitives come from ``tools.mcp_tool``. ``managed_tool_gateway``
is a retired inert shim and is deliberately not used here.

All settings live under ``mcp.proxy`` in config.yaml — no new ``ALICE_*``
env vars for non-secret behavior.
"""

from __future__ import annotations

import hashlib
import ipaddress
import json
import logging
import re
import shlex
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, Optional
from urllib.parse import urlparse

logger = logging.getLogger(__name__)

_SHELL_INTERPRETERS = frozenset({
    "sh", "bash", "zsh", "dash", "ksh", "fish", "csh", "tcsh",
    "cmd", "cmd.exe", "powershell", "powershell.exe", "pwsh",
})
_SHELL_META = re.compile(r"[;&|`$<>\n\r()]")
_LOOPBACK_NETWORKS = (
    ipaddress.ip_network("127.0.0.0/8"),
    ipaddress.ip_network("::1/128"),
)
_PRIVATE_NETWORKS = (
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.ip_network("192.168.0.0/16"),
    ipaddress.ip_network("169.254.0.0/16"),
    ipaddress.ip_network("100.64.0.0/10"),
    ipaddress.ip_network("fc00::/7"),
    ipaddress.ip_network("fe80::/10"),
    ipaddress.ip_network("0.0.0.0/8"),
    ipaddress.ip_network("::/128"),
)


class MCPProxyDenied(PermissionError):
    """Raised when an MCP server or tool violates the proxy policy."""


def schema_fingerprint(schema: Dict[str, Any]) -> str:
    """Canonical SHA-256 fingerprint of an MCP tool's parameters schema."""
    params = schema.get("parameters") if isinstance(schema, dict) else schema
    canonical = json.dumps(params or {}, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class ProxyPolicy:
    ssrf_allowlist: frozenset[str] = field(default_factory=frozenset)
    pinned_tools: Dict[str, Any] = field(default_factory=dict)
    stdio_isolation: bool = True

    @classmethod
    def from_config(cls, config: Optional[Dict[str, Any]] = None) -> "ProxyPolicy":
        if config is None:
            try:
                from alice_cli.config import read_raw_config
                config = read_raw_config()
            except Exception as exc:
                logger.debug("Could not read MCP proxy config: %s", exc)
                config = {}
        section = (config or {}).get("mcp", {})
        proxy = section.get("proxy", {}) if isinstance(section, dict) else {}
        if not isinstance(proxy, dict):
            proxy = {}
        raw_allow = proxy.get("ssrf_allowlist") or []
        if isinstance(raw_allow, str):
            raw_allow = [part.strip() for part in raw_allow.split(",")]
        allowlist = frozenset(
            str(item).strip().lower() for item in raw_allow if str(item).strip()
        )
        pinned = proxy.get("pinned_tools") or {}
        if not isinstance(pinned, dict):
            pinned = {}
        return cls(
            ssrf_allowlist=allowlist,
            pinned_tools={str(k): v for k, v in pinned.items()},
            stdio_isolation=bool(proxy.get("stdio_isolation", True)),
        )


def _host_allowed(host: str, allowlist: frozenset[str]) -> bool:
    host = (host or "").strip().lower().rstrip(".")
    for entry in allowlist:
        entry = entry.rstrip("/")
        if entry.startswith("http://") or entry.startswith("https://"):
            parsed = urlparse(entry)
            if (parsed.hostname or "").lower().rstrip(".") == host and (
                not parsed.port or parsed.port == _default_port(entry)
            ):
                return True
        elif entry == host or entry.startswith(f"{host}:"):
            return True
        elif entry.startswith("*."):
            suffix = entry[1:]
            if host.endswith(suffix):
                return True
    return False


def _default_port(url: str) -> int:
    return 443 if url.lower().startswith("https://") else 80


def validate_remote_url(
    server_name: str,
    url: Any,
    policy: Optional[ProxyPolicy] = None,
) -> str:
    """Validate a remote MCP URL against SSRF policy.

    Performs syntactic URL checks here (``tools.mcp_tool`` delegates to this
    function) and applies the configured SSRF policy on top.
    """
    if not isinstance(url, str) or not url.strip():
        raise MCPProxyDenied(f"MCP server '{server_name}': url must be a non-empty string")
    validated = url.strip()
    try:
        parsed = urlparse(validated)
    except Exception as exc:
        raise MCPProxyDenied(f"MCP server '{server_name}': invalid url ({exc})") from exc
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.hostname:
        raise MCPProxyDenied(
            f"MCP server '{server_name}': url must be http(s) with a hostname"
        )
    if parsed.username or parsed.password:
        raise MCPProxyDenied(
            f"MCP server '{server_name}': credentials in URL are not allowed; "
            "store secrets in ~/.alice/.env or OAuth state"
        )
    policy = policy or ProxyPolicy.from_config()
    host = (parsed.hostname or "").lower()
    port = parsed.port or _default_port(validated)
    host_port = f"{host}:{port}"

    if policy.ssrf_allowlist:
        if not (_host_allowed(host, policy.ssrf_allowlist) or host_port in policy.ssrf_allowlist):
            raise MCPProxyDenied(
                f"MCP server '{server_name}': remote host '{host}' is not in "
                "mcp.proxy.ssrf_allowlist"
            )
        return validated

    # Default posture: block non-loopback private/link-local IP literals
    # (DNS names are not resolved here to avoid DNS rebinding races in policy
    # checks; a strict allowlist is the definitive SSRF control).
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return validated
    if any(ip in net for net in _LOOPBACK_NETWORKS):
        return validated
    if any(ip in net for net in _PRIVATE_NETWORKS):
        raise MCPProxyDenied(
            f"MCP server '{server_name}': private/link-local IP '{host}' is "
            "blocked; add it to mcp.proxy.ssrf_allowlist if intentional"
        )
    return validated


def validate_stdio_command(
    server_name: str,
    command: str,
    policy: Optional[ProxyPolicy] = None,
) -> str:
    """Validate a stdio MCP server command for transport isolation."""
    policy = policy or ProxyPolicy.from_config()
    if not policy.stdio_isolation:
        return command
    raw = str(command or "").strip()
    if not raw:
        raise MCPProxyDenied(f"MCP server '{server_name}': empty stdio command")
    if _SHELL_META.search(raw):
        raise MCPProxyDenied(
            f"MCP server '{server_name}': shell metacharacters in stdio "
            "command are blocked by mcp.proxy.stdio_isolation"
        )
    try:
        parts = shlex.split(raw, posix=True)
    except ValueError as exc:
        raise MCPProxyDenied(
            f"MCP server '{server_name}': invalid stdio command: {exc}"
        ) from exc
    if parts and parts[0].lower() in _SHELL_INTERPRETERS:
        raise MCPProxyDenied(
            f"MCP server '{server_name}': shell interpreter '{parts[0]}' is "
            "blocked by mcp.proxy.stdio_isolation; invoke the MCP binary directly"
        )
    return raw


def validate_tool_schema(
    server_name: str,
    tool_name: str,
    schema: Dict[str, Any],
    policy: Optional[ProxyPolicy] = None,
) -> Dict[str, Any]:
    """Enforce tool-schema pinning before an MCP tool is registered."""
    policy = policy or ProxyPolicy.from_config()
    key = f"{server_name}.{tool_name}"
    pin = policy.pinned_tools.get(key) or policy.pinned_tools.get("*")
    if pin is None:
        return schema
    if isinstance(pin, str) and len(pin) == 64:
        actual = schema_fingerprint(schema)
        if actual.lower() != pin.lower():
            raise MCPProxyDenied(
                f"MCP tool '{key}' schema changed (expected {pin[:12]}, "
                f"got {actual[:12]}); update mcp.proxy.pinned_tools deliberately"
            )
        return schema
    if isinstance(pin, (list, tuple, set, frozenset)):
        props = schema.get("parameters", {}).get("properties", {})
        allowed = {str(p) for p in pin}
        unexpected = set(props) - allowed
        if unexpected:
            raise MCPProxyDenied(
                f"MCP tool '{key}' declared unexpected parameters: "
                f"{sorted(unexpected)}"
            )
        return schema
    raise MCPProxyDenied(f"Invalid pin configuration for MCP tool '{key}'")


def oauth_provider(server_name: str, server_url: str, oauth_config: Optional[dict]):
    """Return the cached OAuth provider from the credential engine."""
    from tools.mcp_oauth_manager import get_manager

    return get_manager().get_or_build_provider(server_name, server_url, oauth_config)
