"""Unit tests for the desktop browser surface plumbing (no real browser)."""

import json
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tools import browser_surface as bs  # noqa: E402


class TestSurfaceMode:
    def test_flag_reads_env(self, monkeypatch):
        monkeypatch.delenv(bs.SURFACE_ENV, raising=False)
        assert bs.surface_mode_active() is False

        for value in ("desktop", "1", "TRUE", "on"):
            monkeypatch.setenv(bs.SURFACE_ENV, value)
            assert bs.surface_mode_active() is True

        monkeypatch.setenv(bs.SURFACE_ENV, "0")
        assert bs.surface_mode_active() is False

    def test_browser_tool_routes_to_the_surface_session(self, monkeypatch):
        from tools import browser_tool

        monkeypatch.delenv(bs.SURFACE_ENV, raising=False)
        assert browser_tool._surface_task_id("task-1") == "task-1"

        monkeypatch.setenv(bs.SURFACE_ENV, "desktop")
        assert browser_tool._surface_task_id("task-1") == bs.SURFACE_SESSION
        # The lookup that every non-nav browser tool goes through must agree.
        assert browser_tool._last_session_key("task-1") == bs.SURFACE_SESSION


class TestPrepareSurfaceForTool:
    """The desktop shell pre-activates the surface before a browser tool runs.

    Without this, `tool.start` opens the Workbench tab, but the panel's
    `browser.surface` RPC races the tool body: the first navigation can land
    in a headless browser the user never sees.
    """

    def test_ignores_non_browser_tools(self, monkeypatch):
        monkeypatch.setenv("ALICE_DESKTOP_SHELL", "1")
        monkeypatch.delenv(bs.SURFACE_ENV, raising=False)
        calls = []
        monkeypatch.setattr(bs, "ensure_surface", lambda *a, **k: calls.append("ensure") or {"success": True})

        assert bs.prepare_surface_for_tool("terminal") is False
        assert calls == []

    def test_ignores_non_desktop_shells(self, monkeypatch):
        monkeypatch.delenv("ALICE_DESKTOP_SHELL", raising=False)
        monkeypatch.delenv(bs.SURFACE_ENV, raising=False)
        calls = []
        monkeypatch.setattr(bs, "ensure_surface", lambda *a, **k: calls.append("ensure") or {"success": True})

        assert bs.prepare_surface_for_tool("browser_navigate") is False
        assert calls == []

    def test_wails_desktop_marker_activates_the_surface(self, monkeypatch):
        # Wails sets ALICE_DESKTOP=1 (python_manager.go), not the Electron-only
        # ALICE_DESKTOP_SHELL marker.
        monkeypatch.delenv("ALICE_DESKTOP_SHELL", raising=False)
        monkeypatch.setenv("ALICE_DESKTOP", "1")
        monkeypatch.delenv(bs.SURFACE_ENV, raising=False)
        calls = []
        monkeypatch.setattr(bs, "ensure_surface", lambda *a, **k: calls.append("ensure") or {"success": True})

        assert bs.prepare_surface_for_tool("browser_navigate") is True
        assert calls == ["ensure"]

    def test_activates_before_a_browser_tool(self, monkeypatch):
        monkeypatch.setenv("ALICE_DESKTOP_SHELL", "1")
        monkeypatch.delenv(bs.SURFACE_ENV, raising=False)
        calls = []

        def fake_ensure(*args, **kwargs):
            calls.append("ensure")
            return {"success": True}

        monkeypatch.setattr(bs, "ensure_surface", fake_ensure)

        assert bs.prepare_surface_for_tool("browser_navigate") is True
        assert calls == ["ensure"]

    def test_does_not_reopen_an_active_surface(self, monkeypatch):
        monkeypatch.setenv("ALICE_DESKTOP_SHELL", "1")
        monkeypatch.setenv(bs.SURFACE_ENV, "desktop")
        calls = []
        monkeypatch.setattr(bs, "_surface_is_healthy", lambda: True)
        monkeypatch.setattr(bs, "ensure_surface", lambda *a, **k: calls.append("ensure") or {"success": True})

        assert bs.prepare_surface_for_tool("browser_click") is True
        assert calls == []


