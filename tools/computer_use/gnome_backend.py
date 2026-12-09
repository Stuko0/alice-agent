"""GNOME Shell computer-use backend (Wayland).

GNOME exposes its window list through the `org.gnome.Shell.Introspect`
D-Bus interface (GetWindows) and screenshots through
`org.gnome.Shell.Screenshot`. Input uses ydotool. There is no standard
per-window event injection on GNOME Wayland, so clicks are global; AT-SPI
widget actions (the ATSPIBackend wrapper) are preferred when available.
"""

from __future__ import annotations

import base64
import io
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

_TIMEOUT = 20
_INTROSPECT_SERVICE = "org.gnome.Shell.Introspect"
_INTROSPECT_PATH = "/org/gnome/Shell/Introspect"
_INTROSPECT_IFACE = "org.gnome.Shell.Introspect"
_SCREENSHOT_SERVICE = "org.gnome.Shell.Screenshot"
_SCREENSHOT_PATH = "/org/gnome/Shell/Screenshot"
_SCREENSHOT_IFACE = "org.gnome.Shell.Screenshot"


def gnome_available() -> bool:
    if sys.platform != "linux":
        return False
    desktop = (
        os.environ.get("XDG_CURRENT_DESKTOP", "")
        + " "
        + os.environ.get("XDG_SESSION_DESKTOP", "")
    ).lower()
    if "gnome" not in desktop and "ubuntu" not in desktop:
        return False
    return bool(shutil.which("gdbus")) and bool(shutil.which("ydotool"))


def parse_introspect_windows(payload: Any) -> List[Dict[str, Any]]:
    """Flatten `GetWindows` (a{ua{sv}}) into window dictionaries."""
    windows: List[Dict[str, Any]] = []
    if not isinstance(payload, dict):
        return windows
    for wid, props in payload.items():
        if not isinstance(props, dict):
            continue
        flat: Dict[str, Any] = {}
        for key, value in props.items():
            if hasattr(value, "value"):
                value = value.value
            flat[str(key)] = value
        try:
            x = int(flat.get("x") or 0)
            y = int(flat.get("y") or 0)
            w = int(flat.get("width") or 0)
            h = int(flat.get("height") or 0)
        except (TypeError, ValueError):
            x = y = w = h = 0
        windows.append(
            {
                "id": int(wid) if str(wid).isdigit() else wid,
                "class": str(flat.get("app-id") or flat.get("gtk-application-id") or ""),
                "title": str(flat.get("title") or ""),
                "pid": int(flat.get("pid") or 0) if str(flat.get("pid", "")).isdigit() else 0,
                "bounds": (x, y, w, h),
                "hidden": bool(flat.get("is-hidden", False)),
                "focused": bool(flat.get("has-focus", False)),
                "user_time": int(flat.get("user-time") or 0),
            }
        )
    return windows


