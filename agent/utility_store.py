"""Append-only turn-utility log (RSI atom A0.4).

One JSON line per finished turn: the observed utility, the skills that were in
play and the derived outcomes. It is the raw material later atoms use to select
skills by measured effect instead of by the model's self-report.

A JSONL file (``$ALICE_HOME/state/turn-utility.jsonl``) keeps this atom
independent of the session DB schema; a later atom can ingest it into SQLite
for dashboards without changing what is recorded here.
"""

from __future__ import annotations

import json
import logging
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from alice_constants import get_alice_home

logger = logging.getLogger(__name__)


def utility_log_path() -> Path:
    return get_alice_home() / "state" / "turn-utility.jsonl"


def append_turn_utility(record: Dict[str, Any]) -> Optional[Path]:
    """Append one turn record. Returns the path, or None when the write failed."""
    if not isinstance(record, dict):
        return None

    path = utility_log_path()
    payload = {"recorded_at": time.time(), **record}

    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(payload, ensure_ascii=False) + "\n")
        return path
    except OSError as exc:
        logger.debug("turn-utility append failed: %s", exc)
        return None


def read_turn_utility(limit: Optional[int] = None) -> List[Dict[str, Any]]:
    """Read records in order; malformed lines are skipped, not fatal."""
    path = utility_log_path()

    if not path.exists():
        return []

    records: List[Dict[str, Any]] = []

    try:
        with path.open("r", encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    value = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if isinstance(value, dict):
                    records.append(value)
    except OSError as exc:
        logger.debug("turn-utility read failed: %s", exc)
        return []

    if limit is not None and limit >= 0:
        return records[-limit:]

    return records