class TestSurfaceRestartHardening:
    def test_ensure_surface_reuses_a_healthy_surface_without_navigating(self, monkeypatch):
        monkeypatch.setenv(bs.SURFACE_ENV, "desktop")
        monkeypatch.setattr(bs, "_surface_is_healthy", lambda: True)
        calls = []
        monkeypatch.setattr(bs, "_run", lambda *a, **k: calls.append(a) or {"success": True})
        bs._surface_state.update(
            {
                "session": bs.SURFACE_SESSION,
                "stream_port": 4321,
                "stream_ws": "ws://127.0.0.1:4321",
                "cdp_url": "ws://127.0.0.1:9222/devtools/browser/x",
                "started_at": 1.0,
            }
        )

        result = bs.ensure_surface()

        assert result["success"] is True
        assert result["stream_port"] == 4321
        assert not any(call and call[0] == "open" for call in calls)

    def test_ensure_surface_applies_the_pane_viewport_with_two_arguments(self, monkeypatch):
        monkeypatch.delenv(bs.SURFACE_ENV, raising=False)
        calls = []

        def fake_run(command, args=None, timeout=None):
            calls.append((command, list(args or [])))

            if command == "open":
                return {"success": True}
            if command == "stream":
                return {"success": True, "data": {"enabled": True, "port": 4321, "viewportWidth": 1280, "viewportHeight": 800}}
            if command == "get":
                return {"success": True, "data": {"cdpUrl": "ws://127.0.0.1:9222/devtools/browser/x"}}

            return {"success": True}

        monkeypatch.setattr(bs, "_run", fake_run)
        monkeypatch.setattr(bs, "_open_with_retry", lambda *a, **k: {"success": True})
        monkeypatch.setattr(bs, "_ensure_webauthn", lambda: None)
        monkeypatch.setattr(bs, "_cdp_send", lambda *a, **k: None)
        monkeypatch.setattr(bs, "_cdp_call", lambda *a, **k: {})
        bs._surface_state.update({"stream_port": 0, "stream_ws": "", "cdp_url": "", "started_at": 0.0})

        result = bs.ensure_surface({"width": 900, "height": 700})

        assert result["success"] is True
        assert ("set", ["viewport", "900", "700"]) in calls
        assert bs.surface_mode_active() is True

    def test_open_with_retry_retries_a_daemon_start_failure(self, monkeypatch):
        responses = [
            {"success": False, "error": "Daemon process exited during startup with no error output."},
            {"success": True, "data": {}},
            {"success": True, "data": {"url": "about:blank"}},
        ]
        calls = []
        resets = []
        monkeypatch.setattr(bs, "_run", lambda *a, **k: calls.append(a) or responses.pop(0))
        monkeypatch.setattr(bs, "_reset_surface_daemon", lambda: resets.append("reset"))
        monkeypatch.setattr(bs.time, "sleep", lambda *_: None)

        result = bs._open_with_retry("about:blank")

        assert result["success"] is True
        assert len(calls) == 3
        assert resets == ["reset"]

    def test_surface_session_is_profile_scoped(self, monkeypatch):
        monkeypatch.setenv("ALICE_HOME", "/tmp/alice-profile-a")
        first = bs._surface_session_name()
        monkeypatch.setenv("ALICE_HOME", "/tmp/alice-profile-b")
        second = bs._surface_session_name()

        assert first.startswith("desktop-surface-")
        assert first != second

    def test_close_surface_closes_only_its_own_session(self, monkeypatch):
        monkeypatch.setenv(bs.SURFACE_ENV, "desktop")
        monkeypatch.setattr(bs, "_close_cdp_locked", lambda: None)
        calls = []
        monkeypatch.setattr(
            bs,
            "_run",
            lambda command, args=None, timeout=None: calls.append((command, list(args or []))) or {"success": True},
        )

        bs.close_surface()

        assert ("close", []) in calls
        assert not any(args == ["--all"] for _, args in calls)


