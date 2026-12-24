"""E2E: HTTP auth and WebAuthn over the real CDP surface.

These tests use the actual agent-browser Chromium, the same CDP connection the
desktop panel drives, and a local HTTP server. They are skipped when the CLI is
not installed.
"""

from __future__ import annotations

import base64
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


AUTH_PAGE = (
    "<html><body><h1>Start</h1><script>"
    'window.result = "pending";'
    'fetch("/protected").then(r => r.text()).then(t => window.result = t)'
    '.catch(e => window.result = "err:" + e);'
    "</script></body></html>"
)

PASSKEY_PAGE = (
    "<html><body><h1>Passkey</h1><script>"
    "window.createPasskey = async () => {"
    "const cred = await navigator.credentials.create({publicKey:{"
    "challenge: Uint8Array.from([1,2,3,4]),"
    "rp:{name:'Alice E2E',id:location.hostname},"
    "user:{id:Uint8Array.from([9]),name:'alice',displayName:'Alice'},"
    "pubKeyCredParams:[{type:'public-key',alg:-7}],"
    "authenticatorSelection:{residentKey:'required',userVerification:'required'},"
    "timeout:15000}});"
    "return btoa(String.fromCharCode(...new Uint8Array(cred.rawId)));"
    "};"
    "</script></body></html>"
)


class _AuthHandler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.path == "/protected":
            expected = "Basic " + base64.b64encode(b"alice:secret").decode()
            if self.headers.get("Authorization") != expected:
                self.send_response(401)
                self.send_header("WWW-Authenticate", 'Basic realm="API"')
                self.end_headers()
                self.wfile.write(b"no")
                return
            body = b'{"ok":true}'
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        body = AUTH_PAGE.encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class _PasskeyHandler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        body = PASSKEY_PAGE.encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def _serve(handler):
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    # WebAuthn rejects IP-address RP IDs; "localhost" is a valid secure
    # context and resolves to the same loopback server.
    return server, f"http://localhost:{server.server_address[1]}/"


@pytest.fixture
def surface(tmp_path, monkeypatch):
    monkeypatch.setenv("ALICE_HOME", str(tmp_path))
    monkeypatch.delenv("BROWSER_CDP_URL", raising=False)
    monkeypatch.delenv("ALICE_BROWSER_SURFACE", raising=False)

    import tools.browser_surface as bs

    monkeypatch.setattr(bs, "SURFACE_SESSION", f"surface-e2e-{uuid.uuid4().hex[:8]}")

    info = bs.ensure_surface({"width": 1024, "height": 768})
    assert info["success"], info
    try:
        yield info
    finally:
        bs.close_surface()


def test_http_auth_challenge_is_answered_over_cdp(surface):
    from tools import browser_surface as bs

    server, url = _serve(_AuthHandler)
    try:
        # Navigation can wait for the 401; fire it without blocking the poller.
        threading.Thread(target=lambda: bs.surface_act("navigate", url=url), daemon=True).start()

        challenge = None
        navigated = False
        deadline = time.time() + 15
        while time.time() < deadline:
            challenge = (bs.surface_act("auth").get("data") or {}).get("auth")
            if challenge:
                break
            if not navigated and time.time() > deadline - 10:
                # Some Chromium builds miss the first fetch() auth challenge
                # while Fetch.enable is still attaching to the new target.
                navigated = True
                threading.Thread(target=lambda: bs.surface_act("navigate", url=url), daemon=True).start()
            time.sleep(0.2)

        assert challenge and challenge.get("source") in ("XHR", "Fetch"), challenge
        answered = bs.surface_act("auth_respond", username="alice", password="secret", choice="provide")
        assert answered["success"], answered

        result = None
        deadline = time.time() + 15
        while time.time() < deadline:
            value = bs._evaluate("window.result")
            candidate = value.get("value")
            if candidate not in (None, "", "pending"):
                result = candidate
                break
            time.sleep(0.25)

        assert json.loads(result) == {"ok": True}, result
    finally:
        server.shutdown()
        server.server_close()


def test_webauthn_virtual_authenticator_registers_and_persists(surface):
    from tools import browser_surface as bs

    server, url = _serve(_PasskeyHandler)
    try:
        nav = bs.surface_act("navigate", url=url)
        assert nav.get("success"), nav

        evaluated = bs._cdp_call(
            "Runtime.evaluate",
            {
                "expression": "createPasskey()",
                "awaitPromise": True,
                "returnByValue": True,
            },
        )
        credential_id = (evaluated.get("result") or {}).get("value")
        if not credential_id and "already pending" in json.dumps(evaluated):
            # Chromium can leave a WebAuthn request pending across targets.
            time.sleep(1)
            evaluated = bs._cdp_call(
                "Runtime.evaluate",
                {
                    "expression": "createPasskey()",
                    "awaitPromise": True,
                    "returnByValue": True,
                },
            )
            credential_id = (evaluated.get("result") or {}).get("value")
        assert credential_id, evaluated

        status = bs.surface_act("webauthn_status")
        assert status["success"], status
        assert status["data"]["count"] >= 1, status
        assert status["data"]["credentials"][0]["rpId"] == "localhost"

        # Restart the surface: the credential is restored from disk.
        bs.close_surface()
        assert bs.ensure_surface({"width": 800, "height": 600})["success"]
        restored = bs.surface_act("webauthn_status")
        assert restored["success"] and restored["data"]["count"] >= 1, restored
    finally:
        server.shutdown()
        server.server_close()


def test_cdp_webauthn_has_no_platform_authenticator_bridge(surface):
    """Only virtual authenticators exist in the CDP WebAuthn domain.

    This is the reproducible boundary behind the plan's remaining note: there
    is no command that hands Chromium's OS-backed authenticator (Touch ID,
    Windows Hello, security keys) to a CDP target, so the panel can only drive
    the persistent virtual authenticator implemented in browser_surface.py.
    """
    from tools import browser_surface as bs

    # The virtual factory works and is the one the surface installs.
    assert bs.surface_act("webauthn_status")["success"]

    with pytest.raises(RuntimeError) as excinfo:
        bs._cdp_call("WebAuthn.addPlatformAuthenticator", {})

    message = str(excinfo.value).lower()
    assert "wasn't found" in message or "not found" in message or "unknown" in message, message

    with pytest.raises(RuntimeError) as excinfo:
        bs._cdp_call("WebAuthn.setPlatformAuthenticator", {})

    message = str(excinfo.value).lower()
    assert "wasn't found" in message or "not found" in message or "unknown" in message, message
