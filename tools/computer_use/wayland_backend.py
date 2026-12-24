"""Native Wayland backend for computer use (Hyprland + grim).

Why this exists
---------------
The bundled `cua-driver` Linux backend enumerates windows and captures the
screen over **X11 only** (`_NET_CLIENT_LIST`, `XSendEvent`, `XGetImage`).
On a pure-Wayland session no native app window is an X11 client, so the
X11 path sees only the compositor's anchor surface and every capture fails
(`X11Error ... request_name: "GetImage"`). Even with
`CUA_DRIVER_RS_ENABLE_WAYLAND=1` the driver advertises the wlroots globals
(`foreign-toplevel`, `screencopy`, `virtual-pointer`) but no tool consumes
them yet (verified on cua-driver 0.7.1, Hyprland 0.56.2).

This backend drives the same job through the compositor's own tooling:

=================  ==========================================
Capability         Mechanism
=================  ==========================================
Enumerate windows  ``hyprctl clients -j`` (address, pid, class,
                   title, geometry)
Capture screen     ``grim`` (wlroots screencopy), optionally
                   window-cropped via ``-g "x,y WxH"``
Move pointer       ``hyprctl dispatch 'hl.dsp.cursor.move(...)'``
Focus window       ``hyprctl dispatch 'hl.dsp.focus({window=...})'``
Click / type /     NOT available from the compositor. Hyprland
scroll             exposes no dispatcher for button or key
                   injection, so these require an external
                   injector (``ydotool`` preferred, ``wtype``
                   for keyboard) and degrade to an explicit
                   "unsupported" result when absent.
=================  ==========================================

Hyprland 0.56 speaks Lua for ``hyprctl dispatch`` (the pre-0.49
``dispatch focuswindow address:0x..`` spelling is rejected), which is why
every dispatcher below is written as ``hl.dsp.*``.

This backend is chosen only on a pure-Wayland session where the X11 path
is provably blind; an XWayland app inside a Wayland session still belongs
to `CuaDriverBackend`, whose X11 enumeration sees it.
"""

from __future__ import annotations

import base64
import json
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from tools.computer_use.backend import (
    ActionResult,
    CaptureResult,
    ComputerUseBackend,
    UIElement,
)

_HYPRCTL_TIMEOUT_S = 10
_GRIM_TIMEOUT_S = 15
_SCREEN_CAPTURE_SENTINELS = {"screen", "desktop", "fullscreen", "full screen", "all"}
# ydotool button codes (Linux input-event codes | 0xC0): left 0xC0,
# right 0xC1, middle 0xC2. Kept explicit because ydotool rejects positional
# args and its --help is not readable from a subprocess in all versions.
_YDOTOOL_BUTTON = {"left": "0xC0", "right": "0xC1", "middle": "0xC2"}


def _run(argv: List[str], timeout: float) -> subprocess.CompletedProcess:
    return subprocess.run(
        argv,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
        env=_compositor_env(),
    )


def _compositor_env() -> Dict[str, str]:
    """Environment needed to reach a live Hyprland/Wayland session.

    Alice's own process routinely runs WITHOUT the graphical session's
    environment — spawned by the desktop shell, a systemd unit, or the
    gateway — so `hyprctl` answers "HYPRLAND_INSTANCE_SIGNATURE not set!"
    and `grim` fails with `wl_display_roundtrip() failed` even though the
    session is perfectly healthy. Both identities are recoverable from the
    runtime dir (verified on Hyprland 0.56.2), so complete the env instead
    of failing on a process that simply never inherited it.
    """
    import os

    env = dict(os.environ)
    uid = os.getuid() if hasattr(os, "getuid") else -1
    runtime = env.get("XDG_RUNTIME_DIR") or f"/run/user/{uid}"
    env.setdefault("XDG_RUNTIME_DIR", runtime)

    if not env.get("HYPRLAND_INSTANCE_SIGNATURE"):
        try:
            sockets = sorted(
                Path(runtime).glob("hypr/*/.socket.sock"),
                key=lambda p: p.stat().st_mtime,
                reverse=True,
            )
            if sockets:
                env["HYPRLAND_INSTANCE_SIGNATURE"] = sockets[0].parent.name
        except OSError:
            pass

    if not env.get("WAYLAND_DISPLAY"):
        # Only bare `wayland-N` names are the compositor's display socket;
        # neighbours such as `wayland-1-awww-daemon.sock` belong to other
        # daemons and make grim fail with a roundtrip error.
        try:
            displays = [
                p.name
                for p in Path(runtime).glob("wayland-*")
                if p.name.removeprefix("wayland-").isdigit()
            ]
            if displays:
                env["WAYLAND_DISPLAY"] = sorted(displays)[-1]
        except OSError:
            pass

    # ydotool's client defaults its socket to $XDG_RUNTIME_DIR/.ydotool_socket,
    # but ydotoold runs as a ROOT system service and creates the socket at its
    # own default, /tmp/.ydotool_socket (started with --socket-perm=0666 so the
    # unprivileged client can reach it). Point the client at the daemon's actual
    # socket instead of a path that never exists.
    if not env.get("YDOTOOL_SOCKET"):
        for candidate in ("/tmp/.ydotool_socket", f"{runtime}/.ydotool_socket"):
            if Path(candidate).exists():
                env["YDOTOOL_SOCKET"] = candidate
                break

    return env


