"""Template: append-only hash-chained audit log (stdlib only)."""

from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict


class AuditLog:
    """JSONL event log where each record chains to the previous record hash."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._last_hash = self._current_tail_hash()

    def _current_tail_hash(self) -> str:
        if not self.path.is_file():
            return "0" * 64
        last = ""
        with self.path.open("r", encoding="utf-8") as fh:
            for line in fh:
                if line.strip():
                    last = line.strip()
        if not last:
            return "0" * 64
        return json.loads(last).get("chain_hash", "0" * 64)

    def append(self, actor: str, action: str, *, resource: str = "", outcome: str = "ok",
               meta: Dict[str, Any] | None = None) -> Dict[str, Any]:
        record = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "actor": actor,
            "action": action,
            "resource": resource,
            "outcome": outcome,
            "meta": meta or {},
            "prev_hash": self._last_hash,
        }
        body = json.dumps(record, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        chain = hashlib.sha256((self._last_hash + body).encode("utf-8")).hexdigest()
        record["chain_hash"] = chain
        fd = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        with os.fdopen(fd, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")
            fh.flush()
        self._last_hash = chain
        return record