class TestSurfaceFailureGuard:
    def test_browser_tool_fails_fast_instead_of_going_headless(self, monkeypatch):
        from tools import browser_tool

        monkeypatch.setattr(bs, "_surface_failure", "Daemon process exited during startup")

        result = browser_tool._run_browser_command("task-1", "open", ["https://example.com"])

        assert result["success"] is False
        assert "could not start" in result["error"]
        assert "Retry" in result["error"]

    def test_successful_surface_clears_the_failure_reason(self, monkeypatch):
        monkeypatch.setenv(bs.SURFACE_ENV, "desktop")
        monkeypatch.setattr(bs, "_surface_is_healthy", lambda: True)
        bs._surface_failure = "old failure"

        result = bs.ensure_surface()

        assert result["success"] is True
        assert bs.surface_failure_reason() == ""


class TestSurfaceLifecycle:
    def test_ensure_surface_is_idempotent_and_publishes_coordinates(self, monkeypatch):
        calls = []

        def fake_run(command, args=None, timeout=None):
            calls.append((command, tuple(args or ())))
            if command == "open":
                return {"success": True, "data": {"url": "about:blank"}}
            if command == "stream":
                return {"success": True, "data": {"enabled": True, "port": 4321}}
            if command == "get":
                return {"success": True, "data": {"cdpUrl": "ws://127.0.0.1:9/devtools/browser/x"}}
            if command == "set":
                return {"success": True, "data": {}}
            return {"success": True, "data": {}}

        monkeypatch.setattr(bs, "_run", fake_run)
        monkeypatch.delenv(bs.SURFACE_ENV, raising=False)
        monkeypatch.delenv("BROWSER_CDP_URL", raising=False)

        first = bs.ensure_surface({"width": 1000, "height": 700})
        second = bs.ensure_surface()

        assert first["success"] and second["success"]
        assert first["stream_port"] == 4321
        assert first["viewport"] == {"width": 1000, "height": 700}
        assert second["stream_port"] == 4321
        # The second call reuses the healthy surface: one open, not two.
        assert [c[0] for c in calls].count("open") == 1
        assert ("set", ("viewport", "1000", "700")) in calls
        # The surface must NOT flip the tool layer into --cdp one-shot mode.
        assert "BROWSER_CDP_URL" not in os.environ

    def test_close_clears_mode_and_state(self, monkeypatch):
        calls = []
        monkeypatch.setattr(bs, "_run", lambda command, args=None, timeout=None: calls.append(command) or {"success": True})
        monkeypatch.setenv(bs.SURFACE_ENV, "desktop")
        bs._surface_state.update({"stream_port": 4321, "stream_ws": "ws://x"})

        result = bs.close_surface()

        assert result == {"success": True, "active": False}
        assert bs.surface_mode_active() is False
        assert bs._surface_state["stream_port"] == 0
        assert "stream" in calls and "close" in calls

    def test_ensure_surface_reports_open_failure(self, monkeypatch):
        monkeypatch.setattr(bs, "_run", lambda *a, **k: {"success": False, "error": "no chromium"})
        monkeypatch.delenv(bs.SURFACE_ENV, raising=False)

        result = bs.ensure_surface()

        assert result["success"] is False
        assert "no chromium" in result["error"]


class TestSurfaceInput:
    def test_rejects_unknown_or_missing_kind(self):
        assert bs.surface_input({"kind": "teleport"})["success"] is False
        assert bs.surface_input({})["success"] is False
        assert bs.surface_input("nope")["success"] is False

    def test_empty_text_is_a_noop(self):
        assert bs.surface_input({"kind": "text", "text": ""}) == {"success": True, "noop": True}

    def test_click_and_text_reach_cdp(self, monkeypatch):
        sent = []
        monkeypatch.setattr(bs, "_cdp_send", lambda method, params: sent.append((method, params)))

        assert bs.surface_input({"kind": "click", "x": 10, "y": 20})["success"] is True
        assert bs.surface_input({"kind": "text", "text": "hola"})["success"] is True
        assert bs.surface_input({"kind": "key", "key": "Enter"})["success"] is True
        assert bs.surface_input({"kind": "wheel", "x": 1, "y": 2, "dy": 120})["success"] is True

        methods = [m for m, _ in sent]
        assert methods.count("Input.dispatchMouseEvent") >= 2  # press + release
        assert "Input.insertText" in methods
        assert methods.count("Input.dispatchKeyEvent") == 2  # keyDown + keyUp
        assert any(p.get("deltaY") == 120 for m, p in sent if m == "Input.dispatchMouseEvent")

    def test_cdp_errors_are_reported_not_raised(self, monkeypatch):
        def boom(method, params):
            raise RuntimeError("target closed")

        monkeypatch.setattr(bs, "_cdp_send", boom)

        result = bs.surface_input({"kind": "click", "x": 1, "y": 1})

        assert result["success"] is False
        assert "target closed" in result["error"]