def _is_wayland_session() -> bool:
    """True on a Wayland session — env-derived, with a filesystem fallback.

    The env alone is unreliable here: a backend spawned by the desktop
    shell or a systemd unit has neither `WAYLAND_DISPLAY` nor
    `XDG_SESSION_TYPE` even though the user is sitting on Wayland. The
    runtime-dir sockets are the ground truth.
    """
    import os

    if os.environ.get("WAYLAND_DISPLAY"):
        return True
    if os.environ.get("XDG_SESSION_TYPE", "").strip().lower() == "wayland":
        return True
    runtime = os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid() if hasattr(os, 'getuid') else -1}"
    try:
        return any(
            p.name.removeprefix("wayland-").isdigit()
            for p in Path(runtime).glob("wayland-*")
        )
    except OSError:
        return False


def wayland_backend_available() -> bool:
    """True when this host can drive the compositor natively.

    Hyprland gets full window enumeration. Other wlroots/GNOME sessions fall
    back to full-screen grim capture + ydotool input (no window list), which
    is still enough for vision + coordinate actions.
    """
    return (
        _is_wayland_session()
        and shutil.which("grim") is not None
        and shutil.which("ydotool") is not None
    )


def _input_injector() -> Optional[str]:
    """Best available button injector, or None (capture-only)."""
    if shutil.which("ydotool"):
        return "ydotool"
    if shutil.which("wtype"):
        return "wtype"
    return None


def _keyboard_injector() -> Optional[str]:
    """Best available keyboard injector.

    `wtype` takes keysyms and is the reliable path for named keys. ydotool is
    the fallback because its `key` verb takes raw keycodes, not names.
    """
    if shutil.which("wtype"):
        return "wtype"
    if shutil.which("ydotool"):
        return "ydotool"
    return None


# XKB keysym names for wtype -k. Keysym names are case-sensitive.
_KEYSYM_NAMES = {
    "return": "Return", "enter": "Return", "escape": "Escape", "esc": "Escape",
    "tab": "Tab", "space": "space", "backspace": "BackSpace",
    "delete": "Delete", "del": "Delete", "insert": "Insert",
    "home": "Home", "end": "End", "pageup": "Prior", "page_up": "Prior",
    "pagedown": "Next", "page_down": "Next",
    "up": "Up", "down": "Down", "left": "Left", "right": "Right",
    "menu": "Menu", "print": "Print", "pause": "Pause",
    "capslock": "Caps_Lock", "numlock": "Num_Lock",
}
for _i in range(1, 13):
    _KEYSYM_NAMES[f"f{_i}"] = f"F{_i}"

# Linux input-event keycodes for ydotool key (press=1, release=0).
_YDOTOOL_KEYCODES = {
    "escape": 1, "esc": 1, "tab": 15, "backspace": 14, "enter": 28,
    "return": 28, "ctrl": 29, "control": 29, "shift": 42, "alt": 56,
    "option": 56, "super": 125, "win": 125, "space": 57,
    "capslock": 58, "up": 103, "down": 108, "left": 105, "right": 106,
    "home": 102, "end": 107, "pageup": 104, "pagedown": 109,
    "insert": 110, "delete": 111, "menu": 139,
}
for _ch in "abcdefghijklmnopqrstuvwxyz":
    _YDOTOOL_KEYCODES[_ch] = {
        "a": 30, "b": 48, "c": 46, "d": 32, "e": 18, "f": 33, "g": 34,
        "h": 35, "i": 23, "j": 36, "k": 37, "l": 38, "m": 50, "n": 49,
        "o": 24, "p": 25, "q": 16, "r": 19, "s": 31, "t": 20, "u": 22,
        "v": 47, "w": 17, "x": 45, "y": 21, "z": 44,
    }[_ch]
for _ch in "1234567890":
    _YDOTOOL_KEYCODES[_ch] = {
        "1": 2, "2": 3, "3": 4, "4": 5, "5": 6,
        "6": 7, "7": 8, "8": 9, "9": 10, "0": 11,
    }[_ch]


def _normalize_keys(keys: str) -> List[str]:
    aliases = {"command": "ctrl", "control": "ctrl", "meta": "super", "windows": "super"}
    parts = [p.strip().lower() for p in keys.replace("+", " ").split() if p.strip()]
    return [aliases.get(p, p) for p in parts]


