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


class ServerContext:
    """Late-bound, explicitly scoped view of web_server helpers for routers.

    Attributes resolve from the live ``alice_cli.web_server`` module on access
    so monkeypatching in tests still takes effect without an import cycle.
    """

    def __init__(self, module_name: str, names: tuple[str, ...]) -> None:
        self._module_name = module_name
        self._names = frozenset(names)

    def __getattr__(self, name: str):
        if name not in self._names:
            raise AttributeError(name)
        import sys

        return getattr(sys.modules[self._module_name], name)


# Domain routers
def register_sessions_routes(app: FastAPI, ctx: Any) -> None:
    from alice_cli.web_routes import sessions
    sessions.register(app, ctx)

def register_skills_routes(app: FastAPI, ctx: Any) -> None:
    from alice_cli.web_routes import skills
    skills.register(app, ctx)

def register_mcp_routes(app: FastAPI, ctx: Any) -> None:
    from alice_cli.web_routes import mcp
    mcp.register(app, ctx)

def register_cron_routes(app: FastAPI, ctx: Any) -> None:
    from alice_cli.web_routes import cron
    cron.register(app, ctx)

def register_profiles_routes(app: FastAPI, ctx: Any) -> None:
    from alice_cli.web_routes import profiles
    profiles.register(app, ctx)

def register_pty_routes(app: FastAPI, ctx: Any) -> None:
    from alice_cli.web_routes import pty
    pty.register(app, ctx)

def register_admin_routes(app: FastAPI, ctx: Any) -> None:
    from alice_cli.web_routes import admin
    admin.register(app, ctx)



class ServerContext:
    """Late-bound, explicitly scoped view of web_server helpers for routers.

    Attributes resolve from the live ``alice_cli.web_server`` module on access
    so monkeypatching in tests still takes effect without an import cycle.
    """

    def __init__(self, module_name: str, names: tuple[str, ...]) -> None:
        self._module_name = module_name
        self._names = frozenset(names)

    def __getattr__(self, name: str):
        if name not in self._names:
            raise AttributeError(name)
        import sys

        return getattr(sys.modules[self._module_name], name)


# Domain routers
def register_sessions_routes(app: FastAPI, ctx: Any) -> None:
    from alice_cli.web_routes import sessions
    sessions.register(app, ctx)

def register_skills_routes(app: FastAPI, ctx: Any) -> None:
    from alice_cli.web_routes import skills
    skills.register(app, ctx)

def register_mcp_routes(app: FastAPI, ctx: Any) -> None:
    from alice_cli.web_routes import mcp
    mcp.register(app, ctx)

def register_cron_routes(app: FastAPI, ctx: Any) -> None:
    from alice_cli.web_routes import cron
    cron.register(app, ctx)

def register_profiles_routes(app: FastAPI, ctx: Any) -> None:
    from alice_cli.web_routes import profiles
    profiles.register(app, ctx)

def register_pty_routes(app: FastAPI, ctx: Any) -> None:
    from alice_cli.web_routes import pty
    pty.register(app, ctx)

def register_admin_routes(app: FastAPI, ctx: Any) -> None:
    from alice_cli.web_routes import admin
    admin.register(app, ctx)

