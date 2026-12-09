"""Native Windows computer-use backend (UIA + screenshots + SendInput).

Fallback for hosts where cua-driver is not installed. It uses:
  * ``uiautomation`` for the accessibility tree and control patterns
    (Invoke, Value, SelectionItem, ScrollItem, SetFocus).
  * ``mss`` (preferred) or Pillow's ImageGrab for capture.
  * ``ctypes`` SendInput for coordinate clicks, typing and key combos.

The module is import-safe on non-Windows hosts: Windows-only imports happen
inside methods, and ``windows_backend_available()`` is False elsewhere.
"""

from __future__ import annotations

import base64
import io
import logging
import sys
import time
from typing import Any, Dict, List, Optional, Tuple

from tools.computer_use.backend import (
    ActionResult,
    CaptureResult,
    ComputerUseBackend,
    UIElement,
)

logger = logging.getLogger(__name__)

_MAX_ELEMENTS = 400


def _import_uia():
    import uiautomation as auto  # type: ignore

    return auto


def windows_backend_available() -> bool:
    if sys.platform != "win32":
        return False
    try:
        _import_uia()
    except Exception:
        return False
    try:
        import mss  # noqa: F401
        return True
    except Exception:
        pass
    try:
        from PIL import ImageGrab  # noqa: F401
        return True
    except Exception:
        return False


_SENDKEYS_NAMES = {
    "return": "{Enter}", "enter": "{Enter}", "escape": "{Esc}", "esc": "{Esc}",
    "tab": "{Tab}", "backspace": "{Backspace}", "delete": "{Delete}",
    "home": "{Home}", "end": "{End}", "pageup": "{PageUp}", "pagedown": "{PageDown}",
    "up": "{Up}", "down": "{Down}", "left": "{Left}", "right": "{Right}",
    "space": " ",
}
for _i in range(1, 13):
    _SENDKEYS_NAMES[f"f{_i}"] = f"{{F{_i}}}"
_SENDKEYS_MODS = {"ctrl": "{Ctrl}", "control": "{Ctrl}", "shift": "{Shift}",
                  "alt": "{Alt}", "win": "{Win}", "super": "{Win}"}


def _sendkeys_combo(keys: str) -> str:
    """Translate ``ctrl+shift+t`` / ``return`` to uiautomation SendKeys syntax."""
    parts = [p.strip().lower() for p in keys.replace("+", " ").split() if p.strip()]
    prefix = "".join(_SENDKEYS_MODS[p] for p in parts if p in _SENDKEYS_MODS)
    rest = [p for p in parts if p not in _SENDKEYS_MODS]
    if not rest:
        return prefix
    key = rest[-1]
    return prefix + _SENDKEYS_NAMES.get(key, key)


def _set_dpi_awareness() -> None:
    if sys.platform != "win32":
        return
    try:
        import ctypes

        ctypes.windll.shcore.SetProcessDpiAwarenessContext(-4)  # PER_MONITOR_AWARE_V2
    except Exception:
        try:
            import ctypes

            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception:
            pass


