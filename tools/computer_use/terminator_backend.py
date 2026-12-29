"""Windows computer-use backend via Terminator's MCP stdio server.

Terminator exposes UI Automation (UIA) trees and input control over MCP.
This backend speaks JSON-RPC 2.0 over stdio to ``terminator-mcp-agent`` and
adapts its tool calls to Alice's :class:`ComputerUseBackend` contract.

Terminator is Windows-only per its upstream README; on Linux/macOS
:func:`terminator_available` always returns False.
"""

from __future__ import annotations

import base64
import json
import logging
import os
import shutil
import subprocess
import sys
import threading
from typing import Any, Dict, List, Optional, Tuple

from tools.computer_use.backend import (
    ActionResult,
    CaptureResult,
    ComputerUseBackend,
    UIElement,
)

logger = logging.getLogger(__name__)

_TERMINATOR_COMMANDS = ("terminator-mcp-agent", "terminator")


def terminator_command() -> Optional[str]:
    """Return the Terminator MCP executable on Windows, or None."""
    if sys.platform != "win32":
        return None
    override = os.environ.get("TERMINATOR_MCP_CMD", "").strip()
    if override:
        return override
    for name in _TERMINATOR_COMMANDS:
        hit = shutil.which(name)
        if hit:
            return hit
    return None


def terminator_available() -> bool:
    return terminator_command() is not None


class _StdioMCPClient:
    """Minimal newline-delimited JSON-RPC 2.0 client over MCP stdio."""

    def __init__(self, command: str) -> None:
        self._command = command
        self._proc: Optional[subprocess.Popen] = None
        self._lock = threading.Lock()
        self._req_id = 0

    def start(self) -> None:
        if self._proc and self._proc.poll() is None:
            return
        self._proc = subprocess.Popen(
            [self._command],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            bufsize=1,
        )
        self.call("initialize", {
            "protocolVersion": "2024-11-05",
            "capabilities": {},
            "clientInfo": {"name": "alice-agent", "version": "1.0"},
        })

    def stop(self) -> None:
        proc, self._proc = self._proc, None
        if proc and proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=3)
            except Exception:
                proc.kill()

    def call(self, method: str, params: Dict[str, Any]) -> Dict[str, Any]:
        with self._lock:
            if not self._proc or not self._proc.stdin or not self._proc.stdout:
                raise RuntimeError("Terminator MCP client is not started")
            self._req_id += 1
            payload = {"jsonrpc": "2.0", "id": self._req_id, "method": method, "params": params}
            self._proc.stdin.write(json.dumps(payload) + "\n")
            self._proc.stdin.flush()
            for line in self._proc.stdout:
                line = line.strip()
                if not line:
                    continue
                try:
                    msg = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if msg.get("id") == self._req_id:
                    if "error" in msg:
                        raise RuntimeError(f"Terminator MCP error: {msg['error']}")
                    return msg.get("result") or {}
            raise RuntimeError("Terminator MCP process closed stdout")

    def tool(self, name: str, args: Dict[str, Any]) -> Dict[str, Any]:
        result = self.call("tools/call", {"name": name, "arguments": args})
        if result.get("isError"):
            text = " ".join(
                block.get("text", "") for block in result.get("content", [])
                if isinstance(block, dict)
            )
            raise RuntimeError(text or f"Terminator tool {name} failed")
        return result


def _text_of(result: Dict[str, Any]) -> str:
    return " ".join(
        str(block.get("text", "")) for block in result.get("content", [])
        if isinstance(block, dict)
    )


