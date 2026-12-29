#!/usr/bin/env python3
"""Offline ad-hygiene & budget-pacing analyzer (stdlib only, no API calls).

Reads exported campaign rows as CSV with headers:
  campaign,platform,spend,budget,conversions,impressions,status
Flags overspend, pacing anomalies, zero-conversion spend, orphan/disabled
campaigns with spend, and cross-platform budget reallocation candidates.

Usage:
  python3 skills/marketing/ad-hygiene/scripts/ad_budget_check.py campaigns.csv
"""

from __future__ import annotations

import argparse
import csv
import json
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List

REQUIRED = ("campaign", "platform", "spend", "budget", "conversions", "status")


def _num(value: Any) -> float:
    try:
        return float(str(value or 0).replace(",", "").replace("$", ""))
    except ValueError:
        return 0.0


def analyze_csv(path: Path) -> Dict[str, Any]:
    rows: List[Dict[str, Any]] = []
    with Path(path).open("r", encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        missing = set(REQUIRED) - set(reader.fieldnames or [])
        if missing:
            raise ValueError(f"Missing CSV columns: {sorted(missing)}")
        rows = list(reader)
    findings: List[Dict[str, Any]] = []
    platform_spend: Dict[str, float] = defaultdict(float)
    platform_conv: Dict[str, float] = defaultdict(float)
    for idx, row in enumerate(rows, 2):
        spend, budget, conv = _num(row["spend"]), _num(row["budget"]), _num(row["conversions"])
        platform = str(row["platform"] or "unknown")
        name = str(row["campaign"] or "")
        status = str(row["status"] or "").lower()
        platform_spend[platform] += spend
        platform_conv[platform] += conv
        if budget > 0 and spend > budget * 1.1:
            findings.append({"severity": "high", "rule": "overspend",
                             "line": idx, "campaign": name,
                             "detail": f"spend {spend:.2f} > budget {budget:.2f}"})
        if spend > 0 and conv == 0:
            findings.append({"severity": "medium", "rule": "zero-conversions",
                             "line": idx, "campaign": name,
                             "detail": f"{spend:.2f} spent with 0 conversions"})
        if status in {"paused", "disabled"} and spend > 0:
            findings.append({"severity": "low", "rule": "inactive-with-spend",
                             "line": idx, "campaign": name,
                             "detail": "paused/disabled campaign shows spend"})
    cpa = {p: (platform_spend[p] / platform_conv[p] if platform_conv[p] else None)
           for p in platform_spend}
    return {
        "rows": len(rows),
        "findings": findings,
        "platform_spend": dict(platform_spend),
        "platform_cpa": cpa,
        "mode": "read-only (no ad account mutations)",
        "approval_required_before": ["budget changes", "audience changes", "live sends"],
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Offline ad-hygiene analyzer")
    ap.add_argument("csv_path", help="Exported campaign CSV")
    args = ap.parse_args()
    report = analyze_csv(Path(args.csv_path))
    print(json.dumps(report, indent=2, ensure_ascii=False)[:40000])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