class WindowsBackend(ComputerUseBackend):
    def __init__(self) -> None:
        self._auto = None
        self._started = False
        self._last_elements: List[UIElement] = []
        self._snapshot_id = 0
        self._origin = (0, 0)

    # ── Lifecycle ───────────────────────────────────────────────────
    def start(self) -> None:
        if self._started:
            return
        _set_dpi_awareness()
        self._auto = _import_uia()
        self._started = True

    def stop(self) -> None:
        self._started = False
        self._last_elements = []

    def is_available(self) -> bool:
        return windows_backend_available()

    def capabilities(self) -> Dict[str, Any]:
        return {
            "backend": "windows-native",
            "platform": "win32",
            "element_source": "uia",
            "input": "sendinput",
            "background_input": "partial",
            "fullscreen": True,
            "multi_monitor": True,
            "native_value": True,
        }

    # ── Window/control helpers ──────────────────────────────────────
    def _desktop(self):
        return self._auto.GetRootControl()

    def _window_for(self, app: Optional[str]):
        if not app:
            return None
        needle = app.strip().lower()
        for win in self._desktop().GetChildren():
            try:
                name = str(win.Name or "")
                cls = str(win.ClassName or "")
                if needle in name.lower() or needle in cls.lower():
                    return win
            except Exception:
                continue
        return None

    def _bounds(self, ctrl) -> Tuple[int, int, int, int]:
        try:
            r = ctrl.BoundingRectangle
            return (int(r.left), int(r.top), int(r.right - r.left), int(r.bottom - r.top))
        except Exception:
            return (0, 0, 0, 0)

    def _control_actions(self, ctrl) -> List[str]:
        names: List[str] = []
        for pattern, label in (
            ("GetInvokePattern", "invoke"),
            ("GetSelectionItemPattern", "select"),
            ("GetTogglePattern", "toggle"),
            ("GetExpandCollapsePattern", "expand"),
        ):
            try:
                if getattr(ctrl, pattern)():
                    names.append(label)
            except Exception:
                pass
        return names

    # ── Capture ─────────────────────────────────────────────────────
    def _grab(self, rect: Optional[Tuple[int, int, int, int]] = None) -> Optional[bytes]:
        try:
            import mss

            with mss.mss() as sct:
                if rect:
                    x, y, w, h = rect
                    monitor = {"left": x, "top": y, "width": w, "height": h}
                else:
                    monitor = sct.monitors[1]
                raw = sct.grab(monitor)
                from PIL import Image

                img = Image.frombytes("RGB", raw.size, raw.rgb)
        except Exception:
            try:
                from PIL import ImageGrab

                img = ImageGrab.grab(bbox=rect)
            except Exception as exc:
                logger.debug("Windows capture failed: %s", exc)
                return None
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        return buf.getvalue()

    def _walk(self, ctrl, origin: Tuple[int, int], elements: List[UIElement], depth=0):
        if len(elements) >= _MAX_ELEMENTS or depth > 12:
            return
        try:
            x, y, w, h = self._bounds(ctrl)
            if x == 0 and y == 0 and w == 0 and h == 0:
                for child in ctrl.GetChildren():
                    self._walk(child, origin, elements, depth + 1)
                return
            role = str(getattr(ctrl, "ControlTypeName", "") or "control")
            label = str(getattr(ctrl, "Name", "") or "")
            actions = self._control_actions(ctrl)
            elements.append(
                UIElement(
                    index=len(elements) + 1,
                    role=role,
                    label=label,
                    bounds=(x - origin[0], y - origin[1], w, h),
                    app="",
                    pid=int(getattr(ctrl, "ProcessId", 0) or 0),
                    window_id=0,
                    attributes={"actions": actions, "control": ctrl},
                    element_token=f"{getattr(ctrl, 'RuntimeId', '')}|{self._snapshot_id}",
                )
            )
            for child in ctrl.GetChildren():
                self._walk(child, origin, elements, depth + 1)
        except Exception:
            return

    def capture(
        self,
        mode: str = "som",
        app: Optional[str] = None,
        monitor: Optional[str] = None,
    ) -> CaptureResult:
        if not self._started:
            self.start()
        self._snapshot_id += 1
        win = self._window_for(app)
        if win is not None:
            origin = self._bounds(win)[:2]
            root = win
        else:
            origin = (0, 0)
            root = self._desktop()
        elements: List[UIElement] = []
        if mode in ("ax", "som"):
            self._walk(root, origin, elements)
        self._last_elements = elements
        self._origin = origin
        png = self._grab(self._bounds(win) if win is not None else None) if mode != "ax" else None
        width, height = (0, 0)
        if png:
            try:
                from PIL import Image

                with Image.open(io.BytesIO(png)) as img:
                    width, height = img.size
            except Exception:
                pass
            if mode == "som" and elements:
                png = self._overlay(png, elements)
        return CaptureResult(
            mode=mode,
            width=width,
            height=height,
            png_b64=base64.b64encode(png).decode("ascii") if png else None,
            elements=elements if mode in ("ax", "som") else [],
            app=str(getattr(win, "Name", "") if win is not None else ""),
            window_title=str(getattr(win, "Name", "") if win is not None else ""),
            png_bytes_len=len(png or b""),
            image_mime_type="image/png" if png else None,
            capabilities=self.capabilities(),
        )

    @staticmethod
    def _overlay(png: bytes, elements: List[UIElement]) -> bytes:
        try:
            from PIL import Image, ImageDraw

            img = Image.open(io.BytesIO(png)).convert("RGB")
            draw = ImageDraw.Draw(img, "RGBA")
            for el in elements:
                x, y, w, h = el.bounds
                draw.rectangle([x, y, x + w - 1, y + h - 1], outline=(240, 90, 90, 220), width=2)
                draw.rectangle([x + 4, y + 4, x + 26, y + 24], fill=(20, 20, 20, 230))
                draw.text((x + 8, y + 6), str(el.index), fill=(255, 230, 90))
            buf = io.BytesIO()
            img.save(buf, format="PNG")
            return buf.getvalue()
        except Exception:
            return png

    # ── Input ───────────────────────────────────────────────────────
    def _element(self, index: Optional[int]) -> Optional[UIElement]:
        if index is None:
            return None
        for el in self._last_elements:
            if el.index == index:
                return el
        return None

    def _invoke(self, el: UIElement) -> bool:
        ctrl = (el.attributes or {}).get("control")
        if ctrl is None:
            return False
        for getter in ("GetInvokePattern", "GetSelectionItemPattern", "GetTogglePattern"):
            try:
                pattern = getattr(ctrl, getter)()
                if pattern:
                    pattern.Invoke() if getter == "GetInvokePattern" else pattern.Select()
                    return True
            except Exception:
                continue
        return False

    def _send_mouse(self, x: int, y: int, button: str = "left", down: bool = True) -> None:
        import ctypes

        user32 = ctypes.windll.user32
        user32.SetCursorPos(int(x), int(y))
        flag_down = {"left": 0x0002, "right": 0x0008, "middle": 0x0020}
        flag_up = {"left": 0x0004, "right": 0x0010, "middle": 0x0040}
        user32.mouse_event(flag_down.get(button, 0x0002) if down else flag_up.get(button, 0x0004), 0, 0, 0, 0)

    def click(
        self,
        *,
        element: Optional[int] = None,
        x: Optional[int] = None,
        y: Optional[int] = None,
        button: str = "left",
        click_count: int = 1,
        modifiers: Optional[List[str]] = None,
    ) -> ActionResult:
        el = self._element(element)
        if el is not None and button == "left" and click_count == 1 and self._invoke(el):
            return ActionResult(ok=True, action="click", message=f"UIA invoke element #{element}")
        if el is not None:
            cx, cy = el.center()
            x = self._origin[0] + cx
            y = self._origin[1] + cy
        if x is None or y is None:
            return ActionResult(ok=False, action="click", message="click needs element or x/y")
        for _ in range(max(1, min(click_count, 2))):
            self._send_mouse(x, y, button, True)
            self._send_mouse(x, y, button, False)
        return ActionResult(ok=True, action="click", message=f"clicked {button} at ({x},{y})")

    def type_text(self, text: str, element: Optional[int] = None) -> ActionResult:
        el = self._element(element)
        ctrl = (el.attributes or {}).get("control") if el else None
        if ctrl is not None:
            try:
                vp = ctrl.GetValuePattern()
                vp.SetValue(text)
                return ActionResult(ok=True, action="type", message=f"UIA SetValue on #{element}")
            except Exception:
                try:
                    ctrl.SetFocus()
                except Exception:
                    pass
        if not text:
            return ActionResult(ok=True, action="type", message="nothing to type")
        try:
            import uiautomation as auto

            auto.SendKeys(text, waitTime=0.01)
            return ActionResult(ok=True, action="type", message=f"typed {len(text)} chars")
        except Exception as exc:
            return ActionResult(ok=False, action="type", message=f"typing failed: {exc}")

    def set_value(self, value: str, element: Optional[int] = None) -> ActionResult:
        el = self._element(element)
        ctrl = (el.attributes or {}).get("control") if el else None
        if ctrl is None:
            return ActionResult(ok=False, action="set_value", message="set_value needs an element index")
        try:
            ctrl.GetValuePattern().SetValue(value)
            return ActionResult(ok=True, action="set_value", message=f"set value on #{element}")
        except Exception as exc:
            return ActionResult(ok=False, action="set_value", message=f"set_value failed: {exc}")

    def key(self, keys: str) -> ActionResult:
        try:
            import uiautomation as auto

            auto.SendKeys(_sendkeys_combo(keys), waitTime=0.01)
            return ActionResult(ok=True, action="key", message=f"sent {keys}")
        except Exception as exc:
            return ActionResult(ok=False, action="key", message=f"key failed: {exc}")

    def scroll(self, *, direction: str, amount: int = 3, element: Optional[int] = None,
               x: Optional[int] = None, y: Optional[int] = None,
               modifiers: Optional[List[str]] = None) -> ActionResult:
        el = self._element(element)
        ctrl = (el.attributes or {}).get("control") if el else None
        if ctrl is not None:
            try:
                sp = ctrl.GetScrollPattern()
                horizontal = direction in ("left", "right")
                sp.Scroll(-amount if direction in ("up", "left") else amount, 0)
                return ActionResult(ok=True, action="scroll", message=f"UIA scroll {direction}")
            except Exception:
                pass
        return ActionResult(ok=False, action="scroll", message="scroll target does not support UIA ScrollPattern")

    def drag(self, **kwargs) -> ActionResult:
        return ActionResult(ok=False, action="drag", message="drag is not implemented in the native Windows backend yet")

    def list_apps(self) -> List[Dict[str, Any]]:
        if not self._started:
            self.start()
        apps = []
        for win in self._desktop().GetChildren():
            try:
                apps.append(
                    {
                        "name": str(win.Name or ""),
                        "bundle_id": str(win.ClassName or ""),
                        "pid": int(getattr(win, "ProcessId", 0) or 0),
                        "window_count": 1,
                        "windows": [str(win.Name or "")],
                    }
                )
            except Exception:
                continue
        return apps

    def focus_app(self, app: str, raise_window: bool = False) -> ActionResult:
        win = self._window_for(app)
        if win is None:
            return ActionResult(ok=False, action="focus", message=f"no window matches {app!r}")
        try:
            win.SetActive()
            if raise_window:
                win.SetTopmost(True)
                win.SetTopmost(False)
            return ActionResult(ok=True, action="focus", message=f"focused {app!r}")
        except Exception as exc:
            return ActionResult(ok=False, action="focus", message=f"focus failed: {exc}")


__all__ = ["WindowsBackend", "windows_backend_available"]
