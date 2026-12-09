"""AT-SPI backend for Linux computer use.

The compositor-native Wayland backend can enumerate windows but not widgets.
AT-SPI is the Linux accessibility tree and it is display-server agnostic: it
works on X11 and Wayland (Hyprland, KWin, GNOME) as long as the accessibility
bus is running. This backend wraps the Wayland backend for screenshots and
global input, and replaces the window-only element list with real widgets:
roles, names, bounds, actions and text/value interfaces.

Element actions use AT-SPI first (`DoAction`, `SetTextContents`,
`Value.SetCurrentValue`, `GrabFocus`) so a click can land without moving the
real pointer. Apps that expose no useful tree fall back to the Wayland
backend's screenshot + ydotool path.
"""

from __future__ import annotations

import asyncio
import base64
import logging
import os
import re
import shutil
import threading
from typing import Any, Dict, List, Optional, Tuple

from tools.computer_use.backend import (
    ActionResult,
    CaptureResult,
    ComputerUseBackend,
    UIElement,
)

logger = logging.getLogger(__name__)

_ATSPI_ROOT_SERVICE = "org.a11y.atspi.Registry"
_ATSPI_ROOT_PATH = "/org/a11y/atspi/accessible/root"
_ATSPI_IFACE = "org.a11y.atspi.Accessible"
_ATSPI_COMPONENT = "org.a11y.atspi.Component"
_ATSPI_ACTION = "org.a11y.atspi.Action"
_ATSPI_TEXT = "org.a11y.atspi.Text"
_ATSPI_EDITABLE_TEXT = "org.a11y.atspi.EditableText"
_ATSPI_VALUE = "org.a11y.atspi.Value"
_ATSPI_APPLICATION = "org.a11y.atspi.Application"

_MAX_NODES = 400
_MAX_DEPTH = 12
_COORD_SCREEN = 0
_SCREEN_SENTINELS = {"screen", "desktop", "fullscreen", "full screen", "all"}
_CONTAINER_ROLES = {
    "generic", "group", "panel", "filler", "section", "viewport",
    "scroll pane", "canvas", "drawing area", "unknown",
}
_NON_ACTION_ROLES = {"application", "frame", "window", "dialog", "generic",
                     "group", "panel", "filler", "section", "viewport"}


def atspi_available() -> bool:
    """True when a python D-Bus client and the a11y bus are reachable."""
    try:
        import glob

        uid = os.getuid()
        if not glob.glob(f"/run/user/{uid}/at-spi/bus*"):
            return False
        import dbus_next  # noqa: F401
    except Exception:
        return False
    return True


class _AsyncBridge:
    """Run dbus_next coroutines on one private asyncio loop."""

    def __init__(self) -> None:
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(
            target=self._run, name="alice-atspi", daemon=True
        )
        self._ready = threading.Event()
        self._thread.start()
        self._ready.wait(timeout=5)

    def _run(self) -> None:
        asyncio.set_event_loop(self._loop)
        self._ready.set()
        self._loop.run_forever()

    def call(self, coro, timeout: float = 10.0):
        future = asyncio.run_coroutine_threadsafe(coro, self._loop)
        return future.result(timeout=timeout)

    def stop(self) -> None:
        try:
            self._loop.call_soon_threadsafe(self._loop.stop)
        except Exception:
            pass


