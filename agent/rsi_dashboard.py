"""RSI dashboard data (RSI atom A4.1).

Reads the two stores the learning loop already writes:
  * the usage sidecar (per-skill activity, outcomes, versions),
  * the turn-utility log (per-turn task success, skills, distillation hints).

and produces one comparable snapshot: library size, skill-catalog prompt cost,
per-skill effectiveness and the task-success trend. Pure: stores in, dict out.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Optional

CHARS_PER_TOKEN = 4


def _day(timestamp: Any) -> str:
    try:
        value = float(timestamp)
    except (TypeError, ValueError):
        return "unknown"

    return datetime.fromtimestamp(value, tz=timezone.utc).strftime("%Y-%m-%d")


def _rate(helped: int, hurt: int) -> Optional[float]:
    evaluated = helped + hurt

    return round(helped / evaluated, 3) if evaluated else None


def skill_effectiveness(usage: Dict[str, Any]) -> List[Dict[str, Any]]:
    """One row per skill: state, outcomes, rate and the current version's rate."""
    rows: List[Dict[str, Any]] = []

    for name, record in (usage or {}).items():
        if not isinstance(record, dict):
            continue

        helped = int(record.get("helped_count") or 0)
        hurt = int(record.get("hurt_count") or 0)
        versions = [v for v in (record.get("versions") or []) if isinstance(v, dict)]
        current = versions[-1] if versions else None
        current_rate = None

        if current is not None:
            current_rate = _rate(int(current.get("helped") or 0), int(current.get("hurt") or 0))

        rows.append(
            {
                "name": str(name),
                "state": str(record.get("state") or "active"),
                "created_by": record.get("created_by"),
                "helped": helped,
                "hurt": hurt,
                "rate": _rate(helped, hurt),
                "use_count": int(record.get("use_count") or 0),
                "last_activity_at": record.get("last_used_at") or record.get("last_viewed_at"),
                "versions": len(versions),
                "current_version_rate": current_rate,
            }
        )

    return sorted(rows, key=lambda row: row["name"])


