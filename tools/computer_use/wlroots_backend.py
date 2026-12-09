"""wlroots compositor backend (sway, river, niri, labwc, ...).

Uses `wlrctl` for the toplevel list/focus and `grim` + `ydotool` for capture
and input. The foreign-toplevel protocol exposes no window geometry, so
capture is full-screen and clicks are coordinate-based; AT-SPI remains the
widget-level path (the ATSPIBackend wrapper combines both).
"""

from __future__ import annotations

import base64
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional

from tools.computer_use.backend import (
    ActionResult,
    CaptureResult,
    ComputerUseBackend,
    UIElement,
)

_TIMEOUT = 20


def wlroots_available() -> bool:
    if sys.platform != "linux":
        return False
    # Hyprland has hyprctl; KWin/GNOME have their own backends.
    if shutil.which("hyprctl") or shutil.which("kdotool"):
        return False
    if not shutil.which("wlrctl"):
        return False
    if not shutil.which("grim") or not shutil.which("ydotool"):
        return False
    desktop = (os.environ.get("XDG_CURRENT_DESKTOP") or "").lower()
    return not any(x in desktop for x in ("gnome", "kde", "hyprland"))


def parse_toplevel_list(text: str) -> List[Dict[str, Any]]:
    """Parse `wlrctl toplevel list` (JSON or the plain text format)."""
    text = (text or "").strip()
    if not text:
        return []
    try:
        data = json.loads(text)
        if isinstance(data, list):
            return [d for d in data if isinstance(d, dict)]
    except ValueError:
        pass
    windows = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        m = re.match(r"^(0x[0-9a-fA-F]+|\d+)\s+(.*)$", line)
        if not m:
            continue
        wid, rest = m.group(1), m.group(2)
        parts = rest.split(None, 1)
        app_id = parts[0] if parts else ""
        title = parts[1] if len(parts) > 1 else ""
        windows.append({"id": wid, "app-id": app_id, "title": title})
    return windows


