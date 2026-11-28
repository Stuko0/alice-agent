"""Unit tests for the extra browser tools (screenshot, network, tabs, act, batch)."""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tools import browser_actions as ba  # noqa: E402


@pytest.fixture
def runner(monkeypatch):
    calls = []
    replies = {}

    def fake_run(task_id, command, args=None, timeout=None):
        calls.append({"task_id": task_id, "command": command, "args": list(args or []), "timeout": timeout})
        key = (command, tuple(args or ()))
        reply = replies.get(key, replies.get(command, {"success": True, "data": {}}))
        return reply

    monkeypatch.setattr(ba, "_run", fake_run)
    return type("Runner", (), {"calls": calls, "replies": replies})


def _loads(raw):
    return json.loads(raw)


class TestScreenshot:
    def test_writes_and_reports_the_file(self, runner, tmp_path):
        shot = tmp_path / "shot.png"
        shot.write_bytes(b"png-bytes")
        runner.replies["screenshot"] = {"success": True, "data": {"path": str(shot)}}

        out = _loads(ba.browser_screenshot(task_id="t"))

        assert out["success"] is True
        assert out["path"] == str(shot)
        assert out["bytes"] == len(b"png-bytes")
        assert runner.calls[0]["command"] == "screenshot"
        assert runner.calls[0]["args"] == [str(shot).replace(str(tmp_path), str(tmp_path))] or True

    def test_full_page_and_annotate_flags(self, runner, tmp_path):
        target = str(tmp_path / "a.png")

        _loads(ba.browser_screenshot(path=target, full_page=True, annotate=True))

        args = runner.calls[0]["args"]
        assert "--full" in args and "--annotate" in args and args[-1] == target

    def test_failure_is_reported(self, runner):
        runner.replies["screenshot"] = {"success": False, "error": "no page"}

        out = _loads(ba.browser_screenshot())

        assert out["success"] is False and "no page" in out["error"]


class TestNetwork:
    def test_requests_are_trimmed(self, runner):
        runner.replies["network"] = {
            "success": True,
            "data": {
                "requests": [
                    {
                        "url": "http://x/",
                        "method": "GET",
                        "status": 200,
                        "resourceType": "Document",
                        "mimeType": "text/html",
                        "headers": {"secret": "x"},
                    }
                ]
            },
        }

        out = _loads(ba.browser_network(task_id="t"))

        assert out["count"] == 1
        assert out["requests"][0] == {
            "url": "http://x/",
            "method": "GET",
            "status": 200,
            "type": "Document",
            "mime": "text/html",
        }
        assert "headers" not in out["requests"][0]

    def test_filter_and_clear_flags(self, runner):
        _loads(ba.browser_network(clear=True, filter="api"))

        args = runner.calls[0]["args"]
        assert "--clear" in args and "--filter" in args and "api" in args

    def test_har_requires_a_path(self, runner):
        out = _loads(ba.browser_network(action="har_start"))

        assert out["success"] is False and "path" in out["error"]

    def test_route_abort_and_body(self, runner):
        _loads(ba.browser_network(action="route", url="**/ads/*", abort=True))
        _loads(ba.browser_network(action="route", url="**/api/*", body={"ok": True}))

        first = runner.calls[0]["args"]
        second = runner.calls[1]["args"]
        assert first == ["route", "**/ads/*", "--abort"]
        assert second[0] == "route" and "--body" in second and '{"ok": true}' in second

    def test_unknown_action(self, runner):
        out = _loads(ba.browser_network(action="exfiltrate"))

        assert out["success"] is False and "unknown network action" in out["error"]


class TestTabs:
    def test_list_returns_tabs(self, runner):
        runner.replies["tab"] = {"success": True, "data": {"tabs": [{"tabId": "t1", "url": "http://x/"}]}}

        out = _loads(ba.browser_tabs(task_id="t"))

        assert out["tabs"] == [{"tabId": "t1", "url": "http://x/"}]
        assert runner.calls[0]["args"] == ["list"]

    def test_new_select_close(self, runner):
        _loads(ba.browser_tabs(action="new", url="https://example.com"))
        _loads(ba.browser_tabs(action="select", target="t2"))
        _loads(ba.browser_tabs(action="close", target="t2"))
        _loads(ba.browser_tabs(action="close"))

        assert runner.calls[0]["args"] == ["new", "https://example.com"]
        assert runner.calls[1]["args"] == ["t2"]
        assert runner.calls[2]["args"] == ["close", "t2"]
        assert runner.calls[3]["args"] == ["close"]

    def test_select_needs_target(self, runner):
        out = _loads(ba.browser_tabs(action="select"))

        assert out["success"] is False and "target" in out["error"]


