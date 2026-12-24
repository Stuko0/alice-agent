"""End-to-end: the desktop surface is one visible browser the agent drives.

Starts the real ``agent-browser`` Chromium, routes tool calls to it through the
surface session, forwards a click + keystrokes over CDP, and reads the page back
through the authenticated screencast WebSocket the Wails panel uses.

Skipped when the ``agent-browser`` CLI is not installed.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT))

PAGE = """<!doctype html>
<html><head><title>Surface E2E</title></head>
<body>
  <h1 id="title">Surface E2E</h1>
  <form action="/submitted" method="get">
    <label for="email">Email</label>
    <input id="email" name="email" type="email">
    <button id="go" type="submit">Send</button>
  </form>
</body></html>"""


def _cli_available() -> bool:
    try:
        from tools.browser_tool import _find_agent_browser

        _find_agent_browser()
        return True
    except Exception:
        return False


pytestmark = [
    pytest.mark.skipif(not _cli_available(), reason="agent-browser CLI not installed"),
    pytest.mark.skipif(
        sys.platform == "linux"
        and not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))
        and os.environ.get("ALICE_E2E_BROWSER_SURFACE") != "1",
        reason="needs a headed Chromium surface; set ALICE_E2E_BROWSER_SURFACE=1 to force on headless",
    ),
]


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        body = PAGE.encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


@pytest.fixture
def site():
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}/"
    finally:
        server.shutdown()
        server.server_close()


@pytest.fixture
def surface(tmp_path, monkeypatch):
    monkeypatch.setenv("ALICE_HOME", str(tmp_path))
    monkeypatch.delenv("BROWSER_CDP_URL", raising=False)
    monkeypatch.delenv("ALICE_BROWSER_SURFACE", raising=False)

    import tools.browser_surface as bs

    # Each E2E file runs in its own process; a unique session keeps concurrent
    # files from sharing (and closing) the same agent-browser daemon.
    monkeypatch.setattr(bs, "SURFACE_SESSION", f"surface-e2e-{uuid.uuid4().hex[:8]}")

    info = bs.ensure_surface({"width": 1024, "height": 768})
    assert info["success"], info
    try:
        yield info
    finally:
        bs.close_surface()


def _js(expr: str):
    import model_tools

    out = model_tools.handle_function_call(
        "browser_console", {"expression": expr}, task_id="unrelated-task"
    )
    return json.loads(out).get("result")


def test_surface_is_the_browser_the_agent_drives(site, surface, tmp_path):
    import model_tools
    from tools.browser_surface import surface_input

    start = time.time()

    nav = json.loads(
        model_tools.handle_function_call(
            "browser_navigate", {"url": site}, task_id="a-completely-different-task"
        )
    )
    assert nav.get("success"), nav
    assert nav.get("title") == "Surface E2E"

    # Same browser, same page, despite the unrelated task_id: the surface owns
    # every browser tool while it is attached.
    assert _js("location.href") == site
    assert "Surface E2E" in (_js("document.querySelector('h1').textContent") or "")

    # Input goes over CDP and lands on the page.
    box = _js(
        "(() => { const r = document.getElementById('email').getBoundingClientRect();"
        " return {x: r.x + r.width / 2, y: r.y + r.height / 2}; })()"
    )
    assert surface_input({"kind": "click", "x": box["x"], "y": box["y"]})["success"]
    focus_deadline = time.time() + 3
    while time.time() < focus_deadline and _js("document.activeElement && document.activeElement.id") != "email":
        time.sleep(0.1)
    assert _js("document.activeElement && document.activeElement.id") == "email"
    assert surface_input({"kind": "text", "text": "e2e@example.com"})["success"]
    assert _js("document.getElementById('email').value") == "e2e@example.com"

    assert surface_input({"kind": "key", "key": "Enter"})["success"]
    deadline = time.time() + 5
    while time.time() < deadline and "/submitted" not in (_js("location.href") or ""):
        time.sleep(0.1)
    assert "/submitted?email=e2e%40example.com" in (_js("location.href") or "")

    # Phase 2 tools, against the same live surface.
    shot_path = tmp_path / "shot.png"
    shot = json.loads(
        model_tools.handle_function_call(
            "browser_screenshot", {"path": str(shot_path)}, task_id="unrelated-task"
        )
    )
    assert shot["success"] and Path(shot["path"]).exists(), shot
    assert shot["bytes"] > 0

    net = json.loads(
        model_tools.handle_function_call(
            "browser_network", {"action": "requests"}, task_id="unrelated-task"
        )
    )
    assert net["success"] and net["count"] >= 1, net
    assert any(r.get("status") == 200 for r in net["requests"]), net

    tabs = json.loads(
        model_tools.handle_function_call(
            "browser_tabs", {"action": "list"}, task_id="unrelated-task"
        )
    )
    assert tabs["success"] and tabs["tabs"], tabs
    assert str(tabs["tabs"][0].get("url", "")).startswith("http://127.0.0.1"), tabs

    batch = json.loads(
        model_tools.handle_function_call(
            "browser_batch", {"commands": ["get title", "get url"]}, task_id="unrelated-task"
        )
    )
    assert batch["success"] and len(batch["results"]) == 2, batch

    found = json.loads(
        model_tools.handle_function_call(
            "browser_act",
            {"action": "find", "locator": "text", "value": "Send"},
            task_id="unrelated-task",
        )
    )
    assert found["success"], found

    # The screencast the desktop panel consumes is live.
    from alice_cli import web_server

    server_thread = threading.Thread(
        target=lambda: web_server.start_server(host="127.0.0.1", port=0, open_browser=False),
        daemon=True,
    )
    server_thread.start()
    for _ in range(100):
        if getattr(web_server.app.state, "bound_port", 0):
            break
        time.sleep(0.1)
    stream_url = web_server.browser_stream_url()
    assert stream_url.startswith("ws://127.0.0.1:"), stream_url
    assert "/api/browser/stream?token=" in stream_url

    async def read_stream():
        import websockets

        seen = {"frame": 0, "status": 0, "tabs": 0}
        async with websockets.connect(stream_url, max_size=None, open_timeout=10) as ws:
            deadline = time.time() + 10
            while time.time() < deadline:
                try:
                    raw = await asyncio.wait_for(ws.recv(), timeout=2)
                except asyncio.TimeoutError:
                    continue
                if isinstance(raw, (bytes, bytearray)):
                    seen["frame"] += 1
                else:
                    kind = json.loads(raw).get("type")
                    if kind in seen:
                        seen[kind] += 1
                if seen["frame"] and seen["tabs"]:
                    break
        return seen

    seen = asyncio.run(read_stream())
    assert seen["frame"] >= 1, seen
    assert seen["tabs"] >= 1, seen

    # The whole attach + navigate + type + stream cycle stays interactive.
    assert time.time() - start < 120


def test_desktop_pre_activates_the_surface_before_the_first_browser_tool(site, tmp_path, monkeypatch):
    """The first browser tool must land on the page the panel is about to show.

    The desktop UI opens the Browser tab from `tool.start`, but that round trip
    races the tool body. `prepare_surface_for_tool` (called by the gateway's
    tool-start hook) activates the surface first, so an agent that creates or
    analyses a site never works in an invisible browser.
    """
    monkeypatch.setenv("ALICE_HOME", str(tmp_path))
    monkeypatch.setenv("ALICE_DESKTOP_SHELL", "1")
    monkeypatch.delenv("ALICE_BROWSER_SURFACE", raising=False)
    monkeypatch.delenv("BROWSER_CDP_URL", raising=False)

    import model_tools
    from tools import browser_surface as bs

    try:
        assert bs.surface_mode_active() is False

        assert bs.prepare_surface_for_tool("browser_navigate") is True
        assert bs.surface_mode_active() is True

        nav = json.loads(
            model_tools.handle_function_call(
                "browser_navigate", {"url": site}, task_id="desktop-before-panel"
            )
        )
        assert nav.get("success"), nav
        assert nav.get("title") == "Surface E2E"
        assert bs._evaluate("location.href").get("value") == site
    finally:
        bs.close_surface()
