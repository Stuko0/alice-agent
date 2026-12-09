#!/usr/bin/env python3
"""Windows UIA smoke test for the native computer-use backend.

Read-only: starts the backend, prints capabilities, lists top-level windows
and (optionally) starts Notepad to verify the UIA tree. No clicks or typing.

Run on a Windows host or the `computer-use-windows` GitHub Actions job:
    python scripts/computer_use_windows_smoke.py --with-notepad
"""

from __future__ import annotations

import json
import subprocess
import sys
import time


def main() -> int:
    from tools.computer_use.windows_backend import WindowsBackend, windows_backend_available

    if not windows_backend_available():
        print("windows-native backend unavailable: install uiautomation + mss")
        return 2

    backend = WindowsBackend()
    backend.start()
    print("capabilities:", json.dumps(backend.capabilities(), indent=2))

    if "--with-notepad" in sys.argv:
        proc = subprocess.Popen(["notepad.exe"])
        time.sleep(2.0)
    else:
        proc = None
    try:
        apps = backend.list_apps()
        print(f"top-level windows: {len(apps)}")
        for app in apps[:10]:
            print(f"  {app.get('name')!r} pid={app.get('pid')}")
        cap = backend.capture(mode="ax")
        print(f"UIA elements: {len(cap.elements)}")
        for el in cap.elements[:10]:
            print(f"  #{el.index} {el.role} {el.label[:50]!r} {el.bounds}")
        if proc is not None and not any(
            "notepad" in str(a.get("name", "")).lower()
            or "notepad" in str(a.get("windows", [])).lower()
            for a in apps
        ):
            print("notepad window not found in UIA list")
            return 1
    finally:
        if proc is not None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except Exception:
                proc.kill()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