class TerminatorBackend(ComputerUseBackend):
    """Windows UIA / desktop control via Terminator MCP stdio."""

    def __init__(self, client: Optional[_StdioMCPClient] = None) -> None:
        self._client = client
        self._last_elements: List[UIElement] = []

    def is_available(self) -> bool:
        return terminator_available()

    def capabilities(self) -> Dict[str, Any]:
        return {
            "backend": "TerminatorBackend",
            "platform": "win32",
            "element_source": "uia-tree",
            "input": "terminator-mcp",
            "background_input": False,
            "fullscreen": True,
            "multi_monitor": False,
            "native_value": True,
        }

    def start(self) -> None:
        if self._client is None:
            cmd = terminator_command()
            if not cmd:
                raise RuntimeError("Terminator MCP agent is not installed on this Windows host")
            self._client = _StdioMCPClient(cmd)
        self._client.start()

    def stop(self) -> None:
        if self._client:
            self._client.stop()
            self._client = None

    def _tool(self, name: str, args: Dict[str, Any]) -> Dict[str, Any]:
        if self._client is None:
            self.start()
        assert self._client is not None
        return self._client.tool(name, args)

    def capture(
        self,
        mode: str = "som",
        app: Optional[str] = None,
        monitor: Optional[str] = None,
    ) -> CaptureResult:
        args: Dict[str, Any] = {"mode": mode}
        if app:
            args["app"] = app
        raw = self._tool("capture_screen", args)
        png_b64 = None
        elements: List[UIElement] = []
        for block in raw.get("content", []):
            if not isinstance(block, dict):
                continue
            if block.get("type") == "image":
                png_b64 = block.get("data")
            elif block.get("type") == "text":
                try:
                    parsed = json.loads(block.get("text", "{}"))
                except json.JSONDecodeError:
                    continue
                for idx, el in enumerate(parsed.get("elements", []), start=1):
                    bounds = tuple(el.get("bounds", (0, 0, 0, 0)))
                    elements.append(UIElement(
                        index=int(el.get("index", idx)),
                        role=str(el.get("role", "")),
                        label=str(el.get("name", "")),
                        bounds=bounds,
                        app=str(el.get("app", app or "")),
                    ))
        if elements:
            self._last_elements = elements
        return CaptureResult(
            mode=mode,
            width=int(raw.get("width", 0)),
            height=int(raw.get("height", 0)),
            png_b64=png_b64,
            elements=elements,
            app=app or "",
            png_bytes_len=len(base64.b64decode(png_b64)) if png_b64 else 0,
            capabilities=self.capabilities(),
        )

    def click(self, *, element=None, x=None, y=None, button="left",
              click_count=1, modifiers=None) -> ActionResult:
        if x is None or y is None:
            for el in self._last_elements:
                if el.index == element:
                    x, y = el.center()
                    break
        if x is None or y is None:
            return ActionResult(ok=False, action="click", message="no coordinates")
        self._tool("click", {"x": x, "y": y, "button": button, "click_count": click_count})
        return ActionResult(ok=True, action="click", message=f"terminator click {button}@{x},{y}")

    def drag(self, *, from_element=None, to_element=None, from_xy=None, to_xy=None,
             button="left", modifiers=None) -> ActionResult:
        if not from_xy or not to_xy:
            return ActionResult(ok=False, action="drag", message="coordinates required")
        self._tool("drag", {"from_x": from_xy[0], "from_y": from_xy[1],
                            "to_x": to_xy[0], "to_y": to_xy[1], "button": button})
        return ActionResult(ok=True, action="drag")

    def scroll(self, *, direction, amount=3, element=None, x=None, y=None,
               modifiers=None) -> ActionResult:
        self._tool("scroll", {"direction": direction, "amount": amount,
                              "x": x, "y": y})
        return ActionResult(ok=True, action="scroll", message=f"terminator scroll {direction}")

    def type_text(self, text: str, element: Optional[int] = None) -> ActionResult:
        self._tool("type_text", {"text": text})
        return ActionResult(ok=True, action="type")

    def key(self, keys: str) -> ActionResult:
        self._tool("press_key", {"keys": keys})
        return ActionResult(ok=True, action="key", message=f"terminator key {keys}")

    def list_apps(self) -> List[Dict[str, Any]]:
        raw = self._tool("list_windows", {})
        try:
            data = json.loads(_text_of(raw) or "[]")
            return data if isinstance(data, list) else []
        except json.JSONDecodeError:
            return []

    def focus_app(self, app: str, raise_window: bool = False) -> ActionResult:
        self._tool("focus_window", {"app": app, "raise_window": raise_window})
        return ActionResult(ok=True, action="focus_app", message=f"focused {app}")

    def set_value(self, value: str, element: Optional[int] = None) -> ActionResult:
        self._tool("set_value", {"value": value, "element": element})
        return ActionResult(ok=True, action="set_value")
