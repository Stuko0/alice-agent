#!/usr/bin/env python3
"""Generate a CycloneDX 1.5 SBOM from uv.lock (stdlib only, no network)."""

from __future__ import annotations

import argparse
import json
import re
import sys
import tomllib
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from scripts.release_core import read_version_sources  # noqa: E402


def build_sbom(root: Path = ROOT) -> dict:
    version = read_version_sources(root).get("alice_cli/__init__.py", "0.0.0")
    components = []
    lock = root / "uv.lock"
    if lock.exists():
        data = tomllib.loads(lock.read_text(encoding="utf-8"))
        seen = set()
        for pkg in data.get("package", []):
            name = pkg.get("name", "")
            ver = pkg.get("version", "")
            key = (name, ver)
            if not name or not ver or key in seen:
                continue
            seen.add(key)
            components.append({
                "type": "library",
                "name": name,
                "version": ver,
                "purl": f"pkg:pypi/{name}@{ver}",
            })
    components.sort(key=lambda c: (c["name"].lower(), c["version"]))
    return {
        "bomFormat": "CycloneDX",
        "specVersion": "1.5",
        "serialNumber": "urn:uuid:00000000-0000-4000-8000-000000000000",
        "version": 1,
        "metadata": {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "component": {
                "type": "application",
                "name": "alice-agent",
                "version": version,
                "purl": f"pkg:pypi/alice-agent@{version}",
            },
        },
        "components": components,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate CycloneDX SBOM from uv.lock")
    parser.add_argument("--output", default="sbom.cdx.json")
    args = parser.parse_args()
    sbom = build_sbom()
    out = Path(args.output)
    out.write_text(json.dumps(sbom, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Wrote {out} ({len(sbom['components'])} components, v{sbom['metadata']['component']['version']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