class TestSurfaceAct:
    def test_known_actions_map_to_cli_commands(self, monkeypatch):
        calls = []
        monkeypatch.setattr(
            bs, "_run", lambda command, args=None, timeout=None: calls.append((command, tuple(args or ()))) or {"success": True}
        )

        assert bs.surface_act("back")["success"] is True
        assert bs.surface_act("navigate", url="https://example.com")["success"] is True
        assert bs.surface_act("tab_new")["success"] is True
        assert bs.surface_act("tab_close", target="t2")["success"] is True

        assert ("back", ()) in calls
        assert ("open", ("https://example.com",)) in calls
        assert ("tab", ("new", "about:blank")) in calls
        assert ("tab", ("close", "t2")) in calls

    def test_unknown_action_is_an_error(self):
        result = bs.surface_act("self-destruct")

        assert result["success"] is False
        assert "unknown action" in result["error"]

    def test_find_and_inspect_actions(self, monkeypatch):
        monkeypatch.setattr(
            bs,
            "_find_in_page",
            lambda query, backwards=False: {"found": True, "count": 2},
        )
        assert bs.surface_act("find", query="needle") == {
            "success": True,
            "data": {"found": True, "count": 2},
        }

        monkeypatch.setattr(
            bs,
            "_inspect_at",
            lambda x, y: {"selector": "#main", "tag": "div", "text": "hello"},
        )
        assert bs.surface_act("inspect", x=10, y=20) == {
            "success": True,
            "data": {"selector": "#main", "tag": "div", "text": "hello"},
        }

    def test_hard_reload_uses_page_reload_with_cache_bypass(self, monkeypatch):
        sent = []
        monkeypatch.setattr(bs, "_cdp_send", lambda method, params: sent.append((method, params)))

        assert bs.surface_act("hard_reload")["success"] is True
        assert sent == [("Page.reload", {"ignoreCache": True})]

    def test_viewport_action_validates_and_clamps(self, monkeypatch):
        runs = []
        monkeypatch.setattr(
            bs,
            "_run",
            lambda command, args=None, timeout=None: runs.append((command, tuple(args or ())))
            or {"success": True},
        )
        bs._surface_state["viewport"] = {"width": 0, "height": 0}

        result = bs.surface_act("viewport", width=10, height=99_999)

        assert result["success"] is True
        assert runs == [("set", ("viewport", "200", "4096"))]
        assert bs._surface_state["viewport"] == {"width": 200, "height": 4096}


class TestCdpTargetSelection:
    def test_prefers_the_active_page_over_chromium_newtab(self, monkeypatch):
        """Chromium keeps a chrome://newtab page around; input must not go there."""
        pages = [
            {"targetId": "A", "type": "page", "url": "chrome://newtab/"},
            {"targetId": "B", "type": "page", "url": "http://127.0.0.1:18765/index.html"},
        ]
        attached = []

        class FakeSocket:
            def send(self, payload):
                msg = json.loads(payload)
                if msg["method"] == "Target.getTargets":
                    self.reply = {"id": msg["id"], "result": {"targetInfos": pages}}
                elif msg["method"] == "Target.attachToTarget":
                    attached.append(msg["params"]["targetId"])
                    self.reply = {"id": msg["id"], "result": {"sessionId": "S1"}}

            def recv(self, timeout=None):
                return json.dumps(self.reply)

            def close(self):
                pass

        monkeypatch.setattr(
            bs, "_ws_connect", lambda url, **kw: FakeSocket(), raising=False
        )
        # _cdp_connect_locked imports the connector locally.
        import websockets.sync.client as sync_client

        monkeypatch.setattr(sync_client, "connect", lambda url, **kw: FakeSocket())
        monkeypatch.setattr(bs, "_active_page_url", lambda: "http://127.0.0.1:18765/index.html")
        bs._cdp_conn.update({"url": "", "ws": None, "next_id": 0, "session_id": ""})

        ws, session = bs._cdp_connect_locked("ws://127.0.0.1:1/devtools/browser/x")

        assert session == "S1"
        assert attached == ["B"]
        bs._close_cdp_locked()


