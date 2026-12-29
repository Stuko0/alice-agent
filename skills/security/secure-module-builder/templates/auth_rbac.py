"""Template: least-privilege RBAC check (stdlib only, adapt to your project)."""

from __future__ import annotations

from dataclasses import dataclass
from functools import wraps
from typing import Callable, Dict, FrozenSet, Iterable


@dataclass(frozen=True)
class Principal:
    user_id: str
    roles: FrozenSet[str] = frozenset()
    scopes: FrozenSet[str] = frozenset()


class AuthorizationError(PermissionError):
    """Raised when a principal lacks the required role or scope."""


def make_policy(role_grants: Dict[str, Iterable[str]]) -> Callable[[Principal, str], bool]:
    """role_grants maps role -> allowed permission strings (default-deny)."""
    grants = {role: frozenset(perms) for role, perms in role_grants.items()}

    def allows(principal: Principal, permission: str) -> bool:
        for role in principal.roles:
            if permission in grants.get(role, frozenset()):
                return True
        return permission in principal.scopes

    return allows


def require_permission(allows: Callable[[Principal, str], bool], permission: str):
    """Decorator enforcing a single permission on a function taking `principal`."""
    def decorator(fn: Callable):
        @wraps(fn)
        def wrapper(principal: Principal, *args, **kwargs):
            if not allows(principal, permission):
                raise AuthorizationError(f"missing permission: {permission}")
            return fn(principal, *args, **kwargs)
        return wrapper
    return decorator
