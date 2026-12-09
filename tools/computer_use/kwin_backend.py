"""KWin (KDE Plasma Wayland/X11) computer-use backend.

Uses `kdotool` for window enumeration/activation and input, and `spectacle`
for capture. It exposes windows, not widgets; AT-SPI remains the widget-level
path when the app publishes a tree (the ATSPI backend wraps the compositor
backend for capture/input).
"""

from __future__ import annotations

import base64
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from tools.computer_use.backend import (
    ActionResult,
    CaptureResult,
    ComputerUseBackend,
    UIElement,
)

_TIMEOUT = 15


def _run(argv: List[str], timeout: float = _TIMEOUT) -> subprocess.CompletedProcess:
    return subprocess.run(argv, capture_output=True, text=True, timeout=timeout, check=False)


def kwin_available() -> bool:
    if sys.platform != "linux":
        return False
    desktop = (os.environ.get("XDG_CURRENT_DESKTOP") or "").lower()
    return bool(shutil.which("kdotool")) and "kde" in desktop


class KWinBackend(ComputerUseBackend):
    def __init__(self) -> None:
        self._started = False
        self._last_elements: List[UIElement] = []

    def start(self) -> None:
        self._started = True

    def stop(self) -> None:
        self._started = False
        self._last_elements = []

    def is_available(self) -> bool:
        return kwin_available()

    def capabilities(self) -> Dict[str, Any]:
        return {
            "backend": "kwin",
            "platform": "linux",
            "compositor": "kwin",
            "element_source": "windows",
            "input": "kdotool" if shutil.which("kdotool") else "none",
            "background_input": False,
            "fullscreen": bool(shutil.which("spectacle")),
            "multi_monitor": True,
            "native_value": False,
        }

    # ── Window helpers ──────────────────────────────────────────────
    def _window_ids(self) -> List[str]:
        proc = _run(["kdotool", "search", "--name", ".*", "--onlyvisible"])
        return [line.strip() for line in (proc.stdout or "").splitlines() if line.strip()]

    def _info(self, wid: str) -> Dict[str, Any]:
        name = _run(["kdotool", "getwindowname", wid]).stdout.strip()
        cls = _run(["kdotool", "getwindowclassname", wid]).stdout.strip()
        geo = _run(["kdotool", "getwindowgeometry", "--shell", wid]).stdout
        bounds = (0, 0, 0, 0)
        for line in (geo or "").splitlines():
            if "=" not in line:
                continue
            key, value = line.split("=", 1)
            value = value.strip()
            if key.strip() == "X":
                x = int(float(value))
            elif key.strip() == "Y":
                y = int(float(value))
            elif key.strip() == "WIDTH":
                w = int(float(value))
            elif key.strip() == "HEIGHT":
                h = int(float(value))
        try:
            bounds = (x, y, w, h)
        except Exception:
            bounds = (0, 0, 0, 0)
        return {"id": wid, "class": cls, "title": name, "bounds": bounds}

    def _target_window(self, app: Optional[str]) -> Dict[str, Any]:
        return self._target(app) or {}

    def _active_window(self) -> Dict[str, Any]:
        target = self._target(None)
        if not target:
            return {}
        x, y, w, h = target["bounds"]
        return {
            "class": target["class"],
            "title": target["title"],
            "at": [x, y],
            "size": [w, h],
        }

    def _target(self, app: Optional[str]) -> Optional[Dict[str, Any]]:
        infos = [self._info(wid) for wid in self._window_ids()]
        if app:
            needle = app.lower()
            for info in infos:
                if needle in info["class"].lower() or needle in info["title"].lower():
                    return info
        active = _run(["kdotool", "getactivewindow"]).stdout.strip()
        for info in infos:
            if info["id"] == active:
                return info
        return infos[0] if infos else None

    # ── Capture ─────────────────────────────────────────────────────
    def _grab(self, full: bool = False) -> Optional[bytes]:
        if not shutil.which("spectacle"):
            return None
        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as fh:
            out = fh.name
        try:
            argv = ["spectacle", "-b", "-n", "-o", out]
            argv += ["-f"] if full else ["-a"]
            proc = _run(argv, 30)
            path = Path(out)
            if proc.returncode != 0 or not path.exists():
                return None
            return path.read_bytes()
        finally:
            Path(out).unlink(missing_ok=True)

    def capture(
        self,
        mode: str = "som",
        app: Optional[str] = None,
        monitor: Optional[str] = None,
    ) -> CaptureResult:
        screen = bool(monitor or (app and app.lower() in {"screen", "desktop", "fullscreen"}))
        target = None if screen else self._target(app)
        png = self._grab(full=screen) if mode != "ax" else None
        elements: List[UIElement] = []
        if mode in ("ax", "som"):
            infos = [self._info(wid) for wid in self._window_ids()]
            if target:
                infos = [i for i in infos if i["id"] == target["id"]]
            origin = target["bounds"][:2] if target else (0, 0)
            for i, info in enumerate(infos, start=1):
                x, y, w, h = info["bounds"]
                elements.append(
                    UIElement(
                        index=i,
                        role="window",
                        label=f"{info['class']}: {info['title']}".strip(": "),
                        bounds=(x - origin[0], y - origin[1], w, h),
                        app=info["class"],
                        window_id=int(info["id"]) if str(info["id"]).isdigit() else 0,
                        attributes={"kwin_id": info["id"]},
                        element_token=f"{info['id']}|kwin",
                    )
                )
        self._last_elements = elements
        width = height = 0
        if png:
            try:
                from PIL import Image

                with Image.open(io.BytesIO(png)) as img:
                    width, height = img.size
            except Exception:
                pass
            if mode == "som" and elements:
                try:
                    from PIL import Image, ImageDraw

                    img = Image.open(io.BytesIO(png)).convert("RGB")
                    draw = ImageDraw.Draw(img, "RGBA")
                    for el in elements:
                        x, y, w, h = el.bounds
                        draw.rectangle([x, y, x + w, y + h], outline=(240, 90, 90, 220), width=2)
                        draw.text((x + 6, y + 6), str(el.index), fill=(255, 230, 90))
                    buf = io.BytesIO()
                    img.save(buf, format="PNG")
                    png = buf.getvalue()
                except Exception:
                    pass
        return CaptureResult(
            mode=mode,
            width=width,
            height=height,
            png_b64=base64.b64encode(png).decode("ascii") if png else None,
            elements=elements if mode in ("ax", "som") else [],
            app=target["class"] if target else "",
            window_title=target["title"] if target else "",
            png_bytes_len=len(png or b""),
            image_mime_type="image/png" if png else None,
            capabilities=self.capabilities(),
        )

    # ── Actions ─────────────────────────────────────────────────────
    def _element(self, index: Optional[int]) -> Optional[UIElement]:
        if index is None:
            return None
        return next((e for e in self._last_elements if e.index == index), None)

    def click(self, *, element=None, x=None, y=None, button="left", click_count=1, modifiers=None):
        el = self._element(element)
        if el is not None:
            x, y = el.center()
        if x is None or y is None:
            return ActionResult(ok=False, action="click", message="click needs element or x/y")
        _run(["kdotool", "mousemove", str(x), str(y)])
        code = {"left": "1", "middle": "2", "right": "3"}.get(button, "1")
        for _ in range(max(1, min(click_count, 2))):
            _run(["kdotool", "click", code])
        return ActionResult(ok=True, action="click", message=f"clicked {button} at ({x},{y})")

    def type_text(self, text: str, element: Optional[int] = None) -> ActionResult:
        el = self._element(element)
        if el is not None:
            _run(["kdotool", "windowactivate", str(el.attributes.get("kwin_id", ""))])
        if not text:
            return ActionResult(ok=True, action="type", message="nothing to type")
        proc = _run(["kdotool", "type", "--clearmodifiers", "--", text])
        return ActionResult(ok=proc.returncode == 0, action="type",
                            message=f"typed {len(text)} chars" if proc.returncode == 0 else proc.stderr[:200])

    def set_value(self, value: str, element: Optional[int] = None) -> ActionResult:
        return self.type_text(value, element=element)

    def key(self, keys: str) -> ActionResult:
        proc = _run(["kdotool", "key", keys])
        return ActionResult(ok=proc.returncode == 0, action="key",
                            message=f"sent {keys}" if proc.returncode == 0 else proc.stderr[:200])

    def scroll(self, *, direction: str, amount: int = 3, element=None, x=None, y=None, modifiers=None):
        el = self._element(element)
        if el is not None:
            x, y = el.center()
        if x is not None and y is not None:
            _run(["kdotool", "mousemove", str(x), str(y)])
        code = {"up": "4", "down": "5", "left": "6", "right": "7"}.get(direction, "5")
        for _ in range(max(1, min(amount, 20))):
            _run(["kdotool", "click", code])
        return ActionResult(ok=True, action="scroll", message=f"scrolled {direction} x{amount}")

    def drag(self, **kwargs) -> ActionResult:
        return ActionResult(ok=False, action="drag", message="drag is not implemented on KWin yet")

    def list_apps(self) -> List[Dict[str, Any]]:
        apps = []
        for wid in self._window_ids():
            info = self._info(wid)
            apps.append({
                "name": info["class"],
                "bundle_id": info["class"],
                "pid": 0,
                "window_count": 1,
                "windows": [info["title"]],
            })
        return apps

    def focus_app(self, app: str, raise_window: bool = False) -> ActionResult:
        target = self._target(app)
        if not target:
            return ActionResult(ok=False, action="focus", message=f"no window matches {app!r}")
        proc = _run(["kdotool", "windowactivate", str(target["id"])])
        if raise_window:
            _run(["kdotool", "windowraise", str(target["id"])])
        return ActionResult(ok=proc.returncode == 0, action="focus",
                            message=f"focused {app!r}" if proc.returncode == 0 else proc.stderr[:200])


__all__ = ["KWinBackend", "kwin_available"]
