"""`terminal` must not hand a page to the user's own browser.

Alice ships a browser panel: "open this page" is `browser_navigate`, which the
desktop renders live. A shell launcher (`xdg-open`, `flatpak run <browser>`, …)
hijacks the user's browser instead, which is the behaviour this guard stops.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tools import terminal_tool as tt  # noqa: E402


@pytest.fixture(autouse=True)
def browser_available(monkeypatch):
    monkeypatch.setattr(tt, "_browser_navigate_available", lambda: True)


def test_blocks_xdg_open_for_a_url():
    blocked = tt.blocked_system_browser_launch("xdg-open https://example.com")

    assert blocked is not None
    assert 'browser_navigate(url="https://example.com")' in blocked
    assert "system browser" in blocked


def test_blocks_a_browser_launcher_with_a_local_html_file(tmp_path):
    page = tmp_path / "index.html"
    page.write_text("<h1>hi</h1>")

    blocked = tt.blocked_system_browser_launch(f"flatpak run app.zen_browser.zen {page}")

    assert blocked is not None
    assert f'browser_navigate(url="file://{page}")' in blocked


def test_allows_commands_that_do_not_open_a_browser():
    assert tt.blocked_system_browser_launch("ls -la") is None
    assert tt.blocked_system_browser_launch("python -m http.server 8765") is None
    # Quoted text (an echo, a heredoc body) is not a launch.
    assert tt.blocked_system_browser_launch('echo "xdg-open https://example.com"') is None


def test_no_guard_when_the_browser_tool_is_not_available(monkeypatch):
    monkeypatch.setattr(tt, "_browser_navigate_available", lambda: False)

    assert tt.blocked_system_browser_launch("xdg-open https://example.com") is None


def test_terminal_returns_the_refusal_instead_of_running_the_launcher():
    result = json.loads(tt.terminal_tool(command="xdg-open https://example.com"))

    assert result["status"] == "error"
    assert "browser_navigate" in result["error"]