class WaylandBackend(ComputerUseBackend):
    """Compositor-native computer use for Hyprland sessions."""

    def __init__(self) -> None:
        self._started = False
        self._last_elements: List[UIElement] = []
        self._snapshot_id = 0
        self._last_capture_error = ""

    # ── Lifecycle ───────────────────────────────────────────────────
    def start(self) -> None:
        self._started = True

    def stop(self) -> None:
        self._started = False
        self._last_elements = []

    def is_available(self) -> bool:
        return wayland_backend_available()

    # ── Compositor helpers ──────────────────────────────────────────
    def _dispatch(self, lua_expr: str) -> Tuple[bool, str]:
        if not shutil.which("hyprctl"):
            return False, "hyprctl not available on this compositor"
        proc = _run(["hyprctl", "dispatch", lua_expr], _HYPRCTL_TIMEOUT_S)
        out = (proc.stdout or "").strip()
        err = (proc.stderr or "").strip()
        text = out or err
        ok = proc.returncode == 0 and not text.lower().startswith(
            ("error", "warning", "not enough")
        )
        return ok, text

    def _clients(self) -> List[Dict[str, Any]]:
        if not shutil.which("hyprctl"):
            return []
        proc = _run(["hyprctl", "clients", "-j"], _HYPRCTL_TIMEOUT_S)
        try:
            data = json.loads(proc.stdout or "[]")
        except json.JSONDecodeError:
            return []
        return [c for c in data if isinstance(c, dict)]

    def _active_window(self) -> Dict[str, Any]:
        if not shutil.which("hyprctl"):
            return {}
        proc = _run(["hyprctl", "activewindow", "-j"], _HYPRCTL_TIMEOUT_S)
        try:
            data = json.loads(proc.stdout or "{}")
        except json.JSONDecodeError:
            return {}
        return data if isinstance(data, dict) else {}

    def _monitors(self) -> List[Dict[str, Any]]:
        if not shutil.which("hyprctl"):
            return []
        proc = _run(["hyprctl", "monitors", "-j"], _HYPRCTL_TIMEOUT_S)
        try:
            data = json.loads(proc.stdout or "[]")
        except json.JSONDecodeError:
            return []
        return [m for m in data if isinstance(m, dict)] if isinstance(data, list) else []

    def _monitor_for(self, name: Optional[str] = None) -> Dict[str, Any]:
        monitors = self._monitors()
        if not monitors:
            return {}
        if name and name.lower() not in {"all", "screen", "desktop"}:
            needle = name.lower()
            for m in monitors:
                if str(m.get("name", "")).lower() == needle:
                    return m
            for m in monitors:
                if needle in str(m.get("name", "")).lower():
                    return m
        for m in monitors:
            if m.get("focused"):
                return m
        return monitors[0]

    @staticmethod
    def _address_int(address: str) -> int:
        try:
            return int(str(address).replace("0x", ""), 16)
        except (TypeError, ValueError):
            return 0

    @staticmethod
    def _visible(client: Dict[str, Any]) -> bool:
        return bool(client.get("mapped")) and not bool(client.get("hidden"))

    def _target_window(self, app: Optional[str]) -> Dict[str, Any]:
        """Window to capture: matching `app` (class/title substring), else
        the focused window, else the largest visible window."""
        clients = [c for c in self._clients() if self._visible(c)]
        if app:
            needle = app.strip().lower()
            for c in clients:
                if needle in str(c.get("class", "")).lower() or needle in str(
                    c.get("title", "")
                ).lower():
                    return c
        active = self._active_window()
        if active and self._visible(active):
            return active
        if clients:
            return max(
                clients,
                key=lambda c: (c.get("size") or [0, 0])[0]
                * (c.get("size") or [0, 0])[1],
            )
        return {}

    def _capture_png(
        self,
        target: Optional[Dict[str, Any]],
        monitor: Optional[Dict[str, Any]] = None,
        region: Optional[Dict[str, Any]] = None,
    ) -> Tuple[Optional[bytes], Tuple[int, int]]:
        """grim the target window or monitor into PNG bytes.

        The image is resized to logical pixels so SOM indices and coordinate
        clicks share the same space as `hyprctl` bounds on HiDPI displays.
        """
        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as fh:
            out_path = fh.name
        argv = ["grim"]
        logical_size: Optional[Tuple[int, int]] = None
        if region:
            x, y = int(region.get("x") or 0), int(region.get("y") or 0)
            w, h = int(region.get("width") or 0), int(region.get("height") or 0)
            if w > 0 and h > 0:
                argv += ["-g", f"{x},{y} {w}x{h}"]
                logical_size = (w, h)
        elif monitor:
            name = str(monitor.get("name") or "")
            if name:
                argv += ["-o", name]
            width = int(monitor.get("width") or 0)
            height = int(monitor.get("height") or 0)
            scale = float(monitor.get("scale") or 1.0) or 1.0
            if width and height:
                logical_size = (max(1, round(width / scale)), max(1, round(height / scale)))
        elif target and target.get("at") and target.get("size"):
            x, y = target["at"]
            w, h = target["size"]
            # grim's geometry is "x,y WxH" (an 'x' between width and height).
            argv += ["-g", f"{x},{y} {w}x{h}"]
            logical_size = (max(1, int(w)), max(1, int(h)))
        argv.append(out_path)
        proc = _run(argv, _GRIM_TIMEOUT_S)
        path = Path(out_path)
        try:
            if proc.returncode != 0 or not path.exists() or path.stat().st_size == 0:
                detail = (proc.stderr or proc.stdout or "").strip()[:200]
                if not detail and proc.returncode != 0:
                    detail = f"grim exited {proc.returncode}"
                self._last_capture_error = detail or "empty screenshot"
                return None, (0, 0)
            raw = path.read_bytes()
            if logical_size:
                raw = self._resize_png(raw, logical_size)
            size = self._png_size(raw)
            return raw, size
        finally:
            path.unlink(missing_ok=True)

    @staticmethod
    def _resize_png(png: bytes, size: Tuple[int, int]) -> bytes:
        """Resize a capture to logical pixels (no-op when already equal)."""
        try:
            import io

            from PIL import Image
        except ImportError:
            return png
        try:
            img = Image.open(io.BytesIO(png)).convert("RGB")
            if img.size == size:
                return png
            img = img.resize(size, Image.LANCZOS)
            buf = io.BytesIO()
            img.save(buf, format="PNG")
            return buf.getvalue()
        except Exception:
            return png

    @staticmethod
    def _png_size(data: bytes) -> Tuple[int, int]:
        # PNG IHDR: 16..24 hold width/height as big-endian uint32.
        if len(data) >= 24 and data[:8] == b"\x89PNG\r\n\x1a\n":
            width = int.from_bytes(data[16:20], "big")
            height = int.from_bytes(data[20:24], "big")
            return width, height
        return 0, 0

    @staticmethod
    def _draw_som_overlay(png: bytes, elements: List[UIElement]) -> bytes:
        """Number each window on the capture so the model can click by index.

        Falls back to the raw capture when Pillow is unavailable — the
        vision path still works, only the numbered affordance is lost.
        """
        try:
            import io

            from PIL import Image, ImageDraw
        except ImportError:
            return png

        img = Image.open(io.BytesIO(png)).convert("RGB")
        draw = ImageDraw.Draw(img, "RGBA")
        # Windows are often stacked at identical bounds (fullscreen /
        # same-workspace). Numbering them in place would stack the badges
        # too and only the last would be readable, so nudge each badge down
        # by its index when a previous one already occupies the corner.
        placed: List[Tuple[int, int]] = []
        for el in elements:
            x, y, w, h = el.bounds
            draw.rectangle([x, y, x + w - 1, y + h - 1], outline=(240, 90, 90, 220), width=2)
            badge = str(el.index)
            bx, by = x + 6, y + 6
            while (bx, by) in placed:
                by += 26
            placed.append((bx, by))
            draw.rectangle([bx, by, bx + 14 + 8 * len(badge), by + 22], fill=(20, 20, 20, 230))
            draw.text((bx + 6, by + 5), badge, fill=(255, 230, 90))
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        return buf.getvalue()

    # ── Capture ─────────────────────────────────────────────────────
    def capture(
        self,
        mode: str = "som",
        app: Optional[str] = None,
        monitor: Optional[str] = None,
        region: Optional[Dict[str, Any]] = None,
    ) -> CaptureResult:
        screen_target = bool(
            monitor
            or (app and app.strip().lower() in _SCREEN_CAPTURE_SENTINELS)
        )
        monitor_info: Dict[str, Any] = {}
        target: Dict[str, Any] = {}
        if screen_target:
            monitor_info = self._monitor_for(monitor or app)
            png, (width, height) = self._capture_png(
                None, monitor_info or None, region=region
            )
        else:
            target = self._target_window(app)
            png, (width, height) = self._capture_png(
                target if target else None, region=region
            )

        elements: List[UIElement] = []
        self._snapshot_id += 1
        if mode in ("ax", "som"):
            clients = [c for c in self._clients() if self._visible(c)]
            if screen_target and monitor_info:
                mx = int(monitor_info.get("x") or 0)
                my = int(monitor_info.get("y") or 0)
                _scale = float(monitor_info.get("scale") or 1.0) or 1.0
                mw = round(int(monitor_info.get("width") or 0) / _scale)
                mh = round(int(monitor_info.get("height") or 0) / _scale)
                clients = [
                    c for c in clients
                    if self._window_on_monitor(c, mx, my, mw, mh)
                ]
            for i, c in enumerate(clients, start=1):
                at = c.get("at") or [0, 0]
                size = c.get("size") or [0, 0]
                elements.append(
                    UIElement(
                        index=i,
                        role="AXWindow",
                        label=f"{c.get('class', '')}: {c.get('title', '')}".strip(": "),
                        bounds=(at[0], at[1], size[0], size[1]),
                        app=str(c.get("class", "")),
                        pid=int(c.get("pid") or 0),
                        window_id=self._address_int(str(c.get("address", ""))),
                        attributes={"source": "windows", "captured_at": self._snapshot_id},
                        element_token=(
                            f"wayland|{self._address_int(str(c.get('address', '')))}|"
                            f"{self._snapshot_id}"
                        ),
                    )
                )
        if png and mode in ("som", "ax"):
            from tools.computer_use.perception import perceive

            elements = perceive(png, elements)
        self._last_elements = elements

        if png and mode == "som" and elements:
            png = self._draw_som_overlay(png, elements)
            width, height = self._png_size(png) or (width, height)

        caps = self.capabilities()
        if getattr(self, "_last_capture_error", None) and not png:
            caps["capture_error"] = self._last_capture_error
        if monitor_info:
            caps.update(
                {
                    "monitor": monitor_info.get("name"),
                    "monitor_scale": monitor_info.get("scale"),
                    "monitor_size": [width, height],
                }
            )
        return CaptureResult(
            mode=mode,
            width=width,
            height=height,
            png_b64=base64.b64encode(png).decode("ascii") if png else None,
            elements=elements if mode in ("ax", "som") else [],
            app=str(target.get("class", "")) if target else (
                str(monitor_info.get("name", "")) if monitor_info else ""
            ),
            window_title=str(target.get("title", "")) if target else (
                f"monitor {monitor_info.get('name', '')}" if monitor_info else ""
            ),
            png_bytes_len=len(png or b""),
            image_mime_type="image/png" if png else None,
            capabilities=caps,
        )

    @staticmethod
    def _window_on_monitor(
        client: Dict[str, Any], mx: int, my: int, mw: int, mh: int
    ) -> bool:
        at = client.get("at") or [0, 0]
        size = client.get("size") or [0, 0]
        cx = int(at[0]) + int(size[0]) // 2
        cy = int(at[1]) + int(size[1]) // 2
        return mx <= cx < mx + mw and my <= cy < my + mh

    # ── Window lifecycle ─────────────────────────────────────────────
    def list_windows(self) -> List[Dict[str, Any]]:
        clients = self._clients()
        return [
            {
                "address": str(c.get("address") or ""),
                "class": str(c.get("class") or ""),
                "title": str(c.get("title") or ""),
                "pid": int(c.get("pid") or 0),
                "at": c.get("at") or [0, 0],
                "size": c.get("size") or [0, 0],
                "workspace": (c.get("workspace") or {}).get("id"),
            }
            for c in clients
        ]

    def close_window(self, window: str) -> ActionResult:
        ok, msg = self._dispatch(f'hl.dsp.closewindow({{address:{window}}})')
        return ActionResult(ok=ok, action="close_window", message=msg, meta={"window": window})

    def move_window(self, window: str, x: int, y: int) -> ActionResult:
        ok, msg = self._dispatch(
            f'hl.dsp.movewindow({{address:{window},x:{int(x)},y:{int(y)}}})'
        )
        return ActionResult(ok=ok, action="move_window", message=msg)

    def resize_window(self, window: str, width: int, height: int) -> ActionResult:
        ok, msg = self._dispatch(
            f'hl.dsp.resizewindow({{address:{window},w:{int(width)},h:{int(height)}}})'
        )
        return ActionResult(ok=ok, action="resize_window", message=msg)

    def focus_meta(self) -> Dict[str, Any]:
        """Where input actually went — essential when a panel steals focus."""
        if not shutil.which("hyprctl"):
            return {}
        proc = _run(["hyprctl", "activewindow", "-j"], _HYPRCTL_TIMEOUT_S)
        try:
            data = json.loads(proc.stdout or "{}")
        except json.JSONDecodeError:
            return {}
        if not isinstance(data, dict):
            return {}
        return {
            "active_window": {
                "class": str(data.get("class") or ""),
                "title": str(data.get("title") or ""),
                "address": str(data.get("address") or ""),
            }
        }

    def capabilities(self) -> Dict[str, Any]:
        monitor = self._monitor_for(None)
        return {
            "backend": "wayland",
            "platform": "linux",
            "compositor": "hyprland" if shutil.which("hyprctl") else "wayland-generic",
            "element_source": "windows",
            "input": (
                "ydotool" if shutil.which("ydotool")
                else "wtype" if shutil.which("wtype")
                else "none"
            ),
            "pointer_injector": "ydotool" if shutil.which("ydotool") else "none",
            "keyboard_injector": _keyboard_injector() or "none",
            "background_input": False,
            "fullscreen": True,
            "multi_monitor": len(self._monitors()) > 1,
            "native_value": False,
            "monitor": monitor.get("name"),
            "monitor_scale": monitor.get("scale"),
        }

    # ── Element resolution ──────────────────────────────────────────
    def _resolve_center(
        self, element: Optional[int], x: Optional[int], y: Optional[int]
    ) -> Tuple[Optional[int], Optional[int]]:
        if x is not None and y is not None:
            return x, y
        if element is not None:
            for el in self._last_elements:
                if el.index == element:
                    # A stale index (from an earlier capture or another app)
                    # used to click at a completely unrelated coordinate.
                    token = str(getattr(el, "element_token", "") or "")
                    captured = (getattr(el, "attributes", None) or {}).get("captured_at")
                    if captured is None:
                        captured = token.rsplit("|", 1)[-1]
                    if captured and str(captured) != str(self._snapshot_id):
                        return None, None
                    return el.center()
        return None, None

    def _move_pointer(self, x: int, y: int) -> Tuple[bool, str]:
        if shutil.which("hyprctl"):
            return self._dispatch(f"hl.dsp.cursor.move({{x={x}, y={y}}})")
        if shutil.which("ydotool"):
            proc = _run(["ydotool", "mousemove", str(x), str(y)], _HYPRCTL_TIMEOUT_S)
            return proc.returncode == 0, (proc.stderr or proc.stdout or "").strip()
        return False, "no pointer injector (install ydotool)"

    # ── Pointer actions ─────────────────────────────────────────────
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
        cx, cy = self._resolve_center(element, x, y)
        if cx is None or cy is None:
            hint = ""
            if element is not None:
                hint = (
                    f" (element {element} is not in the current snapshot "
                    f"#{self._snapshot_id}; capture again or pass x/y)"
                )
            return ActionResult(
                ok=False,
                action="click",
                message="click needs a valid element index or explicit x/y" + hint,
            )
        moved_ok, moved_msg = self._move_pointer(cx, cy)

        injector = _input_injector()
        if injector != "ydotool":
            return ActionResult(
                ok=False,
                action="click",
                message=(
                    f"pointer moved to ({cx},{cy}) but button injection is "
                    "unavailable: Hyprland exposes no click dispatcher. "
                    "Install ydotool (`sudo dnf install ydotool`) to enable "
                    "clicks, or relaunch the target app under XWayland."
                ),
                meta={"cursor_moved": moved_ok, "cursor": [cx, cy]},
            )

        code = _YDOTOOL_BUTTON.get(button, "0xC0")
        repeats = max(1, min(int(click_count), 5))
        proc = _run(
            ["ydotool", "click", "--repeat", str(repeats), code], _HYPRCTL_TIMEOUT_S
        )
        ok = proc.returncode == 0
        return ActionResult(
            ok=ok,
            action="click",
            message=(
                f"clicked {button} at ({cx},{cy})"
                if ok
                else f"ydotool click failed: {(proc.stderr or proc.stdout).strip()[:200]}"
            ),
            meta={
                "cursor": [cx, cy], "injector": injector, **self.focus_meta()
            },
        )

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
        start = from_xy
        end = to_xy
        if start is None and from_element is not None:
            for el in self._last_elements:
                if el.index == from_element:
                    start = el.center()
        if end is None and to_element is not None:
            for el in self._last_elements:
                if el.index == to_element:
                    end = el.center()
        if not start or not end:
            return ActionResult(
                ok=False,
                action="drag",
                message="drag needs from/to elements or coordinates",
            )

        code = _YDOTOOL_BUTTON.get(button, "0xC0")
        if _input_injector() != "ydotool":
            self._move_pointer(start[0], start[1])
            return ActionResult(
                ok=False,
                action="drag",
                message=(
                    "drag needs button hold/release, which only ydotool "
                    "provides on Wayland. Install ydotool or use XWayland."
                ),
                meta={"cursor": list(start)},
            )

        down = _run(["ydotool", "click", code], _HYPRCTL_TIMEOUT_S)
        steps = 12
        for i in range(1, steps + 1):
            sx = start[0] + (end[0] - start[0]) * i // steps
            sy = start[1] + (end[1] - start[1]) * i // steps
            self._move_pointer(sx, sy)
        up = _run(["ydotool", "click", code], _HYPRCTL_TIMEOUT_S)
        ok = down.returncode == 0 and up.returncode == 0
        return ActionResult(
            ok=ok,
            action="drag",
            message=f"dragged {start} -> {end}" if ok else "ydotool drag failed",
            meta={"from": list(start), "to": list(end)},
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
        cx, cy = self._resolve_center(element, x, y)
        if cx is not None and cy is not None:
            self._move_pointer(cx, cy)
        if _input_injector() != "ydotool":
            return ActionResult(
                ok=False,
                action="scroll",
                message="scroll needs wheel injection (ydotool) on Wayland",
                meta={"cursor": [cx, cy]},
            )
        # ydotool scroll takes a signed distance; 15 ≈ one wheel tick.
        sign = -1 if direction in ("up", "left") else 1
        distance = sign * 15 * max(1, min(int(amount), 20))
        proc = _run(["ydotool", "scroll", str(distance)], _HYPRCTL_TIMEOUT_S)
        return ActionResult(
            ok=proc.returncode == 0,
            action="scroll",
            message=f"scrolled {direction} x{amount}",
        )

    # ── Keyboard ────────────────────────────────────────────────────
    def _paste_text(self, text: str) -> Optional[ActionResult]:
        """Paste long text via the clipboard — one IPC call instead of
        thousands of keystrokes on Wayland."""
        copy_cmd = None
        for candidate in ("wl-copy", "xclip", "xsel"):
            if shutil.which(candidate):
                copy_cmd = candidate
                break
        if copy_cmd is None:
            return None
        try:
            if copy_cmd == "wl-copy":
                proc = subprocess.run(
                    ["wl-copy"], input=text, text=True,
                    capture_output=True, timeout=_HYPRCTL_TIMEOUT_S,
                    env=_compositor_env(),
                )
            elif copy_cmd == "xclip":
                proc = subprocess.run(
                    ["xclip", "-selection", "clipboard"], input=text, text=True,
                    capture_output=True, timeout=_HYPRCTL_TIMEOUT_S,
                    env=_compositor_env(),
                )
            else:
                proc = subprocess.run(
                    ["xsel", "--clipboard", "--input"], input=text, text=True,
                    capture_output=True, timeout=_HYPRCTL_TIMEOUT_S,
                    env=_compositor_env(),
                )
            if proc.returncode != 0:
                return None
        except Exception as exc:
            logger.debug("clipboard copy failed: %s", exc)
            return None
        pasted = self.key("ctrl+v")
        if not pasted.ok:
            return None
        pasted.action = "type"
        pasted.message = f"pasted {len(text)} chars via {copy_cmd} + ctrl+v"
        pasted.meta = {**(pasted.meta or {}), "clipboard": copy_cmd}
        return pasted

    def type_text(self, text: str, element: Optional[int] = None) -> ActionResult:
        if not text:
            return ActionResult(ok=True, action="type", message="nothing to type")
        paste_threshold = 200
        try:
            from alice_cli.config import load_config_readonly

            cu = (load_config_readonly() or {}).get("computer_use") or {}
            paste_threshold = int(cu.get("type_chunk_chars", 200) or 200)
            if cu.get("clipboard_paste", True) and len(text) >= paste_threshold:
                pasted = self._paste_text(text)
                if pasted is not None:
                    return pasted
        except Exception:
            pass
        if shutil.which("wtype"):
            # Chunk long strings so a single slow keystroke burst cannot stall
            # the compositor; verify the total after each batch at the tool
            # layer (_verify_action). Short text stays a single call.
            chunks = [
                text[i:i + max(1, paste_threshold)]
                for i in range(0, len(text), max(1, paste_threshold))
            ]
            proc = None
            for chunk in chunks:
                proc = _run(["wtype", "--", chunk], _HYPRCTL_TIMEOUT_S)
                if proc.returncode != 0:
                    break
            return ActionResult(
                ok=proc is not None and proc.returncode == 0,
                action="type",
                message=f"typed {len(text)} chars via wtype in {len(chunks)} chunk(s)",
                meta=self.focus_meta(),
            )
        if shutil.which("ydotool"):
            proc = _run(["ydotool", "type", "--", text], _HYPRCTL_TIMEOUT_S)
            stderr = (proc.stderr or "").lower()
            if (
                (proc.returncode < 0 or "stack smashing" in stderr)
                and shutil.which("wtype")
            ):
                proc = _run(["wtype", "--", text], _HYPRCTL_TIMEOUT_S)
                injector = "wtype"
            else:
                injector = "ydotool"
            return ActionResult(
                ok=proc.returncode == 0,
                action="type",
                message=f"typed {len(text)} chars via {injector}",
                meta=self.focus_meta(),
            )
        return ActionResult(
            ok=False,
            action="type",
            message=(
                "keyboard injection unavailable: install wtype or ydotool "
                "(`sudo dnf install wtype`) — the compositor has no typing "
                "dispatcher."
            ),
        )

    def key(self, keys: str) -> ActionResult:
        injector = _keyboard_injector()
        if injector is None:
            return ActionResult(
                ok=False,
                action="key",
                message="keyboard injection unavailable (install wtype or ydotool)",
            )
        combo = _normalize_keys(keys)
        if not combo:
            return ActionResult(ok=False, action="key", message="empty key combo")
        mods = {
            "ctrl": "CTRL", "shift": "SHIFT", "alt": "ALT",
            # wtype takes XKB modifier names; Super is `logo`, not `SUPER`.
            # The old `SUPER` value made `wtype -M SUPER` exit non-zero while
            # the tool still reported "sent super via wtype" (ok=false).
            "cmd": "logo", "super": "logo", "win": "logo", "meta": "logo",
        }
        if injector == "wtype":
            argv: List[str] = []
            for k in combo:
                if k in mods:
                    argv += ["-M", mods[k]]
                else:
                    argv += ["-k", _KEYSYM_NAMES.get(k, k)]
            for k in reversed(combo):
                if k in mods:
                    argv += ["-m", mods[k]]
            proc = _run(["wtype"] + argv, _HYPRCTL_TIMEOUT_S)
        else:
            codes = [_YDOTOOL_KEYCODES.get(k) for k in combo]
            if any(code is None for code in codes):
                unknown = [k for k, code in zip(combo, codes) if code is None]
                return ActionResult(
                    ok=False,
                    action="key",
                    message=(
                        f"ydotool keycode unknown for {unknown}; install wtype "
                        "for named keys (wtype -k Return/-k Tab)"
                    ),
                )
            argv = ["ydotool", "key"]
            argv += [f"{code}:1" for code in codes]
            argv += [f"{code}:0" for code in reversed(codes)]
            proc = _run(argv, _HYPRCTL_TIMEOUT_S)
            stderr = (proc.stderr or "").lower()
            crashed = proc.returncode < 0 or "stack smashing" in stderr
            if crashed and shutil.which("wtype"):
                # ydotool can abort with "*** stack smashing detected ***"
                # on some Wayland sessions. Retry the same combo on wtype
                # instead of reporting a misleading key failure.
                wargv: List[str] = []
                for k in combo:
                    if k in mods:
                        wargv += ["-M", mods[k]]
                    else:
                        wargv += ["-k", _KEYSYM_NAMES.get(k, k)]
                for k in reversed(combo):
                    if k in mods:
                        wargv += ["-m", mods[k]]
                fallback = _run(["wtype"] + wargv, _HYPRCTL_TIMEOUT_S)
                if fallback.returncode == 0:
                    injector = "wtype"
                    proc = fallback
        detail = (proc.stderr or proc.stdout or "").strip()[:200]
        ok = proc.returncode == 0
        if ok:
            message = f"sent {keys} via {injector}"
        else:
            message = f"key {keys} via {injector} failed (rc={proc.returncode}): {detail or 'no stderr'}"
        return ActionResult(
            ok=ok,
            action="key",
            message=message,
            meta={"injector": injector, "combo": combo, **self.focus_meta()},
        )

    # ── Introspection ───────────────────────────────────────────────
    def list_apps(self) -> List[Dict[str, Any]]:
        apps: Dict[Tuple[str, int], Dict[str, Any]] = {}
        for c in self._clients():
            if not self._visible(c):
                continue
            key = (str(c.get("class", "")), int(c.get("pid") or 0))
            entry = apps.setdefault(
                key,
                {
                    "name": key[0],
                    "bundle_id": key[0],
                    "pid": key[1],
                    "window_count": 0,
                    "windows": [],
                },
            )
            entry["window_count"] += 1
            entry["windows"].append(str(c.get("title", "")))
        return list(apps.values())

    def focus_app(self, app: str, raise_window: bool = False) -> ActionResult:
        target = self._target_window(app)
        if not target:
            return ActionResult(
                ok=False, action="focus", message=f"no visible window matches {app!r}"
            )
        address = str(target.get("address", ""))
        ok, msg = self._dispatch(f'hl.dsp.focus({{window="{address}"}})')
        if not ok:
            # Fall back to the window's workspace, which surfaces it.
            ws = (target.get("workspace") or {}).get("id")
            if ws is not None:
                ok, msg = self._dispatch(f"hl.dsp.focus({{workspace={int(ws)}}})")
        return ActionResult(
            ok=ok,
            action="focus",
            message=(
                f"focused {target.get('class')} ({address})"
                if ok
                else f"focus failed: {msg}"
            ),
        )

    def set_value(self, value: str, element: Optional[int] = None) -> ActionResult:
        return ActionResult(
            ok=False,
            action="set_value",
            message=(
                "set_value needs the accessibility bridge (AT-SPI), which is "
                "X11-only in this driver. Focus the field and use type/click."
            ),
        )
