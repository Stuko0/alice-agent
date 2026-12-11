"""Fit an API request into a hard character budget.

Some endpoints cap the *whole request* (system prompt + tools + history) in
characters rather than tokens — the keyless public endpoint used by the
"free" onboarding path allows 16,000 characters and answers HTTP 413 beyond
that. The agent normally never has to care: model context windows are large
enough that compression handles growth. A character-capped endpoint is a
different constraint, so ``model.max_request_chars`` enables this small,
provider-agnostic helper.

The trim is deliberately conservative about message shapes: it cuts whole
turns from the front and always resumes at a ``user`` message, so an
assistant ``tool_calls`` message never loses the ``tool`` results it pairs
with (that would be rejected by every OpenAI-compatible API).
"""

from __future__ import annotations

import json
from typing import Any, Optional

# Room for keys, JSON punctuation and provider-side accounting. The cap counts
# the serialized request, so an exact-size payload can still be a few bytes
# over once the transport re-serializes it.
SAFETY_MARGIN_CHARS = 256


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


def fit_messages_to_char_budget(
    messages: list,
    max_chars: int,
    tools: Optional[list] = None,
) -> tuple[list, int]:
    """Return ``(fitted_messages, dropped_count)`` for a character cap.

    ``messages`` is never mutated. The system message (when present) is always
    kept; history is dropped oldest-first, resuming at a ``user`` turn. When a
    single message cannot fit at all, its content is truncated instead of
    dropping the turn, so the model still sees the current request.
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

    # Resume at a user turn so assistant tool_calls / tool results stay paired.
    while keep_from < len(messages) and str(messages[keep_from].get("role") or "") != "user":
        keep_from += 1

    if keep_from >= len(messages):
        # Not even the newest message fits: keep the system prompt plus the
        # last message, truncated to the remaining room.
        if not messages:
            return messages, 0
        last = messages[-1]
        room = budget - head_chars - 1
        if room > 0 and isinstance(last.get("content"), str):
            trimmed = dict(last)
            trimmed["content"] = trimmed["content"][:room]
            return [*head, trimmed], len(messages) - len(head) - 1
        return head or messages[:1], len(messages) - len(head or messages[:1])

    kept = [*head, *messages[keep_from:]]
    return kept, len(messages) - len(kept)
