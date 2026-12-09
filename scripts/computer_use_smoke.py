#!/usr/bin/env python3
"""Read-only computer_use smoke test.

Prints the effective backend, its capability matrix and the first elements
from an AX capture. Safe to run on a live desktop: no clicks, typing or
focus changes.

Usage:
    python scripts/computer_use_smoke.py [app]
"""

from __future__ import annotations

import json
import sys


def main() -> int:
    from tools.computer_use.tool import _get_backend

    app = sys.argv[1] if len(sys.argv) > 1 else None
    backend = _get_backend()
    caps = backend.capabilities()
    print("capabilities:", json.dumps(caps, ensure_ascii=False, indent=2))
    cap = backend.capture(mode="ax", app=app)
    print(f"capture: {len(cap.elements)} element(s), app={cap.app!r}")
    for el in cap.elements[:15]:
        print(f"  #{el.index} {el.role} {el.label[:60]!r} {el.bounds}")
    if not cap.elements:
        print("no elements: the app may expose a partial accessibility tree (use vision fallback)")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
