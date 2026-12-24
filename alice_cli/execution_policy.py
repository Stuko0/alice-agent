"""Declarative execution policy for Alice terminal/command execution.

One config surface (``security.execution_profile``) governs:
  * whether writes are allowed,
  * whether an isolated worktree is required,
  * whether local commands get OS-level sandboxing when available,
  * and the approval posture enforced by ``tools/approval.py``.

The policy is resolved at session start (or on CLI invocation) and never
mutated mid-conversation, so the system prompt and tool schema stay
byte-stable for prompt caching.
"""

from __future__ import annotations

import contextvars
import shutil
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any, Dict, Optional, Tuple

VALID_PROFILES = frozenset({"strict", "balanced", "local-full"})
VALID_SANDBOX_BACKENDS = frozenset({"auto", "bwrap", "firejail", "off"})
# OS-level sandboxing applies only to terminal commands, never to host-side
# file tool operations (which read/write arbitrary workspace paths).
_SANDBOX_COMMANDS = contextvars.ContextVar("alice_sandbox_commands", default=False)


@contextmanager
def sandbox_commands():
    """Enable OS-level sandbox wrapping for terminal commands in this context."""
    token = _SANDBOX_COMMANDS.set(True)
    try:
        yield
    finally:
        _SANDBOX_COMMANDS.reset(token)


@dataclass(frozen=True)
class ExecutionPolicy:
    profile: str
    allow_write: bool
    require_worktree: bool
    allow_network: bool
    sandbox_backend: str  # resolved: "bwrap" | "firejail" | "off"
    terminal_backend: str
    approval_mode: str  # "strict" | "prompt" | "auto"
    sandbox_unavailable: bool = False

    @property
    def sandboxed(self) -> bool:
        return self.terminal_backend != "local" or self.sandbox_backend != "off"

    def capabilities_ok(self, required: set[str]) -> bool:
        """Check required execution capabilities (used by tool ``check_fn`` gates)."""
        caps = {
            "isolated": self.sandboxed,
            "write": self.allow_write,
            "network": self.allow_network,
        }
        return all(caps.get(name, False) for name in required)


def resolve_execution_policy(config: Optional[Dict[str, Any]] = None) -> ExecutionPolicy:
    """Resolve the effective policy from ``config.yaml`` (defaults on missing)."""
    if config is None:
        try:
            from alice_cli.config import load_config

            config = load_config()
        except Exception:
            config = {}
    config = config or {}
    sec = config.get("security") or {}
    term = config.get("terminal") or {}

    profile = str(sec.get("execution_profile", "balanced")).strip().lower()
    if profile not in VALID_PROFILES:
        profile = "balanced"

    requested = str(sec.get("sandbox_backend", "auto")).strip().lower()
    if requested not in VALID_SANDBOX_BACKENDS:
        requested = "auto"

    terminal_backend = str(term.get("backend", "local")).strip().lower() or "local"

    if requested == "off":
        sandbox = "off"
    else:
        candidates = (
            ("bwrap",) if requested == "bwrap"
            else ("firejail",) if requested == "firejail"
            else ("bwrap", "firejail")
        )
        sandbox = next((name for name in candidates if shutil.which(name)), "off")

    if profile == "strict":
        return ExecutionPolicy(
            profile=profile,
            allow_write=False,
            require_worktree=True,
            allow_network=False,
            sandbox_backend=sandbox,
            terminal_backend=terminal_backend,
            approval_mode="strict",
            sandbox_unavailable=requested != "off" and sandbox == "off",
        )
    if profile == "local-full":
        return ExecutionPolicy(
            profile=profile,
            allow_write=True,
            require_worktree=False,
            allow_network=True,
            sandbox_backend=sandbox if requested != "auto" else "off",
            terminal_backend=terminal_backend,
            approval_mode="auto",
        )
    return ExecutionPolicy(
        profile="balanced",
        allow_write=True,
        require_worktree=True,
        allow_network=True,
        sandbox_backend=sandbox,
        terminal_backend=terminal_backend,
        approval_mode="prompt",
    )


def execution_state_dir() -> str:
    """Persistent writable dir for session snapshots when local OS sandbox is active."""
    from alice_constants import get_alice_home

    path = get_alice_home() / "cache" / "terminal"
    path.mkdir(parents=True, exist_ok=True)
    return str(path)


