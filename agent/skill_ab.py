"""Deterministic A/B experiments for skill variants (RSI atom A4.2).

The last atom of the loop: once the library is measured and selected, changes
to a skill should be *compared*, not assumed. This module assigns units
(tasks, sessions, turns) to a variant by hashing, so the same unit always lands
in the same arm across processes and machines, and aggregates the outcomes into
a comparable table.

Pure and dependency-free; the caller decides what a unit and a result are.
"""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

DEFAULT_SALT = "alice-skill-ab-v1"


@dataclass(frozen=True)
class Variant:
    name: str
    weight: float = 1.0


def _normalize_variants(variants: Sequence[Any]) -> List[Variant]:
    out: List[Variant] = []

    for item in variants:
        if isinstance(item, Variant):
            variant = item
        elif isinstance(item, str):
            variant = Variant(name=item)
        elif isinstance(item, Mapping):
            variant = Variant(name=str(item.get("name") or ""), weight=float(item.get("weight") or 1.0))
        else:
            continue
        if variant.name and variant.weight > 0:
            out.append(variant)

    return out


def assign_variant(unit_key: str, variants: Sequence[Any], *, salt: str = DEFAULT_SALT) -> Optional[str]:
    """Deterministically assign one unit to a variant (weighted).

    The same ``unit_key`` + ``salt`` + variant list always yields the same arm,
    so a task can be re-run or resumed without flipping arms. Returns None when
    no variant is usable.
    """
    usable = _normalize_variants(variants)

    if not usable:
        return None

    total = sum(variant.weight for variant in usable)
    digest = hashlib.sha256(f"{salt}\x00{unit_key}".encode("utf-8", "ignore")).hexdigest()
    bucket = int(digest[:12], 16) % 1_000_000
    position = (bucket / 1_000_000) * total
    cursor = 0.0

    for variant in usable:
        cursor += variant.weight
        if position < cursor:
            return variant.name

    return usable[-1].name


def assign_many(
    unit_keys: Iterable[str], variants: Sequence[Any], *, salt: str = DEFAULT_SALT
) -> Dict[str, str]:
    """Assignment map for a batch of units (stable order)."""
    result: Dict[str, str] = {}

    for key in unit_keys:
        variant = assign_variant(key, variants, salt=salt)
        if variant is not None:
            result[str(key)] = variant

    return result


def aggregate_results(
    assignments: Mapping[str, str],
    results: Mapping[str, Any],
) -> Dict[str, Dict[str, Any]]:
    """Per-variant counts and rates from ``unit -> result`` maps.

    A result may be a bool (success), a number (score) or a dict with
    ``success`` and/or ``score``. Units without a result are ignored.
    """
    stats: Dict[str, Dict[str, Any]] = {}

    for unit, variant in assignments.items():
        if unit not in results:
            continue

        raw = results[unit]
        success = None
        score = None

        if isinstance(raw, bool):
            success = raw
            score = 1.0 if raw else 0.0
        elif isinstance(raw, (int, float)):
            score = float(raw)
            success = score >= 0.5
        elif isinstance(raw, Mapping):
            if raw.get("success") is not None:
                success = bool(raw.get("success"))
            if raw.get("score") is not None:
                score = float(raw.get("score"))
            if score is None and success is not None:
                score = 1.0 if success else 0.0

        entry = stats.setdefault(
            variant, {"n": 0, "success": 0, "rate": None, "mean_score": None, "_score_sum": 0.0}
        )
        entry["n"] += 1

        if success is True:
            entry["success"] += 1
        if score is not None:
            entry["_score_sum"] += score

    for entry in stats.values():
        n = entry["n"] or 1
        entry["rate"] = round(entry["success"] / n, 4)
        entry["mean_score"] = round(entry["_score_sum"] / n, 4)
        del entry["_score_sum"]

    return dict(sorted(stats.items()))


def two_proportion_p_value(
    success_a: int, n_a: int, success_b: int, n_b: int
) -> float:
    """Two-sided p-value for a difference in success rates (pooled z-test).

    A normal approximation, not an exact test: good enough to stop a 1-sample
    "winner" and deliberately conservative is the caller's job (alpha).
    Returns 1.0 when the test is undefined (empty arm, zero variance).
    """
    if n_a <= 0 or n_b <= 0:
        return 1.0

    rate_a = success_a / n_a
    rate_b = success_b / n_b
    pooled = (success_a + success_b) / (n_a + n_b)
    standard_error = math.sqrt(pooled * (1 - pooled) * (1 / n_a + 1 / n_b))

    if standard_error <= 0:
        return 1.0

    z = abs(rate_a - rate_b) / standard_error

    return round(math.erfc(z / math.sqrt(2)), 6)


def decide_winner(
    stats: Mapping[str, Mapping[str, Any]],
    *,
    min_samples: int = 10,
    min_lift: float = 0.1,
    alpha: float = 0.05,
) -> Dict[str, Any]:
    """Pick a winner only with enough samples, a real lift and significance.

    Returns ``{winner, reason, lift, p_value}`` where ``winner`` is None when
    the experiment is inconclusive ("insufficient evidence" / "no meaningful
    lift" / "not significant" / "no variants").
    """
    arms = [(name, entry) for name, entry in stats.items() if int(entry.get("n") or 0) > 0]

    if len(arms) < 2:
        return {"winner": None, "reason": "no variants", "lift": None, "p_value": None}

    if any(int(entry.get("n") or 0) < min_samples for _, entry in arms):
        return {"winner": None, "reason": "insufficient evidence", "lift": None, "p_value": None}

    ranked = sorted(
        arms,
        key=lambda item: (-(float(item[1].get("rate") or 0)), -(float(item[1].get("mean_score") or 0)), item[0]),
    )
    best_name, best = ranked[0]
    second_name, second = ranked[1]
    lift = round(float(best.get("rate") or 0) - float(second.get("rate") or 0), 4)

    if lift < min_lift:
        return {"winner": None, "reason": "no meaningful lift", "lift": lift, "p_value": None}

    p_value = two_proportion_p_value(
        int(best.get("success") or 0),
        int(best.get("n") or 0),
        int(second.get("success") or 0),
        int(second.get("n") or 0),
    )

    if p_value >= alpha:
        return {
            "winner": None,
            "reason": "not significant",
            "lift": lift,
            "p_value": p_value,
        }

    return {
        "winner": best_name,
        "reason": f"beats {second_name}",
        "lift": lift,
        "p_value": p_value,
    }


def ab_summary_lines(home: Optional[Path] = None) -> list[str]:
    """Render curator-report lines from frozen skill A/B eval sets (best-effort).

    Reads ``$ALICE_HOME/skills/.eval/*.json`` with ``assignments`` and
    ``results`` maps and applies :func:`decide_winner` — no new state files.
    """
    from alice_constants import get_alice_home

    root = (home or get_alice_home()) / "skills" / ".eval"
    if not root.is_dir():
        return []
    lines = ["## Skill A/B evidence", ""]
    found = False
    for path in sorted(root.glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            assignments = data.get("assignments")
            results = data.get("results")
            if not isinstance(assignments, dict) or not isinstance(results, dict) or not assignments:
                continue
            stats = aggregate_results(assignments, results)
            decision = decide_winner(stats)
            found = True
            winner = decision.get("winner") or "inconclusive"
            lines.append(f"- `{path.stem}`: winner=**{winner}** "
                         f"(reason: {decision.get('reason')}, lift: {decision.get('lift')}, "
                         f"p={decision.get('p_value')})")
        except Exception:
            continue
    if not found:
        return []
    lines.append("")
    return lines
