"""Credit by difference against a category base rate (RSI atom A6.2).

The first credit rule gave every skill loaded in a turn the same outcome. That
is too coarse: a skill only earns ``helped``/``hurt`` if the turns that loaded
it did *better or worse than comparable turns*. This module compares each
skill's success rate against the base rate of its category (or the overall
base when no category is known) and reports the lift.

Pure: turn records in, report out. It never writes outcomes; the caller decides
whether to feed them into the curator.
"""

from __future__ import annotations

import math
from typing import Any, Callable, Dict, Iterable, List, Optional

MIN_TURNS = 5
MIN_LIFT = 0.1

CategoryResolver = Callable[[str], Optional[str]]


def _success(record: Dict[str, Any]) -> Optional[bool]:
    utility = record.get("utility") or {}
    value = utility.get("task_success")

    return value if isinstance(value, bool) else None


def _skills(record: Dict[str, Any]) -> List[str]:
    return [str(skill) for skill in record.get("skills") or [] if skill]


def _category(skill: str, category_of: Optional[CategoryResolver]) -> str:
    if category_of:
        return str(category_of(skill) or "general")

    return skill.split("/", 1)[0] if "/" in skill else "general"


def _rate(successes: int, total: int) -> Optional[float]:
    return round(successes / total, 4) if total else None


def _wilson(successes: int, total: int, z: float = 1.96) -> Optional[List[float]]:
    """95% Wilson interval (small samples, stays inside [0, 1])."""
    if total <= 0:
        return None

    p = successes / total
    denominator = 1 + z * z / total
    centre = (p + z * z / (2 * total)) / denominator
    margin = z * math.sqrt((p * (1 - p) + z * z / (4 * total)) / total) / denominator

    return [round(max(0.0, centre - margin), 4), round(min(1.0, centre + margin), 4)]


def base_rates(
    records: Iterable[Dict[str, Any]], category_of: Optional[CategoryResolver] = None
) -> Dict[str, Any]:
    """Overall and per-category success rate over decisive turns."""
    decisive = [
        (record, _skills(record))
        for record in records
        if isinstance(record, dict) and _success(record) is not None
    ]

    overall = _rate(sum(1 for record, _ in decisive if _success(record)), len(decisive))
    per_category: Dict[str, List[int]] = {}

    for record, skills in decisive:
        for category in {_category(skill, category_of) for skill in skills}:
            entry = per_category.setdefault(category, [0, 0])
            entry[1] += 1
            if _success(record):
                entry[0] += 1

    return {
        "overall": overall,
        "turns": len(decisive),
        "by_category": {
            category: _rate(successes, total) for category, (successes, total) in per_category.items()
        },
    }


def credit_report(
    records: Iterable[Dict[str, Any]],
    *,
    min_turns: int = MIN_TURNS,
    min_lift: float = MIN_LIFT,
    category_of: Optional[CategoryResolver] = None,
) -> Dict[str, Any]:
    """Per-skill rate vs base rate, with a helped/hurt/neutral verdict.

    A skill needs ``min_turns`` decisive turns and ``min_lift`` absolute
    difference to get a non-neutral verdict. Rows are sorted by lift (best
    first); ``outcomes`` maps every seen skill to its verdict.
    """
    record_list = [record for record in records if isinstance(record, dict)]
    bases = base_rates(record_list, category_of)
    tally: Dict[str, Dict[str, int]] = {}

    for record in record_list:
        success = _success(record)

        if success is None:
            continue

        for skill in set(_skills(record)):
            entry = tally.setdefault(skill, {"n": 0, "success": 0})
            entry["n"] += 1
            if success:
                entry["success"] += 1

    rows: List[Dict[str, Any]] = []
    outcomes: Dict[str, str] = {}

    for skill, entry in tally.items():
        rate = _rate(entry["success"], entry["n"])
        base = bases["by_category"].get(_category(skill, category_of), bases["overall"])
        lift = round(rate - base, 4) if rate is not None and base is not None else None

        if entry["n"] < min_turns or lift is None:
            verdict, reason = "neutral", "insufficient evidence"
        elif lift >= min_lift:
            verdict, reason = "helped", f"rate {rate:.2f} vs base {base:.2f}"
        elif lift <= -min_lift:
            verdict, reason = "hurt", f"rate {rate:.2f} vs base {base:.2f}"
        else:
            verdict, reason = "neutral", "within noise"

        outcomes[skill] = verdict
        interval = _wilson(entry["success"], entry["n"])
        # Significant = the base rate falls outside the skill's interval, so
        # the difference is unlikely to be sampling noise.
        significant = bool(interval and base is not None and not (interval[0] <= base <= interval[1]))
        rows.append(
            {
                "skill": skill,
                "category": _category(skill, category_of),
                "n": entry["n"],
                "success": entry["success"],
                "rate": rate,
                "wilson": interval,
                "base_rate": base,
                "lift": lift,
                "significant": significant,
                "verdict": verdict,
                "reason": reason,
            }
        )

    rows.sort(key=lambda row: (-(row["lift"] if row["lift"] is not None else 0.0), row["skill"]))

    return {"base": bases, "skills": rows, "outcomes": outcomes}
