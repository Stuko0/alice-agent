"""Android QA tools over ADB (service-gated ``mobile`` toolset).

Local/emulator Android development and QA with screenshots:

* ``mobile_devices``      — list connected devices/emulators
* ``mobile_screenshot``   — capture PNG via ``adb exec-out screencap -p``
                            (feed the returned path to ``vision_analyze``)
* ``mobile_tap``          — tap at (x, y)
* ``mobile_swipe``        — swipe from (x1, y1) to (x2, y2)
* ``mobile_input_text``   — type text into the focused field
* ``mobile_install_apk``  — ``adb install -r <apk>``
* ``mobile_ui_dump``      — ``uiautomator dump`` accessibility XML
* ``mobile_logcat``       — recent logcat lines

Configuration in ``config.yaml`` under ``mobile``:
``adb_path`` (optional explicit binary) and ``default_device`` (serial).
No new ``ALICE_*`` env vars for non-secret behavior.
"""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional

from alice_constants import get_alice_home
from tools.registry import registry, tool_error

logger = logging.getLogger(__name__)

_DEVICE_LINE_RE = re.compile(r"^(\S+)\s+(device|unauthorized|offline)\b")
_SERIAL_RE = re.compile(r"^[A-Za-z0-9:._-]+$")


def _mobile_config() -> Dict[str, Any]:
    try:
        from alice_cli.config import read_raw_config
        section = (read_raw_config() or {}).get("mobile") or {}
        return dict(section) if isinstance(section, dict) else {}
    except Exception:
        return {}


def _adb_bin() -> str:
    cfg = _mobile_config()
    explicit = str(cfg.get("adb_path") or "").strip()
    if explicit and os.path.isfile(explicit) and os.access(explicit, os.X_OK):
        return explicit
    return shutil.which("adb") or ""


def _select_device(device: Optional[str] = None) -> str:
    candidate = str(device or _mobile_config().get("default_device") or "").strip()
    if candidate:
        if not _SERIAL_RE.match(candidate):
            raise ValueError("Invalid ADB device serial")
        return candidate
    devices = _list_devices()
    online = [d["serial"] for d in devices if d["state"] == "device"]
    if len(online) == 1:
        return online[0]
    if not online:
        raise RuntimeError("No ADB device or emulator connected (run `adb devices`)")
    raise RuntimeError(f"Multiple ADB devices connected {online}; pass `device` explicitly")


def _list_devices() -> List[Dict[str, str]]:
    adb = _adb_bin()
    if not adb:
        return []
    try:
        out = subprocess.run(
            [adb, "devices"], capture_output=True, text=True, timeout=3, check=False
        )
    except (OSError, subprocess.SubprocessError):
        return []
    if out.returncode != 0:
        return []
    result = []
    for line in out.stdout.splitlines()[1:]:
        m = _DEVICE_LINE_RE.match(line.strip())
        if m:
            result.append({"serial": m.group(1), "state": m.group(2)})
    return result


def check_mobile_requirements() -> bool:
    return bool(_adb_bin()) and any(d["state"] == "device" for d in _list_devices())


def _adb(*args: str, timeout: int = 30, device: Optional[str] = None) -> str:
    adb = _adb_bin()
    if not adb:
        raise RuntimeError("ADB not found; install Android platform-tools and set mobile.adb_path if needed")
    serial = _select_device(device)
    cmd = [adb, "-s", serial, *args]
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)
    if res.returncode != 0:
        detail = (res.stderr or res.stdout or "").strip()[:400]
        raise RuntimeError(f"adb {' '.join(args[:2])} failed: {detail}")
    return res.stdout


def _payload(fn):
    try:
        return json.dumps(fn(), ensure_ascii=False)
    except Exception as exc:
        return tool_error(str(exc))


def _validate_coords(*values: Any) -> List[int]:
    nums = []
    for v in values:
        try:
            nums.append(int(v))
        except (TypeError, ValueError) as exc:
            raise ValueError("Coordinates must be integers") from exc
        if nums[-1] < 0:
            raise ValueError("Coordinates must be non-negative")
    return nums


def mobile_devices() -> str:
    """List connected Android devices and emulators via ADB."""
    return _payload(lambda: {"success": True, "devices": _list_devices(), "adb": _adb_bin() or None})


def mobile_screenshot(path: str = "", device: str = "") -> str:
    """Capture the Android screen to a PNG file for vision_analyze."""
    def _run():
        output = Path(path) if path else get_alice_home() / "cache" / "mobile" / "screenshot.png"
        output.parent.mkdir(parents=True, exist_ok=True)
        adb = _adb_bin()
        if not adb:
            raise RuntimeError("ADB not found")
        serial = _select_device(device)
        res = subprocess.run(
            [adb, "-s", serial, "exec-out", "screencap", "-p"],
            capture_output=True, timeout=30, check=False,
        )
        if res.returncode != 0 or not res.stdout.startswith(b"\x89PNG"):
            raise RuntimeError((res.stderr.decode("utf-8", "replace") or "screencap failed")[:400])
        output.write_bytes(res.stdout)
        return {
            "success": True,
            "path": str(output),
            "bytes": len(res.stdout),
            "device": serial,
            "hint": "Pass 'path' to vision_analyze to inspect the screen.",
        }
    return _payload(_run)


