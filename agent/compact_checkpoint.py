"""Sidecar checkpoints for compact (character-capped) agent sessions.

Compact endpoints cap the whole request at ~16,000 characters, so history is
trimmed aggressively and long tasks lose their goal, progress and next steps.
This module maintains a small Markdown file under
``$ALICE_HOME/checkpoints/<session_id>.md`` with a fixed schema:

    # Checkpoint — compact mode
    revision: N | updated: ISO

    ## Goal
    ...
    ## Progress
    - ...
    ## Next
    1. ...
    ## Constraints
    - ...

Why Markdown with a fixed schema (not JSON): models are strongest at Markdown,
it has no quote/brace escaping overhead (~10-15% fewer tokens than JSON), it
diffs cleanly and matches the repo's `.alice/plans/*.md` convention.

Prompt-caching invariant: the checkpoint is NEVER written to the system prompt
and NEVER mutated mid-turn. It is rebuilt once at the start of a turn, written
at the end of a turn, and injected into the first `user` message of the API
payload as a byte-stable block for all API calls within that turn.
"""

from __future__ import annotations

import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from alice_constants import get_alice_home

DEFAULT_MAX_CHARS = 1200
_UNSAFE_ID_RE = re.compile(r"[^A-Za-z0-9_-]+")

_MUTATING_TOOLS = frozenset({"patch", "write_file", "terminal", "execute_code"})
_SECTIONS = ("Goal", "Progress", "Next", "Constraints")


def safe_session_id(session_id: str) -> str:
    return _UNSAFE_ID_RE.sub("_", (session_id or "default").strip()).strip("_") or "default"


def checkpoint_path(session_id: str, alice_home: Optional[Path] = None) -> Path:
    """Profile-aware path for a session's compact checkpoint."""
    base = Path(alice_home) if alice_home is not None else get_alice_home()
    return base / "checkpoints" / f"{safe_session_id(session_id)}.md"


def checkpoint_config() -> dict:
    try:
        from alice_cli.config import load_config

        agent_cfg = (load_config() or {}).get("agent") or {}
        cc = agent_cfg.get("compact_checkpoint") or {}
        return {
            "enabled": cc.get("enabled", True) is not False,
            "max_chars": int(cc.get("max_chars") or DEFAULT_MAX_CHARS),
        }
    except Exception:
        return {"enabled": True, "max_chars": DEFAULT_MAX_CHARS}


def read_checkpoint(session_id: str, alice_home: Optional[Path] = None) -> dict:
    """Parse the previous checkpoint; returns empty sections when absent."""
    path = checkpoint_path(session_id, alice_home)
    state: dict = {"revision": 0, "updated": "", "Goal": [], "Progress": [], "Next": [], "Constraints": []}
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return state

    current = None
    for line in text.splitlines():
        if line.startswith("revision:"):
            m = re.search(r"revision:\s*(\d+)", line)
            if m:
                state["revision"] = int(m.group(1))
            m2 = re.search(r"updated:\s*(\S+)", line)
            if m2:
                state["updated"] = m2.group(1)
            continue
        if line.startswith("## "):
            current = line[3:].strip()
            continue
        if current in _SECTIONS:
            item = line.strip()
            if item:
                state[current].append(item)
    state["Goal"] = " ".join(state["Goal"]).strip()
    return state


def _load_goal_text(session_id: str) -> str:
    try:
        from alice_cli.goals import load_goal

        goal = load_goal(session_id)
        if goal and getattr(goal, "goal", ""):
            text = str(goal.goal).strip()
            if getattr(goal, "has_contract", lambda: False)():
                outcome = (goal.contract.outcome or "").strip()
                if outcome:
                    text = f"{text} — done when: {outcome}"
            return text
    except Exception:
        pass
    return ""


def _first_user_goal(messages: list) -> str:
    for msg in messages:
        if isinstance(msg, dict) and str(msg.get("role") or "") == "user":
            content = msg.get("content")
            text = content if isinstance(content, str) else str(content or "")
            # Goal continuations and digests are not the original objective.
            if text.startswith(("[Goal", "[Earlier conversation digest", "[Continuing")):
                continue
            return " ".join(text.split())
    return ""


