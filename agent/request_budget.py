"""Fit an API request into a hard character budget.

Some endpoints cap the *whole request* (system prompt + tools + history) in
characters rather than tokens — the keyless public endpoint used by the
"free" onboarding path allows 16,000 characters and answers HTTP 413 beyond
that. The agent normally never has to care: model context windows are large
enough that compression handles growth. A character-capped endpoint is a
different constraint, so ``model.max_request_chars`` enables this small,
provider-agnostic helper.

The trim is deliberately conservative about message shapes: it cuts whole
turns from the front and always resumes at a ``user`` message, or — when a
tool-call loop is still in flight with no ``user`` in the tail — at the
``assistant`` message owning those ``tool_calls``. An assistant
``tool_calls`` message is never separated from its ``tool`` results, and a
``tool`` result is never left orphaned (providers reject that with HTTP 400).
"""

from __future__ import annotations

import json
from typing import Any, Optional

# Room for keys, JSON punctuation and provider-side accounting. The cap counts
# the serialized request, so an exact-size payload can still be a few bytes
# over once the transport re-serializes it.
SAFETY_MARGIN_CHARS = 256

# Never shrink a single tool result below this many characters.
MIN_TOOL_CONTENT_CHARS = 64


def _msg_chars(message: Any) -> int:
    try:
        return len(json.dumps(message, ensure_ascii=False, default=str))
    except Exception:
        return len(str(message))


def _tools_chars(tools: Optional[list]) -> int:
    if not tools:
        return 0
    try:
        return len(json.dumps(tools, ensure_ascii=False, default=str))
    except Exception:
        return len(str(tools))


def request_chars(messages: list, tools: Optional[list] = None) -> int:
    """Serialized size of a request, counting tools the way the cap does."""
    return sum(_msg_chars(m) for m in messages) + _tools_chars(tools)


def _assistant_tool_call_ids(message: dict) -> set[str]:
    calls = message.get("tool_calls") or []
    if not isinstance(calls, list):
        return set()
    return {
        str(call.get("id") or call.get("call_id") or "")
        for call in calls
        if isinstance(call, dict)
    } - {""}


def _reconcile_tool_pairs(messages: list) -> tuple[list, int]:
    """Enforce strict 1:1 pairing between assistant ``tool_calls`` and results.

    Providers reject both an orphan ``tool`` result and an assistant
    ``tool_calls`` entry without its matching result (HTTP 400). Orphan results
    are dropped; unmatched ``tool_calls`` entries are removed from a copied
    assistant message, keeping the surviving pairs intact.
    """
    available: set[str] = set()
    resolved: set[str] = set()
    kept: list = []
    dropped = 0

    for message in messages:
        if not isinstance(message, dict):
            kept.append(message)
            continue
        role = str(message.get("role") or "")
        if role == "assistant":
            calls = message.get("tool_calls")
            if isinstance(calls, list) and calls:
                ids = _assistant_tool_call_ids(message)
                matched = [c for c in calls if isinstance(c, dict)
                           and str(c.get("id") or c.get("call_id") or "") in ids]
                # First pass collects *potential* ids; results are reconciled
                # in a second pass below once the whole window is known.
                available |= ids
                kept.append(message)
            else:
                kept.append(message)
        elif role == "tool":
            call_id = str(message.get("tool_call_id") or "")
            if call_id and call_id in available:
                resolved.add(call_id)
                kept.append(message)
            else:
                dropped += 1
        else:
            kept.append(message)

    # Second pass: strip assistant tool_calls with no corresponding result.
    out: list = []
    for message in kept:
        if isinstance(message, dict) and str(message.get("role") or "") == "assistant":
            calls = message.get("tool_calls")
            if isinstance(calls, list) and calls:
                matched = [
                    c for c in calls
                    if isinstance(c, dict)
                    and str(c.get("id") or c.get("call_id") or "") in resolved
                ]
                if len(matched) != len(calls):
                    copied = dict(message)
                    if matched:
                        copied["tool_calls"] = matched
                    else:
                        copied.pop("tool_calls", None)
                    out.append(copied)
                    continue
        out.append(message)
    return out, dropped


def sanitize_orphan_tool_messages(messages: list) -> tuple[list, int]:
    """Drop orphan ``tool`` results and unmatched ``assistant.tool_calls``."""
    return _reconcile_tool_pairs(messages)


