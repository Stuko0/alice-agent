#!/usr/bin/env python3
"""Read SEO settings from config.yaml (no secrets here).

Outputs JSON: {"site": "...", "sitemaps": [...], "inspect_urls": [...]}
GSC_SITE env overrides ``seo.site`` for one-off reports.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Dict, List


def load_seo_config(alice_home: Path | None = None) -> Dict[str, Any]:
    home = alice_home or Path(os.getenv("ALICE_HOME") or (Path.home() / ".alice"))
    data: Dict[str, Any] = {}
    cfg = home / "config.yaml"
    if cfg.is_file():
        try:
            import yaml
            loaded = yaml.safe_load(cfg.read_text(encoding="utf-8", errors="ignore")) or {}
            if isinstance(loaded, dict) and isinstance(loaded.get("seo"), dict):
                data = dict(loaded["seo"])
        except Exception:
            pass

    def _list(key: str) -> List[str]:
        raw = data.get(key) or []
        if isinstance(raw, str):
            return [p.strip() for p in raw.split(",") if p.strip()]
        if isinstance(raw, (list, tuple)):
            return [str(p).strip() for p in raw if str(p).strip()]
        return []

    return {
        "site": os.getenv("GSC_SITE", "").strip() or str(data.get("site") or "").strip(),
        "sitemaps": _list("sitemaps"),
        "inspect_urls": _list("inspect_urls"),
    }


if __name__ == "__main__":
    print(json.dumps(load_seo_config(), ensure_ascii=False))
