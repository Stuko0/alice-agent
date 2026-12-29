"""XDG Desktop Portal backend for Linux computer use.

Standardizes desktop control on ``org.freedesktop.portal.RemoteDesktop``
(input injection) and ``org.freedesktop.portal.ScreenCast`` /
``org.freedesktop.portal.Screenshot`` (screen capture), avoiding per-compositor
(KWin / wlroots / GNOME) implementations.

Availability is checked via D-Bus introspection: the portal must actually
expose both RemoteDesktop and ScreenCast. On hosts without them (e.g. minimal
portal installations), :func:`portal_available` returns False and Alice's
existing Linux backends stay in use.

Connectivity uses ``gdbus`` (ships with GLib on every portal host) and
``dbus-next`` (already an optional Linux dependency), so no new heavy
dependency is introduced.
"""

from __future__ import annotations

import asyncio
import base64
import logging
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from tools.computer_use.backend import (
    ActionResult,
    CaptureResult,
    ComputerUseBackend,
    UIElement,
)

logger = logging.getLogger(__name__)

PORTAL_BUS = "org.freedesktop.portal.Desktop"
PORTAL_PATH = "/org/freedesktop/portal/desktop"
REMOTE_DESKTOP_IFACE = "org.freedesktop.portal.RemoteDesktop"
SCREEN_CAST_IFACE = "org.freedesktop.portal.ScreenCast"
SCREENSHOT_IFACE = "org.freedesktop.portal.Screenshot"

_DEVICE_KEYBOARD = 1
_DEVICE_POINTER = 2
_STATE_RELEASED = 0
_STATE_PRESSED = 1

# X11/evdev key names for common modifiers and keys.
_MODIFIER_KEYS = {
    "ctrl": "Control_L", "control": "Control_L",
    "shift": "Shift_L", "alt": "Alt_L", "meta": "Super_L",
    "cmd": "Super_L", "super": "Super_L",
}