class TestBrowserProfile:
    def test_dialogs_returns_the_pending_dialog(self, monkeypatch):
        monkeypatch.setattr(bs, "_pump_cdp_events", lambda: None)
        bs._surface_state["dialog"] = {"type": "confirm", "message": "Sure?"}

        result = bs.surface_act("dialogs")

        assert result == {"success": True, "data": {"dialog": {"type": "confirm", "message": "Sure?"}}}
        bs._surface_state["dialog"] = None

    def test_dialog_accepts_with_prompt(self, monkeypatch):
        calls = []
        monkeypatch.setattr(bs, "_cdp_call", lambda method, params: calls.append((method, params)) or {})
        bs._surface_state["dialog"] = {"type": "prompt", "message": "Name?"}

        assert bs.surface_act("dialog", accept=True, prompt="Alice")["success"] is True
        assert calls == [("Page.handleJavaScriptDialog", {"accept": True, "promptText": "Alice"})]
        assert bs._surface_state["dialog"] is None

    def test_permissions_grant_and_reset(self, monkeypatch):
        calls = []
        monkeypatch.setattr(bs, "_cdp_call", lambda method, params: calls.append((method, params)) or {})

        granted = bs.surface_act("permissions", origin="https://example.com", permissions=["geolocation"])
        reset = bs.surface_act("permissions_reset")

        assert granted["success"] and reset["success"]
        assert calls[0] == (
            "Browser.grantPermissions",
            {"origin": "https://example.com", "permissions": ["geolocation"]},
        )
        assert calls[1][0] == "Browser.resetPermissions"
        assert bs._surface_state["permissions"] == {}

    def test_cookies_get_clear_and_import(self, monkeypatch):
        monkeypatch.setattr(bs, "_cookies_for_url", lambda url: [{"name": "a", "value": "1"}])
        monkeypatch.setattr(bs, "_clear_cookies_for_url", lambda url: 1)
        monkeypatch.setattr(bs, "_set_cookies", lambda cookies: len(cookies))

        assert bs.surface_act("cookies", url="https://example.com")["data"]["cookies"][0]["name"] == "a"
        assert bs.surface_act("cookies_clear", url="https://example.com")["data"]["removed"] == 1
        assert bs.surface_act("cookies_import", cookies=[{"name": "a", "value": "1"}])["data"]["imported"] == 1

    def test_credentials_use_agent_browser_set(self, monkeypatch):
        runs = []
        monkeypatch.setattr(
            bs,
            "_run",
            lambda command, args=None, timeout=None: runs.append((command, tuple(args or ())))
            or {"success": True},
        )

        assert bs.surface_act("credentials", username="alice", password="secret")["success"] is True
        assert runs == [("set", ("credentials", "alice", "secret"))]

    def test_webauthn_status_adds_a_virtual_authenticator(self, monkeypatch):
        calls = []

        def fake_cdp(method, params):
            calls.append((method, params))
            if method == "WebAuthn.addVirtualAuthenticator":
                return {"authenticatorId": "auth-1"}
            if method == "WebAuthn.getCredentials":
                return {
                    "credentials": [
                        {
                            "credentialId": "cred-1",
                            "isResidentCredential": True,
                            "privateKey": "private",
                            "rpId": "example.com",
                            "signCount": 2,
                            "userHandle": "user",
                        }
                    ]
                }
            return {}

        monkeypatch.setattr(bs, "_cdp_call", fake_cdp)
        monkeypatch.setattr(bs, "_load_webauthn_credentials", lambda: [])
        monkeypatch.setattr(bs, "_save_webauthn_credentials", lambda credentials: None)
        bs._surface_state["webauthn_authenticator"] = ""
        bs._surface_state["webauthn_credentials"] = []

        result = bs.surface_act("webauthn_status")

        assert result["success"] is True
        assert result["data"]["count"] == 1
        assert result["data"]["credentials"][0]["rpId"] == "example.com"
        assert ("WebAuthn.enable", {"enableUI": False}) in calls
        assert any(method == "WebAuthn.addVirtualAuthenticator" for method, _ in calls)
        bs._surface_state["webauthn_authenticator"] = ""
        bs._surface_state["webauthn_credentials"] = []

    def test_webauthn_credentials_persist_with_0600(self, tmp_path, monkeypatch):
        store = tmp_path / "webauthn.json"
        monkeypatch.setattr(bs, "_webauthn_store_path", lambda: store)
        credentials = [
            {
                "credentialId": "cred-1",
                "isResidentCredential": True,
                "privateKey": "private",
                "rpId": "example.com",
                "signCount": 2,
                "userHandle": "user",
            }
        ]

        bs._save_webauthn_credentials(credentials)

        assert bs._load_webauthn_credentials() == credentials
        assert oct(store.stat().st_mode & 0o777) == oct(0o600)

    def test_extensions_are_stored(self):
        result = bs.surface_act("extensions_set", paths=["/tmp/ext-a", "/tmp/ext-b"])

        assert result["success"] is True
        assert bs.surface_act("extensions")["data"]["extensions"] == ["/tmp/ext-a", "/tmp/ext-b"]
        bs._surface_state["extensions"] = []

    def test_extensions_restart_rebuilds_the_surface(self, monkeypatch):
        calls = []
        monkeypatch.setattr(bs, "close_surface", lambda: calls.append("close") or {"success": True})
        monkeypatch.setattr(bs, "ensure_surface", lambda: calls.append("ensure") or {"success": True})
        bs._surface_state["extensions"] = ["/tmp/ext-a"]

        result = bs.surface_act("extensions_restart")

        assert result == {"success": True}
        assert calls == ["close", "ensure"]
        bs._surface_state["extensions"] = []