class ATSPIBackend(ComputerUseBackend):
    """Widget-level elements from AT-SPI + Wayland capture/input."""

    def __init__(self, screen_backend: Optional[ComputerUseBackend] = None) -> None:
        from tools.computer_use.gnome_backend import GNOMBackend, gnome_available
        from tools.computer_use.kwin_backend import KWinBackend, kwin_available
        from tools.computer_use.wayland_backend import WaylandBackend
        from tools.computer_use.wlroots_backend import WlrootsBackend, wlroots_available

        if screen_backend is not None:
            self._screen = screen_backend
        elif gnome_available():
            self._screen = GNOMBackend()
        elif kwin_available():
            self._screen = KWinBackend()
        elif wlroots_available():
            self._screen = WlrootsBackend()
        else:
            self._screen = WaylandBackend()
        self._bridge: Optional[_AsyncBridge] = None
        self._session_bus = None
        self._abus = None
        self._snapshot_id = 0
        self._last_elements: List[UIElement] = []
        self._started = False

    # ── Lifecycle ───────────────────────────────────────────────────
    def start(self) -> None:
        if self._started:
            return
        self._screen.start()
        self._bridge = _AsyncBridge()
        self._session_bus = self._bridge.call(self._connect_session(), 15)
        self._abus = self._bridge.call(self._connect_a11y(self._session_bus), 15)
        self._started = True

    def stop(self) -> None:
        try:
            self._screen.stop()
        finally:
            if self._bridge:
                self._bridge.stop()
                self._bridge = None
            self._started = False

    def is_available(self) -> bool:
        return atspi_available() and self._screen.is_available()

    # ── D-Bus ───────────────────────────────────────────────────────
    async def _connect_session(self):
        from dbus_next.aio import MessageBus

        return await MessageBus().connect()

    async def _connect_a11y(self, session):
        from dbus_next import Message
        from dbus_next.aio import MessageBus

        msg = Message(
            destination="org.a11y.Bus",
            path="/org/a11y/bus",
            interface="org.a11y.Bus",
            member="GetAddress",
        )
        reply = await session.call(msg)
        address = reply.body[0]
        return await MessageBus(bus_address=address).connect()

    async def _call(
        self,
        service: str,
        path: str,
        interface: str,
        member: str,
        signature: str = "",
        body: Optional[list] = None,
    ):
        from dbus_next import Message, MessageType

        if self._abus is None:
            raise RuntimeError("AT-SPI bus is not connected")
        msg = Message(
            destination=service,
            path=path,
            interface=interface,
            member=member,
            signature=signature,
            body=body or [],
        )
        reply = await self._abus.call(msg)
        if reply.message_type == MessageType.ERROR:
            raise RuntimeError(
                f"{reply.error_name or 'AT-SPI error'}: "
                f"{reply.body[0] if reply.body else ''}"
            )
        return reply

    async def _prop(
        self, service: str, path: str, interface: str, name: str
    ):
        reply = await self._call(
            service,
            path,
            "org.freedesktop.DBus.Properties",
            "Get",
            "ss",
            [interface, name],
        )
        if not reply.body:
            return None
        value = reply.body[0]
        return getattr(value, "value", value)

    async def _children(self, service: str, path: str) -> List[Tuple[str, str]]:
        reply = await self._call(service, path, _ATSPI_IFACE, "GetChildren")
        children = reply.body[0] if reply.body else []
        result: List[Tuple[str, str]] = []
        for item in children or []:
            if isinstance(item, (list, tuple)) and len(item) >= 2:
                result.append((str(item[0]), str(item[1])))
        return result

    async def _role(self, service: str, path: str) -> str:
        reply = await self._call(service, path, _ATSPI_IFACE, "GetRoleName")
        return str(reply.body[0]) if reply.body else ""

    async def _interfaces(self, service: str, path: str) -> List[str]:
        reply = await self._call(service, path, _ATSPI_IFACE, "GetInterfaces")
        return list(reply.body[0] or []) if reply.body else []

    async def _actions(self, service: str, path: str) -> List[str]:
        reply = await self._call(service, path, _ATSPI_ACTION, "GetActions")
        actions = reply.body[0] if reply.body else []
        names = []
        for action in actions or []:
            if isinstance(action, (list, tuple)) and action:
                name = str(action[0]).strip()
                if name:
                    names.append(name)
            elif isinstance(action, str) and action.strip():
                names.append(action.strip())
        return names

    async def _extents(self, service: str, path: str) -> Tuple[int, int, int, int]:
        reply = await self._call(
            service, path, _ATSPI_COMPONENT, "GetExtents", "u", [_COORD_SCREEN]
        )
        if not reply.body:
            return (0, 0, 0, 0)
        ext = reply.body[0]
        if isinstance(ext, (list, tuple)) and len(ext) >= 4:
            return (int(ext[0]), int(ext[1]), int(ext[2]), int(ext[3]))
        return (0, 0, 0, 0)

    async def _text(self, service: str, path: str) -> str:
        try:
            reply = await self._call(
                service, path, _ATSPI_TEXT, "GetText", "ii", [0, -1]
            )
            return str(reply.body[0]) if reply.body else ""
        except Exception:
            return ""

    # ── Snapshot ────────────────────────────────────────────────────
    async def _snapshot_async(
        self, app: Optional[str], max_elements: int
    ) -> List[UIElement]:
        root_children = await self._children(_ATSPI_ROOT_SERVICE, _ATSPI_ROOT_PATH)
        app_lower = (app or "").strip().lower()
        candidates: List[Tuple[str, str, str]] = []
        for service, path in root_children:
            name = str(await self._prop(service, path, _ATSPI_IFACE, "Name") or "")
            frame_titles: List[str] = []
            try:
                for cs, cp in (await self._children(service, path))[:4]:
                    frame_titles.append(
                        str(await self._prop(cs, cp, _ATSPI_IFACE, "Name") or "")
                    )
            except Exception:
                pass
            blob = " ".join([name, *frame_titles]).lower()
            _app_parts = [p for p in re.split(r"[.\s_-]+", app_lower) if len(p) > 2]
            if (
                not app_lower
                or app_lower in blob
                or blob in app_lower
                or any(part in blob for part in _app_parts)
            ):
                candidates.append((service, path, name))
        if not candidates and root_children:
            # No match: use the first application with children, else all.
            for service, path in root_children:
                name = str(await self._prop(service, path, _ATSPI_IFACE, "Name") or "")
                candidates.append((service, path, name))

        elements: List[UIElement] = []
        service_app = {svc: name for svc, _path, name in candidates}
        snapshot_id = self._snapshot_id + 1
        queue: List[Tuple[str, str, int]] = [
            (svc, path, 0) for svc, path, _name in candidates
        ]
        seen = set()
        while queue and len(elements) < max_elements:
            service, path, depth = queue.pop(0)
            key = (service, path)
            if key in seen or depth > _MAX_DEPTH:
                continue
            seen.add(key)
            try:
                role = await self._role(service, path)
                name = str(await self._prop(service, path, _ATSPI_IFACE, "Name") or "")
                desc = str(
                    await self._prop(service, path, _ATSPI_IFACE, "Description") or ""
                )
                bounds = await self._extents(service, path)
                interfaces = await self._interfaces(service, path)
                actions = (
                    await self._actions(service, path)
                    if _ATSPI_ACTION in interfaces else []
                )
                text = (
                    await self._text(service, path)
                    if _ATSPI_TEXT in interfaces else ""
                )
                # Applications are containers, not clickable targets. Walk
                # their children without adding a zero-bound row to the list.
                if role == "application" and bounds == (0, 0, 0, 0):
                    for child in await self._children(service, path):
                        queue.append((child[0], child[1], depth + 1))
                    continue
                # Layout containers (generic/group/panel/...) are traversal
                # nodes, not targets; keep the element list about controls.
                if role in _CONTAINER_ROLES and not actions:
                    for child in await self._children(service, path):
                        queue.append((child[0], child[1], depth + 1))
                    continue
                # Skip invisible/zero-size shells unless they carry a name or
                # action (menus can report 0x0 until opened). GTK also emits
                # 1x1 sentinels at INT_MIN coordinates for hidden children.
                hidden = (
                    bounds == (0, 0, 0, 0)
                    or bounds[0] < -100000
                    or bounds[1] < -100000
                    or (bounds[2] <= 1 and bounds[3] <= 1)
                )
                if hidden and not name and not actions:
                    child_list = await self._children(service, path)
                    for child in child_list:
                        queue.append((child[0], child[1], depth + 1))
                    continue
                label = name or desc or text[:80]
                elements.append(
                    UIElement(
                        index=len(elements) + 1,
                        role=role or "unknown",
                        label=label,
                        bounds=bounds,
                        app=service_app.get(service, ""),
                        pid=0,
                        window_id=0,
                        attributes={
                            "service": service,
                            "path": path,
                            "actions": actions,
                            "interfaces": interfaces,
                            "text": text[:200],
                        },
                        element_token=f"{service}|{path}|{snapshot_id}",
                    )
                )
                for child in await self._children(service, path):
                    queue.append((child[0], child[1], depth + 1))
            except Exception as exc:
                logger.debug("AT-SPI node skipped %s %s: %s", service, path, exc)
                # A node that lacks one interface can still expose children
                # (e.g. a web area whose Accessible.GetRoleName is missing).
                # Keep walking instead of pruning the whole subtree.
                try:
                    for child in await self._children(service, path):
                        queue.append((child[0], child[1], depth + 1))
                except Exception:
                    pass
                continue
        self._snapshot_id = snapshot_id
        return elements

    def _resolve_app(self, app: Optional[str]) -> Optional[str]:
        return app.strip() if app and app.strip().lower() not in {
            "screen", "desktop", "fullscreen", "full screen", "all"
        } else None

    # ── Capture ─────────────────────────────────────────────────────
    def capture(
        self,
        mode: str = "som",
        app: Optional[str] = None,
        monitor: Optional[str] = None,
    ) -> CaptureResult:
        if self._bridge is None:
            self.start()
        screen_requested = bool(
            monitor or (app and app.strip().lower() in _SCREEN_SENTINELS)
        )
        target_app = self._resolve_app(app)
        # AT-SPI extents are app/window-relative for many toolkits even with
        # CoordType.SCREEN. Resolve the focused app when none was given so
        # every element comes from one coordinate space.
        if target_app is None:
            try:
                active = self._screen._active_window()  # type: ignore[attr-defined]
                target_app = str(active.get("class") or "") or None
            except Exception:
                target_app = None
        elements = self._bridge.call(
            self._snapshot_async(target_app, _MAX_NODES), 20
        )
        screen_app = "screen" if screen_requested else target_app
        # Ask the compositor backend for a plain capture; AT-SPI draws the
        # widget overlays itself (a window overlay + widget overlay would
        # produce two competing number sets).
        screen_cap = self._screen.capture(
            mode="vision",
            app=screen_app,
            monitor=monitor,
        )
        # Add the target window origin to window-relative AT-SPI bounds.
        # GNOME/wlroots capture the full screen, so their extents are already
        # in screen space; only crop-capturing backends need the offset.
        origin = (0, 0)
        if target_app and not getattr(self._screen, "captures_fullscreen", False):
            try:
                win = self._screen._target_window(target_app)  # type: ignore[attr-defined]
                at = win.get("at") if isinstance(win, dict) else None
                if isinstance(at, (list, tuple)) and len(at) == 2:
                    origin = (int(at[0]), int(at[1]))
            except Exception:
                pass
        if origin != (0, 0):
            elements = [
                UIElement(
                    index=el.index,
                    role=el.role,
                    label=el.label,
                    bounds=(
                        el.bounds[0] + origin[0],
                        el.bounds[1] + origin[1],
                        el.bounds[2],
                        el.bounds[3],
                    ),
                    app=el.app,
                    pid=el.pid,
                    window_id=el.window_id,
                    attributes=el.attributes,
                    element_token=el.element_token,
                )
                for el in elements
            ]
        self._last_elements = elements
        png = screen_cap.png_b64
        width, height = screen_cap.width, screen_cap.height
        if png and mode == "som" and elements:
            try:
                from tools.computer_use.wayland_backend import WaylandBackend

                raw = base64.b64decode(png)
                raw = WaylandBackend._draw_som_overlay(raw, elements)
                png = base64.b64encode(raw).decode("ascii")
                width, height = WaylandBackend._png_size(raw) or (width, height)
            except Exception:
                pass
        caps = self.capabilities()
        caps["element_source"] = "atspi"
        caps["native_value"] = True
        caps["fullscreen"] = True
        return CaptureResult(
            mode=mode,
            width=width,
            height=height,
            png_b64=png if mode != "ax" else None,
            elements=elements if mode in ("ax", "som") else [],
            app=(screen_cap.app if screen_requested else (target_app or screen_cap.app)),
            window_title=screen_cap.window_title,
            png_bytes_len=len(base64.b64decode(png)) if png else 0,
            image_mime_type="image/png" if png else None,
            capabilities=caps,
        )

    # ── Element resolution ──────────────────────────────────────────
    def _element(self, index: Optional[int]) -> Optional[UIElement]:
        if index is None:
            return None
        for el in self._last_elements:
            if el.index == index:
                return el
        return None

    def _do_action(self, el: UIElement, preferred=("click", "press", "activate")) -> bool:
        if str(el.role).lower() in _NON_ACTION_ROLES:
            return False
        attrs = el.attributes or {}
        actions = attrs.get("actions") or []
        service = attrs.get("service")
        path = attrs.get("path")
        if not service or not path:
            return False
        for want in preferred:
            for idx, name in enumerate(actions):
                if want in str(name).lower():
                    try:
                        self._bridge.call(
                            self._call(
                                service, path, _ATSPI_ACTION, "DoAction", "i", [idx]
                            ),
                            10,
                        )
                        return True
                    except Exception:
                        return False
        return False

    def _grab_focus(self, el: UIElement) -> None:
        attrs = el.attributes or {}
        service = attrs.get("service")
        path = attrs.get("path")
        if service and path:
            try:
                self._bridge.call(
                    self._call(service, path, _ATSPI_COMPONENT, "GrabFocus"), 10
                )
            except Exception:
                pass

    def _set_text(self, el: UIElement, text: str) -> bool:
        attrs = el.attributes or {}
        interfaces = attrs.get("interfaces") or []
        service = attrs.get("service")
        path = attrs.get("path")
        if not service or not path:
            return False
        try:
            if _ATSPI_EDITABLE_TEXT in interfaces:
                self._bridge.call(
                    self._call(
                        service, path, _ATSPI_EDITABLE_TEXT,
                        "SetTextContents", "s", [text],
                    ),
                    10,
                )
                return True
            if _ATSPI_TEXT in interfaces:
                self._bridge.call(
                    self._call(
                        service, path, _ATSPI_TEXT,
                        "SetTextContents", "s", [text],
                    ),
                    10,
                )
                return True
        except Exception:
            return False
        return False

    # ── Pointer/keyboard ────────────────────────────────────────────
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
        if el is not None and button == "left" and click_count == 1:
            if self._do_action(el):
                return ActionResult(
                    ok=True, action="click",
                    message=f"AT-SPI action on element #{element} ({el.role})",
                    meta={"element": element, "role": el.role, "atspi": True},
                )
        if el is not None:
            self._grab_focus(el)
            x, y = el.center()
        return self._screen.click(
            x=x, y=y, button=button, click_count=click_count, modifiers=modifiers
        )

    def type_text(self, text: str, element: Optional[int] = None) -> ActionResult:
        el = self._element(element)
        if el is not None and self._set_text(el, text):
            return ActionResult(
                ok=True, action="type",
                message=f"set text on element #{element} via AT-SPI",
                meta={"element": element, "atspi": True},
            )
        if el is not None:
            self._grab_focus(el)
        return self._screen.type_text(text)

    def set_value(self, value: str, element: Optional[int] = None) -> ActionResult:
        el = self._element(element)
        if el is not None and self._set_text(el, value):
            return ActionResult(
                ok=True, action="set_value",
                message=f"set value on element #{element} via AT-SPI",
                meta={"element": element, "atspi": True},
            )
        if el is not None:
            self._grab_focus(el)
            return self._screen.type_text(value)
        return ActionResult(
            ok=False, action="set_value",
            message="set_value needs an element index from the last capture",
        )

    def key(self, keys: str) -> ActionResult:
        return self._screen.key(keys)

    def scroll(self, **kwargs) -> ActionResult:
        return self._screen.scroll(**kwargs)

    def drag(self, **kwargs) -> ActionResult:
        return self._screen.drag(**kwargs)

    def list_apps(self) -> List[Dict[str, Any]]:
        if self._bridge is None:
            self.start()
        root_children = self._bridge.call(
            self._children(_ATSPI_ROOT_SERVICE, _ATSPI_ROOT_PATH), 15
        )
        apps = []
        for service, path in root_children:
            name = str(
                self._bridge.call(
                    self._prop(service, path, _ATSPI_IFACE, "Name"), 10
                ) or ""
            )
            try:
                children = self._bridge.call(self._children(service, path), 10)
            except Exception:
                children = []
            apps.append(
                {
                    "name": name,
                    "bundle_id": name,
                    "pid": 0,
                    "window_count": len(children),
                    "windows": [
                        str(
                            self._bridge.call(
                                self._prop(cs, cp, _ATSPI_IFACE, "Name"), 8
                            ) or ""
                        )
                        for cs, cp in children[:8]
                    ],
                }
            )
        return apps

    def focus_app(self, app: str, raise_window: bool = False) -> ActionResult:
        return self._screen.focus_app(app, raise_window=raise_window)

    def capabilities(self) -> Dict[str, Any]:
        input_name = "ydotool" if shutil.which("ydotool") else (
            "wtype" if shutil.which("wtype") else "none"
        )
        return {
            "backend": "atspi+wayland",
            "platform": "linux",
            "compositor": "hyprland" if shutil.which("hyprctl") else "unknown",
            "element_source": "atspi",
            "input": input_name,
            "background_input": "partial",
            "fullscreen": True,
            "multi_monitor": False,
            "native_value": True,
        }


__all__ = ["ATSPIBackend", "atspi_available"]