def portal_interfaces() -> set[str]:
    """Return interfaces advertised by the session portal, or empty set."""
    gdbus = shutil.which("gdbus")
    if not gdbus:
        return set()
    try:
        out = subprocess.run(
            [gdbus, "introspect", "--session", "--dest", PORTAL_BUS,
             "--object-path", PORTAL_PATH],
            capture_output=True, text=True, timeout=3, check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        logger.debug("portal introspection failed: %s", exc)
        return set()
    if out.returncode != 0:
        return set()
    return {
        line.strip().split()[-1]
        for line in out.stdout.splitlines()
        if line.strip().startswith("interface ")
    }


def portal_available() -> bool:
    """True when both RemoteDesktop and ScreenCast portal interfaces exist."""
    ifaces = portal_interfaces()
    return REMOTE_DESKTOP_IFACE in ifaces and SCREEN_CAST_IFACE in ifaces


def _gdbus_call(interface: str, method: str, *args: str, timeout: int = 15) -> str:
    gdbus = shutil.which("gdbus")
    if not gdbus:
        raise RuntimeError("gdbus is required for XDG Desktop Portal computer use")
    cmd = [
        gdbus, "call", "--session", "--dest", PORTAL_BUS,
        "--object-path", PORTAL_PATH, "--method", f"{interface}.{method}",
        *[str(a) for a in args],
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    if res.returncode != 0:
        raise RuntimeError(res.stderr.strip() or f"portal {method} failed")
    return res.stdout.strip()


class XDGPortalBackend(ComputerUseBackend):
    """Linux desktop control via XDG Desktop Portal (RemoteDesktop + ScreenCast)."""

    def __init__(self) -> None:
        self._started = False
        self._rd_handle: Optional[str] = None
        self._sc_handle: Optional[str] = None
        self._last_elements: List[UIElement] = []

    def is_available(self) -> bool:
        return portal_available()

    def capabilities(self) -> Dict[str, Any]:
        return {
            "backend": "XDGPortalBackend",
            "platform": "linux",
            "element_source": "portal-screenshot+atspi",
            "input": "portal-remotedesktop",
            "background_input": False,
            "fullscreen": True,
            "multi_monitor": True,
            "native_value": False,
        }

    def start(self) -> None:
        if self._started:
            return
        if not portal_available():
            raise RuntimeError(
                "XDG Desktop Portal does not expose RemoteDesktop + ScreenCast. "
                "Install/configure xdg-desktop-portal with a portal backend "
                "(GNOME, KDE Plasma or xdg-desktop-portal-wlr)."
            )
        self._rd_handle = self._create_session(REMOTE_DESKTOP_IFACE)
        _gdbus_call(REMOTE_DESKTOP_IFACE, "SelectDevices", self._rd_handle,
                    str(_DEVICE_KEYBOARD | _DEVICE_POINTER))
        self._sc_handle = self._create_session(SCREEN_CAST_IFACE)
        self._started = True

    def stop(self) -> None:
        self._started = False
        self._rd_handle = None
        self._sc_handle = None

    @staticmethod
    def _create_session(interface: str) -> str:
        # gdbus prints tuple results like "('/org/freedesktop/portal/desktop/session/x',)".
        import re

        raw = _gdbus_call(interface, "CreateSession", "{'session_handle_token': <'alice'>}")
        match = re.search(r"'([^']+)'", raw)
        if not match:
            raise RuntimeError(f"Portal {interface}.CreateSession returned no handle: {raw[:160]}")
        return match.group(1)

    def _require_started(self) -> str:
        if not self._started or not self._rd_handle:
            raise RuntimeError("XDGPortalBackend.start() must be called before input")
        return self._rd_handle

    def _notify_button(self, button: int, state: int) -> ActionResult:
        handle = self._require_started()
        _gdbus_call(REMOTE_DESKTOP_IFACE, "NotifyButton", handle, str(button), str(state))
        return ActionResult(ok=True, action="button")

    def capture(
        self,
        mode: str = "som",
        app: Optional[str] = None,
        monitor: Optional[str] = None,
    ) -> CaptureResult:
        if mode == "ax":
            from tools.computer_use.atspi_backend import ATSPIBackend
            cap = ATSPIBackend().capture(mode="ax", app=app)
            cap.capabilities = self.capabilities()
            self._last_elements = cap.elements
            return cap
        # Portal Screenshot returns a file URI in its Response signal; use the
        # simpler synchronous portal Screenshot call when the host supports it.
        import re

        raw = _gdbus_call(SCREENSHOT_IFACE, "Screenshot", "{'interactive': <false>}")
        match = re.search(r"'([^']+)'", raw)
        uri = match.group(1) if match else ""
        if not uri.startswith("file://"):
            raise RuntimeError(f"Unexpected portal Screenshot response: {raw[:160]}")
        path = Path(uri[len("file://"):])
        data = path.read_bytes()
        path.unlink(missing_ok=True)
        elements = self._last_elements
        if mode in {"som", "ax"} and not elements:
            try:
                from tools.computer_use.atspi_backend import ATSPIBackend
                elements = ATSPIBackend().capture(mode="ax", app=app).elements
                self._last_elements = elements
            except Exception as exc:
                logger.debug("AT-SPI element tree unavailable: %s", exc)
        return CaptureResult(
            mode=mode,
            width=0,
            height=0,
            png_b64=base64.b64encode(data).decode("ascii"),
            elements=elements if mode != "vision" else [],
            app=app or "",
            png_bytes_len=len(data),
            capabilities=self.capabilities(),
        )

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
        if x is None or y is None:
            for el in self._last_elements:
                if el.index == element:
                    x, y = el.center()
                    break
        if x is None or y is None:
            return ActionResult(ok=False, action="click", message="no coordinates or element")
        handle = self._require_started()
        _gdbus_call(REMOTE_DESKTOP_IFACE, "NotifyMotion", handle, str(x), str(y))
        btn = {"left": 1, "middle": 2, "right": 3}.get(button, 1)
        res = self._notify_button(btn, _STATE_PRESSED)
        if res.ok:
            self._notify_button(btn, _STATE_RELEASED)
        return ActionResult(ok=res.ok, action="click", message=f"portal click {button}@{x},{y}")

    def drag(
        self,
        *,
        from_element: Optional[int] = None,
        to_element: Optional[int] = None,
        from_xy: Optional[Tuple[int, int]] = None,
        to_xy: Optional[Tuple[int, int]] = None,
        button: str = "left",
        modifiers: Optional[List[str]] = None,
    ) -> ActionResult:
        return ActionResult(
            ok=False, action="drag",
            message="Portal RemoteDesktop drag is not implemented; use click/key actions",
        )

    def scroll(
        self,
        *,
        direction: str,
        amount: int = 3,
        element: Optional[int] = None,
        x: Optional[int] = None,
        y: Optional[int] = None,
        modifiers: Optional[List[str]] = None,
    ) -> ActionResult:
        handle = self._require_started()
        step = 120 * max(1, int(amount))
        dx = step if direction == "right" else -step if direction == "left" else 0
        dy = step if direction == "down" else -step if direction == "up" else 0
        _gdbus_call(REMOTE_DESKTOP_IFACE, "NotifyAxis", handle, str(dx), str(dy), "0")
        return ActionResult(ok=True, action="scroll", message=f"portal scroll {direction}")

    def type_text(self, text: str, element: Optional[int] = None) -> ActionResult:
        if not text:
            return ActionResult(ok=True, action="type", message="empty text")
        return ActionResult(
            ok=False, action="type",
            message="Use key() with portal keysyms or the terminal tool for text entry",
        )

    def key(self, keys: str) -> ActionResult:
        handle = self._require_started()
        parts = [p.strip().lower() for p in str(keys or "").split("+") if p.strip()]
        for mod in parts[:-1]:
            sym = _MODIFIER_KEYS.get(mod, mod.title())
            _gdbus_call(REMOTE_DESKTOP_IFACE, "NotifyKey", handle, sym, str(_STATE_PRESSED))
        sym = _MODIFIER_KEYS.get(parts[-1], parts[-1]) if parts else ""
        _gdbus_call(REMOTE_DESKTOP_IFACE, "NotifyKey", handle, sym, str(_STATE_PRESSED))
        _gdbus_call(REMOTE_DESKTOP_IFACE, "NotifyKey", handle, sym, str(_STATE_RELEASED))
        for mod in reversed(parts[:-1]):
            msym = _MODIFIER_KEYS.get(mod, mod.title())
            _gdbus_call(REMOTE_DESKTOP_IFACE, "NotifyKey", handle, msym, str(_STATE_RELEASED))
        return ActionResult(ok=True, action="key", message=f"portal key {keys}")

    def list_apps(self) -> List[Dict[str, Any]]:
        from tools.computer_use.atspi_backend import ATSPIBackend
        return ATSPIBackend().list_apps()

    def focus_app(self, app: str, raise_window: bool = False) -> ActionResult:
        from tools.computer_use.atspi_backend import ATSPIBackend
        return ATSPIBackend().focus_app(app, raise_window=raise_window)

    def set_value(self, value: str, element: Optional[int] = None) -> ActionResult:
        return ActionResult(
            ok=False, action="set_value",
            message="Native value setting is not available through XDG Portal",
        )