class TestFindAndInspect:
    def test_find_in_page_returns_count(self, monkeypatch):
        monkeypatch.setattr(bs, "_evaluate", lambda expression: {"found": True, "count": 3})

        assert bs._find_in_page("needle") == {"found": True, "count": 3}

    def test_empty_find_is_a_noop(self):
        assert bs._find_in_page("  ") == {"found": False, "count": 0}

    def test_inspect_reads_the_element_under_the_point(self, monkeypatch):
        monkeypatch.setattr(
            bs,
            "_evaluate",
            lambda expression: {"selector": "#main", "tag": "div", "text": "hello"},
        )

        assert bs._inspect_at(10, 20) == {
            "selector": "#main",
            "tag": "div",
            "text": "hello",
        }


class TestHardening:
    def test_coordinates_and_wheel_are_clamped(self, monkeypatch):
        sent = []
        monkeypatch.setattr(bs, "_cdp_send", lambda method, params: sent.append((method, params)))

        assert bs.surface_input({"kind": "click", "x": -500, "y": 10_000_000})["success"]
        assert bs.surface_input({"kind": "wheel", "x": 5, "y": 5, "dx": 1e9, "dy": -1e9})["success"]

        click = [p for m, p in sent if m == "Input.dispatchMouseEvent" and p.get("type") == "mousePressed"][0]
        assert click["x"] == 0
        assert click["y"] == bs._MAX_COORD
        wheel = [p for m, p in sent if p.get("type") == "mouseWheel"][0]
        assert wheel["deltaX"] == bs._MAX_WHEEL
        assert wheel["deltaY"] == -bs._MAX_WHEEL

    def test_oversized_text_is_rejected(self, monkeypatch):
        called = []
        monkeypatch.setattr(bs, "_cdp_send", lambda *a: called.append(a))

        result = bs.surface_input({"kind": "text", "text": "x" * (bs._MAX_TEXT + 1)})

        assert result["success"] is False
        assert "too long" in result["error"]
        assert called == []

    def test_resize_is_clamped_to_sane_viewports(self, monkeypatch):
        runs = []
        monkeypatch.setattr(bs, "_run", lambda command, args=None, timeout=None: runs.append(args) or {"success": True})

        bs.surface_input({"kind": "resize", "width": 10, "height": 99_999})

        assert runs and runs[0] == ["viewport", "200", "4096"]

    @pytest.mark.parametrize("url", ["javascript:alert(1)", "data:text/html,<h1>x", "ftp://example.com", ""])
    def test_navigate_rejects_dangerous_schemes(self, url):
        result = bs.surface_act("navigate", url=url)

        assert result["success"] is False
        assert "URL" in result["error"] or "scheme" in result["error"]

    def test_navigate_rejects_secrets_in_urls(self):
        result = bs.surface_act(
            "navigate", url="https://example.com/?key=sk-ant-api03-abcdefghijklmnopqrstuv"
        )

        assert result["success"] is False
        assert "Secrets" in result["error"]

    @pytest.mark.parametrize(
        "url", ["https://example.com/x", "http://127.0.0.1:8000/", "about:blank", "file:///tmp/x.html"]
    )
    def test_navigate_allows_normal_urls(self, monkeypatch, url):
        runs = []
        monkeypatch.setattr(bs, "_run", lambda command, args=None, timeout=None: runs.append((command, args)) or {"success": True})

        assert bs.surface_act("navigate", url=url)["success"] is True
        assert runs[0][0] == "open"


