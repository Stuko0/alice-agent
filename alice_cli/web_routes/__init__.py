"""Composable dashboard API route modules (dependency-injected from web_server).

`web_server.py` owns app creation, middleware and shared helpers; each module
in this package registers a coherent route domain via `register(app, deps)`.
New route groups should live here rather than growing `web_server.py`.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, ContextManager, Optional

from fastapi import FastAPI


def safe_call(mod: Any, fn_name: str, default: Any) -> Any:
    """Call an optional attribute on a module, returning *default* on failure."""
    try:
        fn = getattr(mod, fn_name, None)
        return fn() if callable(fn) else default
    except Exception:
        return default


@dataclass(frozen=True)
class RouteDeps:
    """Explicit capabilities injected into route modules (no circular imports)."""

    safe_call: Callable[[Any, str, Any], Any]
    spawn_alice_action: Callable[[list[str], str], Any]
    profile_scope: Callable[[Optional[str]], ContextManager[Any]]
    logger: Any


def register_ops_routes(app: FastAPI, deps: RouteDeps) -> None:
    """Register curator, learning-graph and diagnostics endpoints."""
    from alice_cli.web_routes import ops

    ops.register(app, deps)
