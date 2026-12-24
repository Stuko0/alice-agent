"""Turn utility and skill-outcome derivation for Alice's learning loop.

This is the measurement spine of the RSI plan (atoms A0.1–A0.3):

* :func:`compute_turn_utility` turns one finished turn into observable numbers
  (verified success, tool errors, repeated calls, tokens, cost, duration).
* :func:`loaded_skills` attributes which skills were actually in play.
* :func:`derive_skill_outcomes` replaces the model's self-reported
  ``helped``/``hurt`` with an outcome derived from those observations.

Everything here is pure (messages in, values out) so the policy is testable
without a model, a DB or a gateway.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Tuple

from agent.tool_guardrails import classify_tool_failure

# Slash-loaded skills are expanded into a user message with this marker
# (agent/skill_commands.py::build_skill_invocation_message).
_SKILL_INVOCATION_RE = re.compile(r'user has invoked the "([^"]+)" skill')

# Conservative correction markers: only the opening of the user's message
# counts, and common polite phrases are excluded. A false negative costs one
# neutral sample; a false positive wrongly marks a good skill as harmful.
_CORRECTION_RE = re.compile(
    r"^\s*(?:no\b|nope\b|mal\b|incorrecto\b|eso no\b|as[ií] no\b|stop\b|para\b|"
    r"en vez de\b|mejor\b|corrige\b|corrigelo\b|corrígelo\b|fix\b|wrong\b|"
    r"that'?s not\b|not what i\b|i said\b|te dije\b)",
    re.IGNORECASE,
)
_CORRECTION_EXEMPT_RE = re.compile(
    r"^\s*(?:no worries\b|no problem\b|no thanks\b|no issue\b|not bad\b)",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class TurnUtility:
    """Observed outcome of one turn (A0.1)."""

    cost_usd: float = 0.0
    duration_s: float = 0.0
    evidence: Tuple[str, ...] = field(default_factory=tuple)
    interrupted: bool = False
    last_error_index: Optional[int] = None
    repeated_calls: int = 0
    task_success: Optional[bool] = None  # None = answered but unverified
    tokens: int = 0
    tool_errors: int = 0
    user_correction: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {
            "cost_usd": self.cost_usd,
            "duration_s": self.duration_s,
            "evidence": list(self.evidence),
            "interrupted": self.interrupted,
            "last_error_index": self.last_error_index,
            "repeated_calls": self.repeated_calls,
            "task_success": self.task_success,
            "tokens": self.tokens,
            "tool_errors": self.tool_errors,
            "user_correction": self.user_correction,
        }


def detect_user_correction(text: Optional[str]) -> bool:
    """Whether a following user message reads as a correction."""
    if not text:
        return False

    head = str(text).strip()[:160]

    if _CORRECTION_EXEMPT_RE.match(head):
        return False

    return bool(_CORRECTION_RE.match(head))


def _message_field(message: Any, key: str, default: Any = None) -> Any:
    if isinstance(message, dict):
        return message.get(key, default)

    return getattr(message, key, default)


def _tool_call_entries(messages: Iterable[Any]) -> Dict[str, Tuple[str, str]]:
    """call_id -> (tool name, canonical args)."""
    entries: Dict[str, Tuple[str, str]] = {}

    for message in messages:
        if _message_field(message, "role") != "assistant":
            continue

        for call in _message_field(message, "tool_calls") or []:
            if not isinstance(call, dict):
                call_id = getattr(call, "id", "") or ""
                function = getattr(call, "function", None)
                name = getattr(function, "name", "") or ""
                args = getattr(function, "arguments", "") or ""
            else:
                call_id = call.get("id") or ""
                function = call.get("function") or {}
                name = function.get("name") or ""
                args = function.get("arguments") or ""

            try:
                canonical = json.dumps(json.loads(args), sort_keys=True, ensure_ascii=False)
            except (TypeError, ValueError):
                canonical = str(args)

            entries[str(call_id)] = (str(name), canonical)

    return entries


def compute_turn_utility(
    messages: Iterable[Any],
    *,
    final_response: Optional[str] = None,
    interrupted: bool = False,
    usage: Optional[Dict[str, Any]] = None,
    started_at: Optional[float] = None,
    ended_at: Optional[float] = None,
    user_correction: bool = False,
) -> TurnUtility:
    """Summarize one turn into observable numbers (A0.1).

    ``task_success`` is deliberately three-valued: ``True`` only when the turn
    ended cleanly with no tool error after the last successful tool,
    ``False`` when it was interrupted, produced no answer, or ended on a tool
    error, and ``None`` when it answered despite earlier (recovered) errors.
    """
    message_list = list(messages)
    calls = _tool_call_entries(message_list)

    tool_errors = 0
    error_positions: List[int] = []
    ok_positions: List[int] = []

    for index, message in enumerate(message_list):
        if _message_field(message, "role") != "tool":
            continue

        call_id = str(_message_field(message, "tool_call_id", "") or "")
        tool_name = calls.get(call_id, ("", ""))[0] or str(_message_field(message, "tool_name", "") or "")
        content = _message_field(message, "content")
        failed, _reason = classify_tool_failure(tool_name, content if isinstance(content, str) else str(content))

        if failed:
            tool_errors += 1
            error_positions.append(index)
        else:
            ok_positions.append(index)

    call_counts = Counter(calls.values())
    repeated_calls = sum(count - 1 for count in call_counts.values() if count > 1)

    evidence: List[str] = []

    if interrupted:
        task_success: Optional[bool] = False
        evidence.append("interrupted")
    elif not (final_response or "").strip():
        task_success = False
        evidence.append("no_final_response")
    elif error_positions and (not ok_positions or error_positions[-1] > ok_positions[-1]):
        task_success = False
        evidence.append("ended_on_tool_error")
    elif tool_errors == 0:
        task_success = True
        evidence.append("clean_turn")
    else:
        task_success = None
        evidence.append("recovered_tool_errors")

    if tool_errors:
        evidence.append(f"tool_errors={tool_errors}")
    if repeated_calls:
        evidence.append(f"repeated_calls={repeated_calls}")
    if user_correction:
        evidence.append("user_correction")

    usage = usage or {}
    tokens = int(usage.get("total_tokens") or 0)

    if not tokens:
        tokens = int(usage.get("input_tokens") or 0) + int(usage.get("output_tokens") or 0)

    duration = 0.0

    if started_at is not None and ended_at is not None:
        duration = max(0.0, float(ended_at) - float(started_at))

    return TurnUtility(
        cost_usd=float(usage.get("cost_usd") or 0.0),
        duration_s=round(duration, 3),
        evidence=tuple(evidence),
        interrupted=bool(interrupted),
        last_error_index=error_positions[-1] if error_positions else None,
        repeated_calls=repeated_calls,
        task_success=task_success,
        tokens=tokens,
        tool_errors=tool_errors,
        user_correction=bool(user_correction),
    )


def _skill_load_events(messages: Iterable[Any]) -> List[Tuple[int, str]]:
    """(message index, skill name) for every skill load, in order (A6.1)."""
    events: List[Tuple[int, str]] = []

    for index, message in enumerate(messages):
        role = _message_field(message, "role")
        content = _message_field(message, "content")

        if role == "user" and isinstance(content, str):
            match = _SKILL_INVOCATION_RE.search(content)

            if match:
                events.append((index, match.group(1).strip()))

        if role != "assistant":
            continue

        for call in _message_field(message, "tool_calls") or []:
            if isinstance(call, dict):
                function = call.get("function") or {}
                name = function.get("name")
                args = function.get("arguments") or "{}"
            else:
                function = getattr(call, "function", None)
                name = getattr(function, "name", None)
                args = getattr(function, "arguments", "{}") or "{}"

            if name != "skill_view":
                continue

            try:
                parsed = json.loads(args) if isinstance(args, str) else (args or {})
            except (TypeError, ValueError):
                parsed = {}

            if isinstance(parsed, dict) and str(parsed.get("name") or "").strip():
                events.append((index, str(parsed["name"]).strip()))

    return events


def loaded_skills(messages: Iterable[Any]) -> List[str]:
    """Skills actually in play this turn, in first-seen order (A0.2).

    Two sources: ``skill_view`` tool calls and slash-invoked skills (expanded
    into a user message by the skill command layer).
    """
    seen: List[str] = []

    for _, name in _skill_load_events(messages):
        if name not in seen:
            seen.append(name)

    return seen


def skill_load_positions(messages: Iterable[Any]) -> Dict[str, int]:
    """First message index where each skill became exposed (A6.1).

    Earlier exposure wins: loading a skill twice keeps the first position,
    because that is when its guidance could start influencing the turn.
    """
    positions: Dict[str, int] = {}

    for index, name in _skill_load_events(messages):
        positions.setdefault(name, index)

    return positions


def derive_skill_outcomes(
    utility: TurnUtility,
    skills: Iterable[str],
    positions: Optional[Dict[str, int]] = None,
) -> Dict[str, str]:
    """Map the turn's observations to per-skill outcomes (A0.3, refined A6.1).

    When the turn failed at a known tool call, only skills exposed *before*
    that call are implicated: a skill loaded afterwards cannot have caused the
    failure and would otherwise be punished for it. Without positions (or
    without a failing call) the whole turn is attributed as before.
    """
    names = [str(skill) for skill in skills if skill]

    if not names:
        return {}

    if utility.task_success is False or utility.user_correction:
        if positions and utility.last_error_index is not None:
            return {
                name: (
                    "hurt"
                    if positions.get(name, utility.last_error_index) <= utility.last_error_index
                    else "neutral"
                )
                for name in names
            }

        return {name: "hurt" for name in names}

    if utility.task_success is True and utility.repeated_calls == 0:
        return {name: "helped" for name in names}

    return {name: "neutral" for name in names}
