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
# Viewer links contain access tokens — never surface them in logs or chat.
_LIVE_URL_RE = re.compile(r"LIVE_URL=\S+|#token=\S+")


def _sandbox_config() -> Dict[str, Any]:
    cfg = _mobile_config().get("vercel_android") or {}
    return dict(cfg) if isinstance(cfg, dict) else {}


def _transport() -> str:
    return str(_mobile_config().get("transport") or "local").strip().lower()


def _sandbox_bin() -> str:
    return shutil.which("sandbox") or ""


def _sandbox_name() -> str:
    name = str(_sandbox_config().get("name") or "android").strip()
    if not _SERIAL_RE.match(name):
        raise ValueError("Invalid Vercel Sandbox name")
    return name


def _scrub_token(text: str) -> str:
    return _LIVE_URL_RE.sub("[redacted-viewer-link]", text or "")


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
    if _transport() == "vercel_android":
        return bool(_sandbox_bin())
    return bool(_adb_bin()) and any(d["state"] == "device" for d in _list_devices())


def _adb_cmd(args: List[str], device: Optional[str] = None) -> List[str]:
    if _transport() == "vercel_android":
        sb = _sandbox_bin()
        if not sb:
            raise RuntimeError("Vercel Sandbox CLI not found (`npm install -g sandbox`)")
        return [sb, "exec", _sandbox_name(), "--", "adb", *args]
    adb = _adb_bin()
    if not adb:
        raise RuntimeError("ADB not found; install Android platform-tools and set mobile.adb_path if needed")
    serial = _select_device(device)
    return [adb, "-s", serial, *args]


def _adb(*args: str, timeout: int = 30, device: Optional[str] = None) -> str:
    cmd = _adb_cmd(list(args), device)
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)
    if res.returncode != 0:
        detail = _scrub_token((res.stderr or res.stdout or "").strip()[:400])
        raise RuntimeError(f"adb {' '.join(args[:2])} failed: {detail}")
    return _scrub_token(res.stdout)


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
        cmd = _adb_cmd(["exec-out", "screencap", "-p"], device)
        res = subprocess.run(cmd, capture_output=True, timeout=30, check=False)
        if res.returncode != 0 or not res.stdout.startswith(b"\x89PNG"):
            raise RuntimeError(_scrub_token(
                (res.stderr.decode("utf-8", "replace") or "screencap failed")[:400]
            ))
        output.write_bytes(res.stdout)
        return {
            "success": True,
            "path": str(output),
            "bytes": len(res.stdout),
            "device": (
                "sandbox:" + _sandbox_name()
                if _transport() == "vercel_android"
                else _select_device(device)
            ),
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
        apk = Path(apk_path)
        if _transport() == "vercel_android":
            sb = _sandbox_bin()
            if not sb:
                raise RuntimeError("Vercel Sandbox CLI not found")
            remote = f"/tmp/{apk.name}"
            cp = subprocess.run([sb, "cp", str(apk), f"{_sandbox_name()}:{remote}"],
                                capture_output=True, text=True, timeout=180, check=False)
            if cp.returncode != 0:
                raise RuntimeError(_scrub_token((cp.stderr or cp.stdout or "sandbox cp failed")[:400]))
            _adb("install", "-r", remote, timeout=180, device=device)
        else:
            _adb("install", "-r", str(apk), timeout=180, device=device)
        return {"success": True, "action": "install", "apk": str(apk)}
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


def mobile_sandbox(action: str = "status") -> str:
    """Manage the Vercel Android Sandbox build-test loop (start/stop/status/reset).

    Viewer links and their tokens are redacted from all returned output.
    """
    def _run():
        if _transport() != "vercel_android":
            raise RuntimeError("Set mobile.transport: vercel_android in config.yaml first")
        sb = _sandbox_bin()
        if not sb:
            raise RuntimeError("Vercel Sandbox CLI not found (`npm install -g sandbox`)")
        cfg = _sandbox_config()
        name = _sandbox_name()
        act = str(action or "status").strip().lower()
        if act == "status":
            cmd = [sb, "ps"]
        elif act == "stop":
            cmd = [sb, "stop", name]
        elif act == "start":
            vcpus = max(1, min(int(cfg.get("vcpus") or 8), 8))
            region = str(cfg.get("region") or "iad1").strip()
            image = str(cfg.get("image") or "vercel-labs/sandbox/android:latest").strip()
            minutes = max(1, min(int(cfg.get("timeout_minutes") or 30), 60))
            cmd = [sb, "create", "--name", name, "--vcpus", str(vcpus),
                   "--timeout", f"{minutes}m", "-p", "8080", "--region", region,
                   "--image", image]
        elif act == "reset":
            cmd = [sb, "exec", name, "--", "android-up", "--wait", "--reset",
                   "--url", f"$({sb} domain {name} 8080)"]
        else:
            raise ValueError(f"Unknown sandbox action: {act}")
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=300, check=False)
        if res.returncode != 0:
            raise RuntimeError(_scrub_token((res.stderr or res.stdout or "sandbox command failed")[:600]))
        return {
            "success": True,
            "action": act,
            "sandbox": name,
            "output": _scrub_token((res.stdout or "").strip()[:2000]),
        }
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
_register("mobile_sandbox", mobile_sandbox,
          "Manage the Vercel Android Sandbox build-test loop (start/stop/status/reset).",
          {"action": {"type": "string", "enum": ["start", "stop", "status", "reset"]}}, "☁️")