def _progress_from_messages(messages: list, max_items: int = 4) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for msg in reversed(messages):
        if len(out) >= max_items:
            break
        if not isinstance(msg, dict):
            continue
        role = str(msg.get("role") or "")
        tool_name = str(msg.get("tool_name") or "")
        if role != "tool" or tool_name not in _MUTATING_TOOLS:
            continue
        content = msg.get("content")
        text = content if isinstance(content, str) else ""
        if not text or '"error"' in text[:200]:
            continue
        try:
            data = __import__("json").loads(text)
        except Exception:
            continue
        if not isinstance(data, dict) or data.get("error") or data.get("success") is False:
            continue
        path = str(data.get("path") or data.get("file_path") or "").strip()
        summary = f"{tool_name}: {path}" if path else tool_name
        if summary in seen:
            continue
        seen.add(summary)
        out.append(f"- {summary}")
    return list(reversed(out))


def _todos_as_next(agent: Any) -> list[str]:
    todos = getattr(agent, "todos", None)
    formatter = getattr(todos, "format_for_injection", None)
    if not callable(formatter):
        return []
    try:
        raw = formatter() or ""
    except Exception:
        return []
    out: list[str] = []
    for line in raw.splitlines():
        item = line.strip()
        if item.startswith(("[>]", "[ ]")):
            out.append("1. " + item[3:].strip())
    return out[:3]


def _plan_next_steps(goal: str, agent: Any = None) -> list[str]:
    """Pull the first unchecked step from the active plan file, if any."""
    roots: list[Path] = []
    cwd = str(getattr(agent, "cwd", "") or "")
    if cwd:
        roots.append(Path(cwd) / ".alice" / "plans")
    roots.append(get_alice_home() / "plans")
    goal_words = {w.lower() for w in re.findall(r"[A-Za-zÀ-ÿ0-9_-]{4,}", goal)}

    candidates: list[Path] = []
    for root in roots:
        try:
            candidates.extend(root.glob("*.md"))
        except OSError:
            continue
    if not candidates:
        return []
    # Prefer plans whose filename shares words with the goal, then newest mtime.
    candidates.sort(
        key=lambda p: (
            len(goal_words & {w.lower() for w in re.findall(r"[A-Za-zÀ-ÿ0-9_-]{4,}", p.stem)}),
            p.stat().st_mtime if p.exists() else 0,
        ),
        reverse=True,
    )
    try:
        for line in candidates[0].read_text(encoding="utf-8", errors="ignore").splitlines():
            m = re.match(r"^\s*(?:-\s*\[ \]\s*|\d+\.\s*)(.+?)\s*$", line)
            if m:
                step = " ".join(m.group(1).split())[:160]
                if step:
                    return [f"1. {step}"]
    except OSError:
        pass
    return []


def _render(state: dict, max_chars: int) -> str:
    def compose(progress: list[str], next_steps: list[str], constraints: list[str]) -> str:
        lines = [
            "# Checkpoint — compact mode",
            f"revision: {state['revision']} | updated: {state['updated']}",
            "",
            "## Goal",
            state["Goal"] or "(no explicit goal)",
            "",
            "## Progress",
            *(progress or ["- (none yet)"]),
            "",
            "## Next",
            *(next_steps or ["1. Act on the goal above with patch/write_file; do not re-read unchanged files"]),
            "",
            "## Constraints",
            *(constraints or ["- Keep tool calls distinct; avoid repeated reads/searches"]),
        ]
        return "\n".join(lines).strip() + "\n"

    progress = list(state["Progress"])
    next_steps = list(state["Next"])
    constraints = list(state["Constraints"])
    text = compose(progress, next_steps, constraints)
    # Trim least valuable sections first while keeping the fixed schema intact.
    while len(text) > max_chars and (progress or next_steps or constraints):
        if len(progress) > 1:
            progress.pop(0)
        elif len(next_steps) > 1:
            next_steps.pop()
        elif len(constraints) > 1:
            constraints.pop()
        else:
            break
        text = compose(progress, next_steps, constraints)
    if len(text) > max_chars:
        text = text[:max_chars].rstrip() + "\n"
    return text