def _shrink_tool_results(messages: list, head_chars: int, budget: int) -> list:
    """Shrink the largest ``tool`` contents until the tail fits ``budget``.

    Used when a single in-flight assistant(tool_calls) + tool-results group
    exceeds the character cap: dropping the assistant would orphan the tool
    results, so we trim result payloads instead and keep the pair intact.
    """
    current = head_chars + sum(_msg_chars(m) for m in messages)
    if current <= budget:
        return messages

    out = [dict(m) for m in messages]
    tool_indices = [
        i for i, m in enumerate(out)
        if isinstance(m, dict) and str(m.get("role") or "") == "tool"
        and isinstance(m.get("content"), str)
    ]
    if not tool_indices:
        return messages

    excess = current - budget + 8
    total_len = sum(len(out[i]["content"]) for i in tool_indices)
    if total_len > excess:
        for i in tool_indices:
            share = max(MIN_TOOL_CONTENT_CHARS, len(out[i]["content"]) - excess * len(out[i]["content"]) // total_len)
            out[i]["content"] = out[i]["content"][:share]

    for _ in range(32):
        current = head_chars + sum(_msg_chars(m) for m in out)
        if current <= budget:
            break
        biggest = max(tool_indices, key=lambda i: len(out[i]["content"]))
        content = out[biggest]["content"]
        if len(content) <= MIN_TOOL_CONTENT_CHARS:
            break
        cut = min(len(content), max(MIN_TOOL_CONTENT_CHARS, current - budget))
        out[biggest]["content"] = content[: len(content) - cut]

    return out


def fit_messages_to_char_budget(
    messages: list,
    max_chars: int,
    tools: Optional[list] = None,
) -> tuple[list, int]:
    """Return ``(fitted_messages, dropped_count)`` for a character cap.

    ``messages`` is never mutated. The system message (when present) is always
    kept; history is dropped oldest-first, resuming at a ``user`` turn or at
    the ``assistant(tool_calls)`` that owns an in-flight tool-result chain.
    When a single message cannot fit at all, its content is truncated instead
    of dropping the turn, so the model still sees the current request.
    """
    if not messages or not max_chars or max_chars <= 0:
        return messages, 0

    budget = max_chars - _tools_chars(tools) - SAFETY_MARGIN_CHARS
    if budget <= 0:
        # The tools alone exceed the cap. Callers decide what to do with the
        # toolset; trimming history further cannot help.
        return messages, 0

    sizes = [_msg_chars(m) for m in messages]
    if sum(sizes) <= budget:
        return messages, 0

    has_system = bool(messages) and str(messages[0].get("role") or "") == "system"
    head = messages[:1] if has_system else []
    head_chars = sizes[0] if has_system else 0
    body_start = 1 if has_system else 0

    # Walk backwards until the tail fits next to the system message.
    running = head_chars
    keep_from = len(messages)
    for index in range(len(messages) - 1, body_start - 1, -1):
        running += sizes[index]
        if running > budget:
            break
        keep_from = index

    if keep_from >= len(messages):
        # Even the newest message does not fit: keep the system prompt plus
        # the last message, truncated to the remaining room. A trailing tool
        # result without its assistant tool_calls is dropped by the caller's
        # sanitizer; here we preserve the turn shape as far as possible.
        last = messages[-1]
        room = max(0, budget - head_chars - 1)
        if isinstance(last, dict) and isinstance(last.get("content"), str):
            trimmed = dict(last)
            trimmed["content"] = trimmed["content"][:room]
            tail = [trimmed]
            # A trailing tool result must never be sent without the assistant
            # message that declared its tool_call_id.
            call_id = str(trimmed.get("tool_call_id") or "")
            if str(trimmed.get("role") or "") == "tool" and call_id:
                owner = next(
                    (m for m in reversed(messages[:-1])
                     if isinstance(m, dict)
                     and str(m.get("role") or "") == "assistant"
                     and call_id in _assistant_tool_call_ids(m)),
                    None,
                )
                if owner is not None:
                    tail.insert(0, owner)
            fitted = [*head, *tail]
            fitted, _ = sanitize_orphan_tool_messages(fitted)
            fitted = _shrink_tool_results(fitted, head_chars, budget)
        else:
            fitted = head or messages[:1]
        return fitted, len(messages) - len(fitted)

    # Prefer resuming at a complete user turn inside the fitted suffix.
    user_start = next(
        (i for i in range(keep_from, len(messages))
         if isinstance(messages[i], dict) and str(messages[i].get("role") or "") == "user"),
        None,
    )
    if user_start is not None:
        keep_from = user_start
    else:
        # Still inside a tool-call loop: snap BACKWARDS to the assistant
        # message that owns the pending tool results instead of advancing past
        # the tail (which previously left `[system, tool]` → HTTP 400).
        parent = None
        for i in range(min(keep_from, len(messages) - 1), body_start - 1, -1):
            m = messages[i]
            if isinstance(m, dict) and str(m.get("role") or "") == "assistant" and m.get("tool_calls"):
                parent = i
                break
        if parent is not None:
            keep_from = parent

    kept = [*head, *messages[keep_from:]]
    kept, _ = sanitize_orphan_tool_messages(kept)

    # A single in-flight tool-call round may be larger than the whole budget;
    # shrink tool result payloads rather than splitting the assistant/tool pair.
    if head_chars + sum(_msg_chars(m) for m in kept) > budget:
        kept = _shrink_tool_results(kept, head_chars, budget)

    return kept, len(messages) - len(kept)