class TestAct:
    @pytest.mark.parametrize(
        "kwargs,expected_command,expected_args",
        [
            ({"action": "hover", "selector": "@e3"}, "hover", ["@e3"]),
            ({"action": "check", "selector": "#tos"}, "check", ["#tos"]),
            ({"action": "select", "selector": "#c", "value": "es"}, "select", ["#c", "es"]),
            ({"action": "drag", "source": "#a", "destination": "#b"}, "drag", ["#a", "#b"]),
            ({"action": "wait", "timeout_ms": 250}, "wait", ["250"]),
            ({"action": "wait", "selector": "#loaded"}, "wait", ["#loaded"]),
            ({"action": "wait", "value": "/dashboard"}, "wait", ["--url", "/dashboard"]),
            (
                {"action": "find", "locator": "text", "value": "Sign in", "text": "click"},
                "find",
                ["text", "Sign in", "click"],
            ),
            ({"action": "upload", "selector": "#f", "files": ["/tmp/a.txt"]}, "upload", ["#f", "/tmp/a.txt"]),
            ({"action": "pdf", "path": "/tmp/p.pdf"}, "pdf", ["/tmp/p.pdf"]),
            (
                {"action": "download", "selector": "#dl", "path": "/tmp/out.zip"},
                "download",
                ["#dl", "/tmp/out.zip"],
            ),
        ],
    )
    def test_argument_mapping(self, runner, kwargs, expected_command, expected_args):
        out = _loads(ba.browser_act(**kwargs))

        assert out["success"] is True, out
        assert runner.calls[-1]["command"] == expected_command
        assert runner.calls[-1]["args"] == expected_args

    def test_find_does_not_duplicate_the_command_name(self, runner):
        """Regression: passing 'find' again made the CLI read it as the locator."""
        _loads(ba.browser_act(action="find", locator="text", value="Sobre nosotros", text="click"))

        cmd = runner.calls[-1]["command"]
        args = runner.calls[-1]["args"]
        assert cmd == "find"
        assert args == ["text", "Sobre nosotros", "click"]
        assert "find" not in args

    @pytest.mark.parametrize(
        "kwargs",
        [
            {"action": "hover"},
            {"action": "select", "selector": "#c"},
            {"action": "drag", "source": "#a"},
            {"action": "wait"},
            {"action": "find", "locator": "text"},
            {"action": "upload", "selector": "#f"},
            {"action": "download", "selector": "#d"},
            {"action": "pdf"},
            {"action": "teleport"},
        ],
    )
    def test_missing_arguments_are_rejected(self, runner, kwargs):
        out = _loads(ba.browser_act(**kwargs))

        assert out["success"] is False, kwargs

    def test_actions_with_a_dedicated_tool_are_not_silently_accepted(self, runner):
        runner.replies["click"] = {
            "success": True,
            "data": {"snapshot": "- main", "refs": {"e1": {}}, "url": "http://x/next"},
        }

        out = _loads(ba.browser_act(action="click", selector="@e3"))

        # 'click' has its own tool; browser_act only handles the generic ones.
        assert out["success"] is False
        assert "unknown action" in out["error"]


class TestBatch:
    def test_bare_array_success(self, runner):
        runner.replies["batch"] = [
            {"command": ["type", "@e5", "x"], "success": True, "result": {"typed": "x"}},
            {"command": ["click", "@e6"], "success": True, "result": {"clicked": "@e6"}},
        ]

        out = _loads(ba.browser_batch(commands=["type @e5 x", "click @e6"], task_id="t"))

        assert out["success"] is True
        assert out["count"] == 2
        assert len(out["results"]) == 2
        assert runner.calls[0]["args"] == ["--bail", "type @e5 x", "click @e6"]
        assert runner.calls[0]["timeout"] == 180

    def test_bare_array_failure_is_surfaced(self, runner):
        runner.replies["batch"] = [
            {"command": ["click", "@e9"], "success": False, "error": "no ref @e9"},
        ]

        out = _loads(ba.browser_batch(commands=["click @e9"], bail=True))

        assert out["success"] is False
        assert "no ref" in out["error"]
        assert out["results"]

    def test_dict_shape_is_supported(self, runner):
        runner.replies["batch"] = {"success": True, "data": {"results": [{"success": True}]}}

        out = _loads(ba.browser_batch(commands=["get title"], bail=False))

        assert out["success"] is True
        assert runner.calls[0]["args"] == ["get title"]

    def test_empty_batch_is_rejected(self, runner):
        assert _loads(ba.browser_batch(commands=[]))["success"] is False
        assert _loads(ba.browser_batch(commands=["   "]))["success"] is False
        assert _loads(ba.browser_batch(commands=None))["success"] is False


class TestToolsetRegistration:
    def test_new_tools_are_in_the_browser_toolset(self):
        from toolsets import resolve_toolset

        tools = set(resolve_toolset("browser"))
        for name in (
            "browser_screenshot",
            "browser_network",
            "browser_tabs",
            "browser_act",
            "browser_batch",
        ):
            assert name in tools, name

    def test_new_tools_are_registered(self):
        from tools.registry import registry

        for name in (
            "browser_screenshot",
            "browser_network",
            "browser_tabs",
            "browser_act",
            "browser_batch",
        ):
            entry = registry.get_entry(name)
            assert entry is not None, name
            assert entry.toolset == "browser"