def worktree_status(cwd: str) -> Dict[str, Any]:
    """Return git worktree metadata for *cwd* (read-only, fail-soft)."""
    import subprocess

    if not cwd:
        return {"is_git": False, "is_worktree": False, "branch": ""}
    try:
        inside = subprocess.run(
            ["git", "rev-parse", "--is-inside-work-tree"],
            cwd=cwd, capture_output=True, text=True, timeout=3,
            stdin=subprocess.DEVNULL,
        )
        if inside.returncode != 0 or inside.stdout.strip() != "true":
            return {"is_git": False, "is_worktree": False, "branch": ""}
        branch = subprocess.run(
            ["git", "rev-parse", "--abbrev-ref", "HEAD"],
            cwd=cwd, capture_output=True, text=True, timeout=3,
            stdin=subprocess.DEVNULL,
        ).stdout.strip()
        git_dir = subprocess.run(
            ["git", "rev-parse", "--absolute-git-dir"],
            cwd=cwd, capture_output=True, text=True, timeout=3,
            stdin=subprocess.DEVNULL,
        ).stdout.strip()
        # In a linked worktree, .git is a file and git-dir lives under
        # <main>/.git/worktrees/<name>, not <main>/.git itself.
        is_worktree = "/worktrees/" in git_dir
        return {"is_git": True, "is_worktree": is_worktree, "branch": branch, "git_dir": git_dir}
    except Exception:
        return {"is_git": False, "is_worktree": False, "branch": ""}


def guard_worktree_policy(
    cwd: str, command: str, policy: ExecutionPolicy, *, mutating: bool
) -> Optional[str]:
    """Return a block reason when ``require_worktree`` is violated.

    In ``strict`` profile, mutating commands in a main checkout are denied
    outright. In ``balanced`` they require explicit human approval (the
    caller surfaces the reason in the approval prompt).
    """
    if not policy.require_worktree or not mutating or policy.terminal_backend != "local":
        return None
    wt = worktree_status(cwd)
    if not wt["is_git"] or wt["is_worktree"]:
        return None
    return (
        f"execution_profile={policy.profile} requires an isolated worktree for "
        f"mutating commands; checkout is on branch {wt['branch'] or 'HEAD'}. "
        "Run `alice worktree start` and work in the printed directory."
    )


def wrap_local_command(
    args: list[str], cwd: str, policy: ExecutionPolicy
) -> Tuple[list[str], str]:
    """Wrap a local bash invocation with OS-level isolation when available.

    Returns ``(args, warning)``. With ``bwrap``, the whole filesystem is
    read-only except *cwd* (and /tmp); with ``firejail``, the process is
    confined to a private filesystem rooted at *cwd*. If no sandbox binary
    exists, returns the original args plus a warning so the UI can tell the
    user that approval-based enforcement is active instead.
    """
    if policy.terminal_backend != "local" or policy.sandbox_backend == "off":
        warning = (
            "execution_profile requested OS sandboxing but no bwrap/firejail "
            "binary is available; falling back to approval checks."
            if policy.sandbox_unavailable else ""
        )
        return args, warning
    if not cwd or cwd in {"/", ""}:
        return args, ""

    if policy.sandbox_backend == "bwrap" and shutil.which("bwrap"):
        state_dir = execution_state_dir()
        wrapped = [
            "bwrap",
            "--ro-bind", "/", "/",
            "--dev", "/dev",
            "--proc", "/proc",
            "--tmpfs", "/tmp",
            "--unshare-pid",
            "--unshare-ipc",
            "--unshare-uts",
        ]
        if policy.allow_network:
            wrapped.append("--share-net")
        # Bind mounts must come AFTER --tmpfs /tmp so ALICE_HOME paths under
        # /tmp are not hidden by the fresh tmpfs.
        wrapped.extend([
            "--bind", cwd, cwd,
            "--bind", execution_state_dir(), execution_state_dir(),
        ])
        return wrapped + args, ""

    if policy.sandbox_backend == "firejail" and shutil.which("firejail"):
        return ["firejail", "--quiet", f"--private={cwd}"] + args, ""

    return args, (
        f"execution_profile={policy.profile} requested OS sandboxing but no "
        "bwrap/firejail binary is available; falling back to approval checks."
    )
