"""Lesson lifecycle: evidence, verification and pruning (RSI atom A2.3).

Lessons are the delta write path of the self-improvement loop: one dated bullet
under a skill's ``## Lessons`` section. Two problems made them a liability:

* they had no evidence attached, so a wrong lesson was indistinguishable from a
  right one;
* they accumulated forever, so a skill slowly filled with unverified advice.

Line format (new):

    - 2026-12-20 [unverified] the retry needs a fresh session id (evidence: tool output ...)

A lesson seen a second time is marked ``[verified]`` instead of being appended
again, and the curator prunes ``[unverified]`` lessons once N sessions have
passed. Legacy lines without flags parse as unverified.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable, List, Optional, Tuple

LESSONS_HEADING = "## Lessons"

# Legacy bullets are "- DATE — text"; new ones are "- DATE [flag] text".
_LESSON_RE = re.compile(
    r"^-\s+(?P<date>\d{4}-\d{2}-\d{2})\s+(?:[—-]\s+)?"
    r"(?:(?P<flag>\[(?:verified|unverified)\]\s+))?"
    r"(?P<body>.+?)\s*$"
)
_EVIDENCE_RE = re.compile(r"\s*\(evidence:\s*(?P<evidence>.*)\)\s*$", re.IGNORECASE)


@dataclass(frozen=True)
class Lesson:
    date: str
    index: int
    text: str
    verified: bool
    evidence: str = ""

    @property
    def key(self) -> str:
        return lesson_key(self.text)


def lesson_key(text: str) -> str:
    """Normalized identity for "is this the same lesson again?"."""
    return " ".join(str(text or "").lower().split())


def parse_lesson(line: str, index: int = -1) -> Optional[Lesson]:
    match = _LESSON_RE.match(line.strip())

    if not match:
        return None

    body = match.group("body").strip()
    evidence = ""
    evidence_match = _EVIDENCE_RE.search(body)

    if evidence_match:
        evidence = evidence_match.group("evidence").strip()
        body = body[: evidence_match.start()].strip()

    return Lesson(
        date=match.group("date"),
        index=index,
        text=body,
        verified=(match.group("flag") or "").strip() == "[verified]",
        evidence=evidence,
    )


def render_lesson(
    text: str,
    *,
    date: str,
    verified: bool = False,
    evidence: str = "",
) -> str:
    body = " ".join(str(text or "").split())
    suffix = f" (evidence: {' '.join(str(evidence).split())})" if evidence else ""
    flag = "[verified]" if verified else "[unverified]"

    return f"- {date} {flag} {body}{suffix}"


def find_lessons_section(lines: List[str]) -> Optional[Tuple[int, int]]:
    """(heading index, exclusive end index) of the Lessons section."""
    for i, raw in enumerate(lines):
        stripped = raw.strip()

        if not stripped.startswith("## "):
            continue

        title = stripped[3:].strip().rstrip(":").lower()

        if title in {"lessons", "lessons learned"}:
            end = len(lines)

            for j in range(i + 1, len(lines)):
                if lines[j].strip().startswith("## "):
                    end = j
                    break

            return i, end

    return None


def lessons_in(text: str) -> List[Lesson]:
    lines = text.splitlines()
    section = find_lessons_section(lines)

    if section is None:
        return []

    heading, end = section
    out: List[Lesson] = []

    for index in range(heading + 1, end):
        lesson = parse_lesson(lines[index], index)

        if lesson is not None:
            out.append(lesson)

    return out


def select_prunable(
    lessons: List[Lesson],
    *,
    min_sessions: int,
    sessions_since: Callable[[str], int],
) -> List[Lesson]:
    """Unverified lessons old enough (in sessions) to be dropped."""
    if min_sessions <= 0:
        return []

    prunable: List[Lesson] = []

    for lesson in lessons:
        if lesson.verified:
            continue

        try:
            elapsed = int(sessions_since(lesson.date))
        except Exception:  # noqa: BLE001 - an unknown age is never a reason to prune
            continue

        if elapsed >= min_sessions:
            prunable.append(lesson)

    return prunable


def prune_unverified_lessons(
    text: str,
    *,
    min_sessions: int,
    sessions_since: Callable[[str], int],
) -> Tuple[str, List[Lesson]]:
    """Remove old unverified lessons. Returns (new text, pruned lessons).

    The text is returned unchanged (same object) when nothing is pruned.
    """
    lessons = lessons_in(text)

    if not lessons:
        return text, []

    prunable = select_prunable(lessons, min_sessions=min_sessions, sessions_since=sessions_since)

    if not prunable:
        return text, []

    drop = {lesson.index for lesson in prunable}
    lines = text.splitlines()
    kept = [line for index, line in enumerate(lines) if index not in drop]

    return "\n".join(kept) + ("\n" if text.endswith("\n") else ""), prunable