def success_trend(turn_records: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Task success per day, from the turn-utility log (oldest first)."""
    buckets: Dict[str, Dict[str, int]] = {}

    for record in turn_records:
        if not isinstance(record, dict):
            continue

        utility = record.get("utility") or {}
        day = _day(record.get("recorded_at") or utility.get("recorded_at") or 0)
        bucket = buckets.setdefault(day, {"turns": 0, "success": 0, "failed": 0, "unverified": 0})
        bucket["turns"] += 1

        success = utility.get("task_success")

        if success is True:
            bucket["success"] += 1
        elif success is False:
            bucket["failed"] += 1
        else:
            bucket["unverified"] += 1

    rows = []

    for day in sorted(buckets):
        bucket = buckets[day]
        rows.append(
            {
                "day": day,
                **bucket,
                "rate": round(bucket["success"] / bucket["turns"], 3) if bucket["turns"] else None,
            }
        )

    return rows


def degradation_alerts(
    usage: Dict[str, Any], *, min_evaluated: int = 3, max_drop: float = 0.2
) -> List[Dict[str, Any]]:
    """Skills whose current version underperforms the previous one (A10.2).

    Compares the last two versions' observed rates: a new version with enough
    decisive observations and a big drop is the signal that a merge or patch
    made things worse and should be reviewed or rolled back.
    """
    alerts: List[Dict[str, Any]] = []

    for name, record in (usage or {}).items():
        if not isinstance(record, dict):
            continue

        versions = [v for v in (record.get("versions") or []) if isinstance(v, dict)]

        if len(versions) < 2:
            continue

        previous, current = versions[-2], versions[-1]
        current_helped = int(current.get("helped") or 0)
        current_hurt = int(current.get("hurt") or 0)
        previous_helped = int(previous.get("helped") or 0)
        previous_hurt = int(previous.get("hurt") or 0)

        if current_helped + current_hurt < min_evaluated:
            continue
        if previous_helped + previous_hurt == 0:
            continue

        current_rate = current_helped / (current_helped + current_hurt)
        previous_rate = previous_helped / (previous_helped + previous_hurt)
        drop = previous_rate - current_rate

        if drop >= max_drop:
            alerts.append(
                {
                    "skill": str(name),
                    "previous_rate": round(previous_rate, 3),
                    "current_rate": round(current_rate, 3),
                    "drop": round(drop, 3),
                }
            )

    return sorted(alerts, key=lambda item: -item["drop"])


def build_rsi_dashboard(
    *,
    usage: Dict[str, Any],
    turn_records: Iterable[Dict[str, Any]],
    catalog_chars: int = 0,
    top: int = 5,
) -> Dict[str, Any]:
    """One snapshot of how the learning loop is doing."""
    records = [record for record in turn_records if isinstance(record, dict)]
    skills = skill_effectiveness(usage)

    by_state: Dict[str, int] = {}

    for row in skills:
        by_state[row["state"]] = by_state.get(row["state"], 0) + 1

    judged = [row for row in skills if row["rate"] is not None]

    hurting = sorted(judged, key=lambda row: (row["rate"], -row["hurt"]))[:top]
    proven = sorted(judged, key=lambda row: (-(row["rate"] or 0), -row["helped"]))[:top]

    try:
        from agent.distillation import aggregate_candidates

        distill = len(aggregate_candidates(records))
    except Exception:  # noqa: BLE001
        distill = 0

    # A6.2: credit by difference (skill rate vs its category base rate).
    try:
        from agent.skill_credit import credit_report

        credit = credit_report(records)
    except Exception:  # noqa: BLE001
        credit = {"base": {}, "skills": [], "outcomes": {}}

    trend = success_trend(records)
    totals = {
        "turns": sum(row["turns"] for row in trend),
        "success": sum(row["success"] for row in trend),
        "failed": sum(row["failed"] for row in trend),
        "unverified": sum(row["unverified"] for row in trend),
    }

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "library": {
            "skills": len(skills),
            "agent_created": sum(1 for row in skills if row.get("created_by") == "agent"),
            "by_state": by_state,
        },
        "catalog": {
            "chars": int(catalog_chars),
            "approx_tokens": round(int(catalog_chars) / CHARS_PER_TOKEN),
        },
        "success": {
            **totals,
            "rate": round(totals["success"] / totals["turns"], 3) if totals["turns"] else None,
            "trend": trend,
        },
        "top_hurting": hurting,
        "top_proven": proven,
        "distillation_suggestions": distill,
        "credit": {"base": credit.get("base") or {}, "top": (credit.get("skills") or [])[:top]},
        "alerts": degradation_alerts(usage),
        "skills": skills,
    }


def format_rsi_dashboard(data: Dict[str, Any]) -> str:
    """Compact human-readable rendering of :func:`build_rsi_dashboard`."""
    library = data.get("library") or {}
    states = library.get("by_state") or {}
    state_text = " · ".join(f"{state} {count}" for state, count in sorted(states.items())) or "none"
    catalog = data.get("catalog") or {}
    success = data.get("success") or {}
    lines = [
        "RSI dashboard",
        f"Library: {library.get('skills', 0)} skills ({state_text}) · agent-created {library.get('agent_created', 0)}",
        f"Catalog: {catalog.get('chars', 0):,} chars ≈ {catalog.get('approx_tokens', 0):,} tokens",
    ]

    rate = success.get("rate")
    lines.append(
        f"Task success: {success.get('turns', 0)} turns · "
        f"{'n/a' if rate is None else f'{rate:.0%}'} "
        f"({success.get('success', 0)} ok · {success.get('failed', 0)} failed · "
        f"{success.get('unverified', 0)} unverified)"
    )

    trend = (success.get("trend") or [])[-7:]

    if trend:
        lines.append("Trend (last days):")

        for row in trend:
            row_rate = row.get("rate")
            lines.append(
                f"  {row['day']}  {row['turns']:>3} turns  "
                f"{'n/a' if row_rate is None else f'{row_rate:.0%}'}  "
                f"({row['success']} ok · {row['failed']} failed · {row['unverified']} unverified)"
            )

    def _rows(label: str, rows: List[Dict[str, Any]]) -> None:
        lines.append(label)

        if not rows:
            lines.append("  (none with outcomes yet)")
            return

        for row in rows:
            lines.append(
                f"  {row['name']:<28} rate={row['rate']:.2f} "
                f"(helped {row['helped']}/hurt {row['hurt']}) use={row['use_count']} "
                f"state={row['state']}"
            )

    _rows("Top hurting:", data.get("top_hurting") or [])
    _rows("Top proven:", data.get("top_proven") or [])

    credit = data.get("credit") or {}
    base = (credit.get("base") or {}).get("overall")
    lines.append(f"Credit by difference (base {'n/a' if base is None else f'{base:.0%}'}):")

    if not credit.get("top"):
        lines.append("  (no decisive turns yet)")
    else:
        for row in credit["top"][:3]:
            lines.append(
                f"  {row['skill']:<28} {row['verdict']:<7} lift={row['lift']:+.2f} "
                f"({row['success']}/{row['n']})"
            )
    lines.append(f"Distillation suggestions: {data.get('distillation_suggestions', 0)}")

    alerts = data.get("alerts") or []
    lines.append("Degradation alerts:" if alerts else "Degradation alerts: none")

    for alert in alerts[:5]:
        lines.append(
            f"  ⚠ {alert['skill']:<28} {alert['previous_rate']:.2f} → {alert['current_rate']:.2f} "
            f"({alert['drop']:+.2f})"
        )

    return "\n".join(lines)