class WlrootsBackend(ComputerUseBackend):
    captures_fullscreen = True

    def __init__(self) -> None:
        self._last_windows: List[Dict[str, Any]] = []
        self._last_elements: List[UIElement] = []
        self._started = False

    def start(self) -> None:
        self._started = True

    def stop(self) -> None:
        self._started = False

    def is_available(self) -> bool:
        return wlroots_available()

    def capabilities(self) -> Dict[str, Any]:
        return {
            "backend": "wlroots",
            "platform": "linux",
            "compositor": "wlroots",
            "element_source": "windows",
            "input": "ydotool",
            "background_input": False,
            "fullscreen": True,
            "multi_monitor": True,
            "native_value": False,
        }

    def _windows(self) -> List[Dict[str, Any]]:
        proc = subprocess.run(
            ["wlrctl", "toplevel", "list"], capture_output=True, text=True,
            timeout=_TIMEOUT, check=False,
        )
        self._last_windows = parse_toplevel_list(proc.stdout or "")
        return self._last_windows

    def _target_window(self, app: Optional[str]) -> Dict[str, Any]:
        return self._target(app) or {}

    def _active_window(self) -> Dict[str, Any]:
        w = self._target(None)
        return {"class": w.get("app-id", ""), "title": w.get("title", "")} if w else {}

    def _target(self, app: Optional[str]) -> Optional[Dict[str, Any]]:
        windows = self._windows()
        if app:
            needle = app.lower()
            for w in windows:
                if needle in str(w.get("app-id", "")).lower() or needle in str(w.get("title", "")).lower():
                    return w
        return windows[0] if windows else None

    def _screenshot(self) -> Optional[bytes]:
        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as fh:
            out = fh.name
        try:
            proc = subprocess.run(["grim", out], capture_output=True, text=True, timeout=_TIMEOUT, check=False)
            path = Path(out)
            if proc.returncode != 0 or not path.exists():
                return None
            return path.read_bytes()
        finally:
            Path(out).unlink(missing_ok=True)

    def capture(self, mode="som", app=None, monitor=None):
        target = None if (monitor or (app and app.lower() in {"screen", "desktop", "fullscreen"})) else self._target(app)
        png = self._screenshot() if mode != "ax" else None
        self._last_elements = []
        width = height = 0
        if png:
            try:
                from PIL import Image

                with Image.open(io.BytesIO(png)) as img:
                    width, height = img.size
            except Exception:
                pass
        return CaptureResult(
            mode=mode,
            width=width,
            height=height,
            png_b64=base64.b64encode(png).decode("ascii") if png else None,
            elements=[],
            app=target.get("app-id", "") if target else "screen",
            window_title=target.get("title", "") if target else "wlroots desktop",
            png_bytes_len=len(png or b""),
            image_mime_type="image/png" if png else None,
            capabilities=self.capabilities(),
        )

    def _move(self, x: int, y: int) -> None:
        subprocess.run(["ydotool", "mousemove", str(x), str(y)], timeout=_TIMEOUT, check=False)

    def click(self, *, element=None, x=None, y=None, button="left", click_count=1, modifiers=None):
        if x is None or y is None:
            return ActionResult(ok=False, action="click", message="click needs x/y on wlroots (no window geometry)")
        self._move(int(x), int(y))
        code = {"left": "0xC0", "right": "0xC1", "middle": "0xC2"}.get(button, "0xC0")
        for _ in range(max(1, min(click_count, 2))):
            subprocess.run(["ydotool", "click", code], timeout=_TIMEOUT, check=False)
        return ActionResult(ok=True, action="click", message=f"clicked {button} at ({x},{y})")

    def type_text(self, text: str, element=None) -> ActionResult:
        if not text:
            return ActionResult(ok=True, action="type", message="nothing to type")
        cmd = ["wtype", "--", text] if shutil.which("wtype") else ["ydotool", "type", "--", text]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=_TIMEOUT, check=False)
        return ActionResult(ok=proc.returncode == 0, action="type",
                            message=f"typed {len(text)} chars" if proc.returncode == 0 else proc.stderr[:200])

    def set_value(self, value: str, element=None) -> ActionResult:
        return self.type_text(value)

    def key(self, keys: str) -> ActionResult:
        from tools.computer_use.wayland_backend import WaylandBackend

        return WaylandBackend().key(keys)

    def scroll(self, *, direction: str, amount: int = 3, element=None, x=None, y=None, modifiers=None):
        if x is not None and y is not None:
            self._move(int(x), int(y))
        sign = -1 if direction in ("up", "left") else 1
        proc = subprocess.run(
            ["ydotool", "scroll", str(sign * 15 * max(1, min(amount, 20)))],
            timeout=_TIMEOUT, check=False,
        )
        return ActionResult(ok=proc.returncode == 0, action="scroll", message=f"scrolled {direction} x{amount}")

    def drag(self, **kwargs) -> ActionResult:
        return ActionResult(ok=False, action="drag", message="drag is not implemented on wlroots yet")

    def list_apps(self) -> List[Dict[str, Any]]:
        return [
            {
                "name": str(w.get("app-id", "")),
                "bundle_id": str(w.get("app-id", "")),
                "pid": 0,
                "window_count": 1,
                "windows": [str(w.get("title", ""))],
            }
            for w in self._windows()
        ]

    def focus_app(self, app: str, raise_window: bool = False) -> ActionResult:
        target = self._target(app)
        if not target:
            return ActionResult(ok=False, action="focus", message=f"no toplevel matches {app!r}")
        proc = subprocess.run(
            ["wlrctl", "toplevel", "focus", str(target["id"])],
            capture_output=True, text=True, timeout=_TIMEOUT, check=False,
        )
        return ActionResult(ok=proc.returncode == 0, action="focus",
                            message=f"focused {app!r}" if proc.returncode == 0 else proc.stderr[:200])


__all__ = ["WlrootsBackend", "wlroots_available", "parse_toplevel_list"]