class TestSurfaceSessionIsNeverReaped:
    def test_cleanup_skips_the_surface_while_the_panel_owns_it(self, monkeypatch):
        from tools import browser_tool

        now = 1_000.0
        monkeypatch.setattr(browser_tool.time, "time", lambda: now)
        monkeypatch.setattr(browser_tool, "BROWSER_SESSION_INACTIVITY_TIMEOUT", 60)
        monkeypatch.setenv(bs.SURFACE_ENV, "desktop")

        called: list[str] = []
        monkeypatch.setattr(browser_tool, "cleanup_browser", lambda task_id: called.append(task_id))

        stale = now - 600  # long past the inactivity timeout

        with browser_tool._cleanup_lock:
            browser_tool._session_last_activity.clear()
            browser_tool._session_last_activity[bs.SURFACE_SESSION] = stale
            browser_tool._session_last_activity["task-1"] = stale

        try:
            browser_tool._cleanup_inactive_browser_sessions()
        finally:
            with browser_tool._cleanup_lock:
                browser_tool._session_last_activity.clear()

        # The panel's browser stays; the stale agent task is still reaped.
        assert called == ["task-1"]


class TestCdpEndpointRefresh:
    def test_stale_endpoint_is_refreshed_and_the_event_retried(self, monkeypatch):
        """ECONNREFUSED on the recorded port must not be the final answer.

        The browser's devtools port changes when the surface is rebuilt; the
        stream reconnects on its own, so the panel kept painting while every
        click died on a closed socket.
        """
        attempts = []
        refreshed = []

        class FakeWs:
            def __init__(self):
                self.sent = []

            def send(self, payload):
                msg = json.loads(payload)
                self.sent.append(msg)

            def recv(self, timeout=None):
                last = self.sent[-1]

                return json.dumps({"id": last["id"], "result": {}})

        fake_ws = FakeWs()

        def fake_connect(cdp_url):
            attempts.append(cdp_url)

            if len(attempts) == 1:
                raise ConnectionRefusedError(111, "Connection refused")

            return (fake_ws, "S1")

        monkeypatch.setattr(bs, "_cdp_connect_locked", fake_connect)
        monkeypatch.setattr(bs, "_cdp_conn", {"url": "ws://old", "ws": fake_ws, "next_id": 0, "session_id": "S1"})

        def fake_refresh():
            refreshed.append(True)

            return "ws://new/devtools/browser/y"

        monkeypatch.setattr(bs, "_refresh_cdp_url", fake_refresh)
        bs._surface_state["cdp_url"] = "ws://old/devtools/browser/x"

        try:
            bs._cdp_send("Input.dispatchMouseEvent", {"type": "mousePressed", "x": 1, "y": 1})
        finally:
            bs._surface_state["cdp_url"] = ""

        assert refreshed, "the endpoint should be re-read after a refused connection"
        assert attempts == ["ws://old/devtools/browser/x", "ws://new/devtools/browser/y"]