def mobile_tap(x: Any, y: Any, device: str = "") -> str:
    """Tap a screen coordinate on the Android device."""
    def _run():
        px, py = _validate_coords(x, y)
        _adb("shell", "input", "tap", str(px), str(py), device=device)
        return {"success": True, "action": "tap", "x": px, "y": py}
    return _payload(_run)


def mobile_swipe(x1: Any, y1: Any, x2: Any, y2: Any, duration_ms: int = 300, device: str = "") -> str:
    """Swipe between two screen coordinates."""
    def _run():
        coords = _validate_coords(x1, y1, x2, y2)
        ms = max(50, min(int(duration_ms), 5000))
        _adb("shell", "input", "swipe", *[str(c) for c in coords], str(ms), device=device)
        return {"success": True, "action": "swipe", "from": coords[:2], "to": coords[2:]}
    return _payload(_run)


def mobile_input_text(text: str, device: str = "") -> str:
    """Type text into the focused Android input field."""
    def _run():
        if not text:
            raise ValueError("text is required")
        _adb("shell", "input", "text", text.replace(" ", "%s"), device=device)
        return {"success": True, "action": "input_text", "chars": len(text)}
    return _payload(_run)


def mobile_install_apk(apk_path: str, device: str = "") -> str:
    """Install (or reinstall) an APK on the connected Android device."""
    def _run():
        if not apk_path or not Path(apk_path).is_file():
            raise ValueError(f"APK not found: {apk_path}")
        _adb("install", "-r", str(apk_path), timeout=180, device=device)
        return {"success": True, "action": "install", "apk": str(apk_path)}
    return _payload(_run)


def mobile_ui_dump(device: str = "") -> str:
    """Dump the Android UI accessibility hierarchy as XML."""
    def _run():
        remote = "/sdcard/window_dump.xml"
        _adb("shell", "uiautomator", "dump", remote, device=device)
        xml = _adb("shell", "cat", remote, device=device)
        return {"success": True, "xml": xml[:40000], "truncated": len(xml) > 40000}
    return _payload(_run)


def mobile_logcat(lines: int = 100, tag: str = "", device: str = "") -> str:
    """Read recent Android logcat lines (optionally filtered by tag)."""
    def _run():
        count = max(1, min(int(lines), 1000))
        args = ["logcat", "-d", "-t", str(count)]
        if tag:
            if not re.match(r"^[A-Za-z0-9_.:-]+$", tag):
                raise ValueError("Invalid logcat tag")
            args += ["-s", tag]
        return {"success": True, "log": _adb("shell", *args, device=device)[:40000]}
    return _payload(_run)


def _register(name: str, fn, description: str, params: Dict[str, Any], emoji: str) -> None:
    registry.register(
        name=name,
        toolset="mobile",
        schema={
            "name": name,
            "description": description,
            "parameters": {"type": "object", "properties": params, "required": []},
        },
        handler=lambda args, **kw: fn(**{
            k: args.get(k) for k in params if k in args
        }),
        check_fn=check_mobile_requirements,
        emoji=emoji,
    )


_DEVICE_PARAM = {"type": "string", "description": "Optional ADB device serial"}
_register("mobile_devices", mobile_devices,
          "List connected Android devices and emulators via ADB.", {}, "📱")
_register("mobile_screenshot", mobile_screenshot,
          "Capture an Android screen to a PNG path for vision_analyze.",
          {"path": {"type": "string", "description": "Optional output PNG path"}, "device": _DEVICE_PARAM}, "📸")
_register("mobile_tap", mobile_tap,
          "Tap a coordinate (x, y) on the Android screen.",
          {"x": {"type": "integer"}, "y": {"type": "integer"}, "device": _DEVICE_PARAM}, "👆")
_register("mobile_swipe", mobile_swipe,
          "Swipe between two coordinates on the Android screen.",
          {"x1": {"type": "integer"}, "y1": {"type": "integer"},
           "x2": {"type": "integer"}, "y2": {"type": "integer"},
           "duration_ms": {"type": "integer"}, "device": _DEVICE_PARAM}, "↔️")
_register("mobile_input_text", mobile_input_text,
          "Type text into the focused Android input field.",
          {"text": {"type": "string"}, "device": _DEVICE_PARAM}, "⌨️")
_register("mobile_install_apk", mobile_install_apk,
          "Install or reinstall an APK on the connected Android device.",
          {"apk_path": {"type": "string"}, "device": _DEVICE_PARAM}, "📦")
_register("mobile_ui_dump", mobile_ui_dump,
          "Dump the Android UI accessibility hierarchy as XML.",
          {"device": _DEVICE_PARAM}, "🧱")
_register("mobile_logcat", mobile_logcat,
          "Read recent Android logcat output, optionally filtered by tag.",
          {"lines": {"type": "integer"}, "tag": {"type": "string"}, "device": _DEVICE_PARAM}, "📄")