def build_checkpoint(
    session_id: str,
    messages: list,
    *,
    agent: Any = None,
    alice_home: Optional[Path] = None,
    max_chars: int = DEFAULT_MAX_CHARS,
) -> str:
    """Build the next checkpoint from prior state, goal, todos and tool results."""
    prev = read_checkpoint(session_id, alice_home)
    goal = _load_goal_text(session_id) or _first_user_goal(messages) or prev["Goal"]
    progress = prev["Progress"][:]
    for item in _progress_from_messages(messages):
        if item not in progress:
            progress.append(item)
    progress = progress[-6:]

    # Carry forward unfinished Next steps (drop ones whose path appears in progress).
    done_paths = {p.split(": ", 1)[-1] for p in progress if ": " in p}
    carried = [
        step for step in prev["Next"]
        if not any(path and path in step for path in done_paths)
    ]
    next_steps = (carried + _todos_as_next(agent) + _plan_next_steps(goal, agent))[:4]

    constraints = prev["Constraints"][:] or []
    cwd = str(getattr(agent, "cwd", "") or "")
    if cwd and not any(cwd in c for c in constraints):
        constraints.append(f"- cwd: {cwd}")

    state = {
        "revision": prev["revision"] + 1,
        "updated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%MZ"),
        "Goal": " ".join(goal.split())[:240],
        "Progress": progress,
        "Next": next_steps,
        "Constraints": constraints[:4],
    }
    return _render(state, max_chars)


def write_checkpoint(
    session_id: str,
    messages: list,
    *,
    agent: Any = None,
    alice_home: Optional[Path] = None,
    max_chars: int = DEFAULT_MAX_CHARS,
) -> Optional[Path]:
    """Atomically write the checkpoint for *session_id*; return its path."""
    text = build_checkpoint(
        session_id, messages, agent=agent, alice_home=alice_home, max_chars=max_chars
    )
    path = checkpoint_path(session_id, alice_home)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, path)
        return path
    except OSError:
        return None


def refresh_checkpoint(
    session_id: str,
    messages: list,
    *,
    agent: Any = None,
    alice_home: Optional[Path] = None,
    max_chars: int = DEFAULT_MAX_CHARS,
) -> str:
    """Build, atomically persist and return the checkpoint text for a turn."""
    text = build_checkpoint(
        session_id, messages, agent=agent, alice_home=alice_home, max_chars=max_chars
    )
    path = checkpoint_path(session_id, alice_home)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, path)
    except OSError:
        pass
    return text


def render_checkpoint_block(text: str) -> str:
    """The exact byte-stable block injected into the first user message."""
    return f"[Compact checkpoint — carried across history trimming]\n{text.strip()}"


def inject_compact_checkpoint(
    agent: Any,
    api_messages: list,
    tools: Optional[list] = None,
) -> list:
    """Inject the turn's cached checkpoint into the first user API message.

    Returns the (possibly new) ``api_messages`` list. The checkpoint text is
    cached on ``agent._compact_checkpoint_text`` so every API call in the same
    turn sees byte-identical content (prompt caching stays intact).

    Tool-only tails (``[system, assistant(tool_calls), tool]``) have no user
    anchor: injecting a synthetic user message mid-loop would break strict role
    alternation, and mutating the system prompt would invalidate the cache, so
    those windows are intentionally left unchanged. The checkpoint file is
    still refreshed at the turn boundary for the next user turn.
    """
    if not getattr(agent, "_lean_prompt", False):
        return api_messages
    cfg = checkpoint_config()
    if not cfg["enabled"] or not api_messages:
        return api_messages

    text = getattr(agent, "_compact_checkpoint_text", None)
    if not text:
        session_id = str(getattr(agent, "session_id", "") or "")
        text = build_checkpoint(
            session_id,
            getattr(agent, "_compact_checkpoint_messages", []) or [],
            agent=agent,
            max_chars=cfg["max_chars"],
        )
        agent._compact_checkpoint_text = text

    block = render_checkpoint_block(text)
    # Leave room under the endpoint's hard cap when tools are counted.
    cap = getattr(agent, "max_request_chars", 0) or 0
    if cap > 0:
        try:
            from agent.request_budget import SAFETY_MARGIN_CHARS, _tools_chars

            other = sum(len(str(m)) for m in api_messages) + _tools_chars(tools) + SAFETY_MARGIN_CHARS
            room = max(0, cap - other)
            if room and len(block) > room:
                block = render_checkpoint_block(text[: max(0, room - 80)])
        except Exception:
            pass

    first_user = next(
        (m for m in api_messages if isinstance(m, dict) and str(m.get("role") or "") == "user"),
        None,
    )
    if first_user is not None and isinstance(first_user.get("content"), str):
        # Idempotent within a turn: never append the same block twice.
        if block not in first_user["content"]:
            first_user["content"] = block + "\n\n" + first_user["content"]
        return api_messages
    return api_messages