class GNOMBackend(ComputerUseBackend):
    captures_fullscreen = True

    def __init__(self) -> None:
        self._bridge = None
        self._bus = None
        self._started = False
        self._last_elements: List[UIElement] = []
        self._last_windows: List[Dict[str, Any]] = []
        self._snapshot_id = 0

    def start(self) -> None:
        if self._started:
            return
        from tools.computer_use.atspi_backend import _AsyncBridge

        self._bridge = _AsyncBridge()
        self._bus = self._bridge.call(self._connect(), 15)
        self._started = True

    async def _connect(self):
        from dbus_next.aio import MessageBus

        return await MessageBus().connect()

    def stop(self) -> None:
        if self._bridge:
            self._bridge.stop()
            self._bridge = None
        self._started = False

    def is_available(self) -> bool:
        return gnome_available()

    def capabilities(self) -> Dict[str, Any]:
        return {
            "backend": "gnome",
            "platform": "linux",
            "compositor": "gnome",
            "element_source": "windows",
            "input": "ydotool" if shutil.which("ydotool") else "none",
            "background_input": False,
            "fullscreen": True,
            "multi_monitor": True,
            "native_value": False,
        }

    # ── D-Bus ───────────────────────────────────────────────────────
    async def _call(self, service: str, path: str, iface: str, member: str, signature="", body=None):
        from dbus_next import Message, MessageType

        reply = await self._bus.call(
            Message(
                destination=service,
                path=path,
                interface=iface,
                member=member,
                signature=signature,
                body=body or [],
            )
        )
        if reply.message_type == MessageType.ERROR:
            raise RuntimeError(f"{reply.error_name}: {reply.body}")
        return reply

    def _windows(self) -> List[Dict[str, Any]]:
        if not self._started:
            self.start()
        reply = self._bridge.call(
            self._call(
                _INTROSPECT_SERVICE,
                _INTROSPECT_PATH,
                _INTROSPECT_IFACE,
                "GetWindows",
            ),
            20,
        )
        payload = reply.body[0] if reply.body else {}
        self._last_windows = parse_introspect_windows(payload)
        return self._last_windows

    def _target_window(self, app: Optional[str]) -> Dict[str, Any]:
        return self._target(app) or {}

    def _active_window(self) -> Dict[str, Any]:
        w = self._target(None)
        if not w:
            return {}
        x, y, width, height = w["bounds"]
        return {
            "class": w["class"],
            "title": w["title"],
            "at": [x, y],
            "size": [width, height],
        }

    def _target(self, app: Optional[str]) -> Optional[Dict[str, Any]]:
        windows = [w for w in self._windows() if not w.get("hidden")]
        if app:
            needle = app.lower()
            for w in windows:
                if needle in w["class"].lower() or needle in w["title"].lower():
                    return w
        for w in windows:
            if w.get("focused"):
                return w
        return max(windows, key=lambda w: w.get("user_time", 0), default=None)

    # ── Capture ─────────────────────────────────────────────────────
    def _screenshot(self) -> Optional[bytes]:
        if not shutil.which("gdbus"):
            return None
        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as fh:
            out = fh.name
        try:
            proc = subprocess.run(
                [
                    "gdbus", "call", "--session",
                    "--dest", _SCREENSHOT_SERVICE,
                    "--object-path", _SCREENSHOT_PATH,
                    "--method", f"{_SCREENSHOT_IFACE}.Screenshot",
                    "true", "false", out,
                ],
                capture_output=True, text=True, timeout=_TIMEOUT, check=False,
            )
            path = Path(out)
            if proc.returncode != 0 or not path.exists() or path.stat().st_size == 0:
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
        windows = self._windows()
        if target:
            windows = [w for w in windows if w["id"] == target["id"]]
        origin = target["bounds"][:2] if target else (0, 0)
        self._snapshot_id += 1
        elements: List[UIElement] = []
        if mode in ("ax", "som"):
            for i, w in enumerate(windows, start=1):
                x, y, width, height = w["bounds"]
                elements.append(
                    UIElement(
                        index=i,
                        role="window",
                        label=f"{w['class']}: {w['title']}".strip(": "),
                        bounds=(x - origin[0], y - origin[1], width, height),
                        app=w["class"],
                        pid=w["pid"],
                        window_id=int(w["id"]) if str(w["id"]).isdigit() else 0,
                        attributes={"gnome_id": w["id"]},
                        element_token=f"gnome|{w['id']}|{self._snapshot_id}",
                    )
                )
        self._last_elements = elements
        png = self._screenshot() if mode != "ax" else None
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
            app=target["class"] if target else "screen",
            window_title=target["title"] if target else "GNOME desktop",
            png_bytes_len=len(png or b""),
            image_mime_type="image/png" if png else None,
            capabilities=self.capabilities(),
        )

    # ── Input ───────────────────────────────────────────────────────
    def _element(self, index: Optional[int]) -> Optional[UIElement]:
        if index is None:
            return None
        return next((e for e in self._last_elements if e.index == index), None)

    def _move(self, x: int, y: int) -> None:
        subprocess.run(["ydotool", "mousemove", str(x), str(y)], timeout=_TIMEOUT, check=False)

    def click(self, *, element=None, x=None, y=None, button="left", click_count=1, modifiers=None):
        el = self._element(element)
        if el is not None:
            x, y = el.center()
        if x is None or y is None:
            return ActionResult(ok=False, action="click", message="click needs element or x/y")
        self._move(int(x), int(y))
        code = {"left": "0xC0", "right": "0xC1", "middle": "0xC2"}.get(button, "0xC0")
        for _ in range(max(1, min(click_count, 2))):
            subprocess.run(["ydotool", "click", code], timeout=_TIMEOUT, check=False)
        return ActionResult(ok=True, action="click", message=f"clicked {button} at ({x},{y})")

    def type_text(self, text: str, element: Optional[int] = None) -> ActionResult:
        if not text:
            return ActionResult(ok=True, action="type", message="nothing to type")
        proc = subprocess.run(
            ["wtype", "--", text] if shutil.which("wtype") else ["ydotool", "type", "--", text],
            capture_output=True, text=True, timeout=_TIMEOUT, check=False,
        )
        return ActionResult(ok=proc.returncode == 0, action="type",
                            message=f"typed {len(text)} chars" if proc.returncode == 0 else proc.stderr[:200])

    def set_value(self, value: str, element: Optional[int] = None) -> ActionResult:
        return self.type_text(value, element=element)

    def key(self, keys: str) -> ActionResult:
        # Reuse the Wayland key mapping.
        from tools.computer_use.wayland_backend import WaylandBackend

        return WaylandBackend().key(keys)

    def scroll(self, *, direction: str, amount: int = 3, element=None, x=None, y=None, modifiers=None):
        el = self._element(element)
        if el is not None:
            x, y = el.center()
        if x is not None and y is not None:
            self._move(int(x), int(y))
        sign = -1 if direction in ("up", "left") else 1
        distance = sign * 15 * max(1, min(int(amount), 20))
        proc = subprocess.run(["ydotool", "scroll", str(distance)], timeout=_TIMEOUT, check=False)
        return ActionResult(ok=proc.returncode == 0, action="scroll", message=f"scrolled {direction} x{amount}")

    def drag(self, **kwargs) -> ActionResult:
        return ActionResult(ok=False, action="drag", message="drag is not implemented on GNOME yet")

    def list_apps(self) -> List[Dict[str, Any]]:
        apps = []
        for w in self._windows():
            apps.append({
                "name": w["class"],
                "bundle_id": w["class"],
                "pid": w["pid"],
                "window_count": 1,
                "windows": [w["title"]],
            })
        return apps

    def focus_app(self, app: str, raise_window: bool = False) -> ActionResult:
        target = self._target(app)
        if not target:
            return ActionResult(ok=False, action="focus", message=f"no window matches {app!r}")
        x, y, w, h = target["bounds"]
        self._move(x + w // 2, y + h // 2)
        subprocess.run(["ydotool", "click", "0xC0"], timeout=_TIMEOUT, check=False)
        return ActionResult(ok=True, action="focus", message=f"focused {app!r} by click")


__all__ = ["GNOMBackend", "gnome_available", "parse_introspect_windows"]
