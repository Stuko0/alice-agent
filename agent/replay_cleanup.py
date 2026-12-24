"""Replay-history sanitization shared across resume code paths.

When a session's last turn dies mid-tool-loop — the process is killed by a
restart/shutdown command, a stale-timeout fires, or an interrupt lands before
the tool result is written — the persisted transcript can end with a dangling
``assistant(tool_calls)`` (no matching ``tool`` answer) or an interrupted
``assistant→tool`` block.  On resume the model sees that broken tail and
re-issues the unanswered call, producing an endless "thinking"/reboot loop
(#49201, #29086).

These pure helpers strip those tails before the history is replayed to the
model.  They were originally local to ``gateway/run.py`` (which fixed the
messaging-gateway path) and are extracted here so every resume surface — the
messaging gateway AND the TUI/WebUI gateway — shares the same cleanup instead
of the WebUI path silently skipping it.
"""

from __future__ import annotations

import hashlib
import json
import logging
from typing import Any, Dict, List

logger = logging.getLogger(__name__)


def is_interrupted_tool_result(content: Any) -> bool:
    """Return True if a tool result indicates the tool was interrupted."""
    if not isinstance(content, str):
        return False
    lowered = content.lower()
    if "[command interrupted]" in lowered:
        return True
    if "exit_code" in lowered and ("130" in lowered or "-1" in lowered):
        return "interrupt" in lowered
    return False


def strip_interrupted_tool_tails(
    agent_history: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """Strip interrupted assistant→tool sequences from replay history.

    Older interrupted gateway turns can be followed by a queued real user
    message, so the interrupted assistant/tool block is not necessarily the
    final tail by the time we rebuild replay history.  Remove any contiguous
    assistant(tool_calls) + tool-result block that contains an interrupted tool
    result, while preserving successful tool-call sequences intact.
    """
    if not agent_history:
        return agent_history

    cleaned: List[Dict[str, Any]] = []
    i = 0
    n = len(agent_history)
    while i < n:
        msg = agent_history[i]
        if msg.get("role") == "assistant" and "tool_calls" in msg:
            j = i + 1
            tool_results: List[Dict[str, Any]] = []
            while j < n and agent_history[j].get("role") == "tool":
                tool_results.append(agent_history[j])
                j += 1
            if tool_results and any(
                is_interrupted_tool_result(m.get("content", ""))
                for m in tool_results
            ):
                logger.debug(
                    "Stripping interrupted assistant→tool replay block "
                    "(indices %d–%d, tool_results=%d)",
                    i, j - 1, len(tool_results),
                )
                i = j
                continue
        if msg.get("role") == "tool" and is_interrupted_tool_result(msg.get("content", "")):
            logger.debug("Stripping orphan interrupted tool result from replay history")
            i += 1
            continue
        cleaned.append(msg)
        i += 1

    return cleaned


def strip_dangling_tool_call_tail(
    agent_history: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """Strip a trailing ``assistant(tool_calls)`` block left with NO answers.

    When a tool call itself kills the gateway process (``docker restart``,
    ``systemctl restart``, ``kill``, ``alice gateway restart``), the process
    is terminated by SIGKILL *mid-call* — before the tool result is ever
    written and before the orderly shutdown rewind
    (``_drop_trailing_empty_response_scaffolding``) can run.  The last thing
    persisted is the ``assistant`` message that issued the ``tool_calls``,
    with zero matching ``tool`` rows.

    On resume the model sees an unanswered tool call at the tail and naturally
    re-issues it — which restarts the gateway again, producing the infinite
    reboot loop in #49201.  ``strip_interrupted_tool_tails`` does not catch
    this because there is no tool result to inspect for an interrupt marker.

    This strips that dangling tail at the source so there is nothing for the
    model to re-execute.  It only acts when the tail is an
    ``assistant(tool_calls)`` whose calls have NO corresponding ``tool``
    results — a completed assistant→tool pair (any tool answers present) is
    left untouched so genuine mid-progress tool loops still resume.
    """
    if not agent_history:
        return agent_history

    last = agent_history[-1]
    if not (
        isinstance(last, dict)
        and last.get("role") == "assistant"
        and last.get("tool_calls")
    ):
        return agent_history

    logger.debug(
        "Stripping dangling unanswered assistant(tool_calls) tail "
        "(%d call(s)) — process likely killed mid-tool-call by a "
        "restart/shutdown command (#49201)",
        len(last.get("tool_calls") or []),
    )
    return agent_history[:-1]


def _turn_fingerprint(turn: List[Dict[str, Any]]) -> str:
    """Stable hash of one turn's messages (roles, tool ids, content)."""
    digest = hashlib.sha256()

    for message in turn:
        digest.update(str(message.get("role", "")).encode())
        digest.update(b"\x00")
        digest.update(str(message.get("tool_call_id") or "").encode())
        digest.update(b"\x00")

        content = message.get("content")
        if not isinstance(content, str):
            content = json.dumps(content, sort_keys=True, default=str, ensure_ascii=False)
        digest.update(content.encode("utf-8", "ignore"))
        digest.update(b"\x00")

        for call in message.get("tool_calls") or []:
            if isinstance(call, dict):
                function = call.get("function") or {}
                digest.update(str(call.get("id") or "").encode())
                digest.update(str(function.get("name") or "").encode())
                digest.update(str(function.get("arguments") or "").encode())
        digest.update(b"\x01")

    return digest.hexdigest()


def collapse_replayed_turns(
    agent_history: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """Drop later copies of an identical agentic turn.

    A resume/replay bug used to re-append the same turn to the transcript every
    few seconds (one real session stored the same tool call 73 times, 383 user
    messages for 8 distinct ones). The model then re-reads the same request over
    and over and repeats its actions.

    Only *exact* duplicates that contain tool traffic are collapsed, keeping the
    first occurrence: a repeated plain chat turn ("hola" twice) is legitimate and
    stays. Returns the same list object when nothing was dropped.
    """
    if not agent_history:
        return agent_history

    turns: List[List[Dict[str, Any]]] = []
    current: List[Dict[str, Any]] = []

    for message in agent_history:
        if message.get("role") == "user" and current:
            turns.append(current)
            current = []
        current.append(message)
    if current:
        turns.append(current)

    seen: set[str] = set()
    kept: List[Dict[str, Any]] = []
    dropped = 0

    for turn in turns:
        has_tool_traffic = any(
            message.get("role") == "tool" or message.get("tool_calls") for message in turn
        )
        fingerprint = _turn_fingerprint(turn) if has_tool_traffic else None

        if fingerprint is not None and fingerprint in seen:
            dropped += len(turn)
            continue
        if fingerprint is not None:
            seen.add(fingerprint)
        kept.extend(turn)

    if dropped:
        logger.warning(
            "replay cleanup: dropped %d duplicated turn messages from the resumed history",
            dropped,
        )
        return kept

    return agent_history


def sanitize_replay_history(
    agent_history: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """Apply the replay sanitizers in the canonical order.

    Convenience entry point for resume code paths: removes interrupted
    assistant→tool blocks anywhere in the history, then removes a dangling
    unanswered ``assistant(tool_calls)`` tail, then collapses identical replayed
    turns.  Returns the same list object when there is nothing to strip.
    """
    if not agent_history:
        return agent_history
    cleaned = strip_dangling_tool_call_tail(strip_interrupted_tool_tails(agent_history))
    return collapse_replayed_turns(cleaned)
