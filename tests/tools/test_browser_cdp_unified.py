"""Single CDP interface: --cdp / --auto-connect are the browser backend flags."""

import tools.browser_tool as bt


def test_auto_connect_from_config(monkeypatch):
    monkeypatch.delenv("AGENT_BROWSER_AUTO_CONNECT", raising=False)
    monkeypatch.setattr(
        "alice_cli.config.read_raw_config",
        lambda: {"browser": {"auto_connect": True}},
    )
    assert bt._get_auto_connect() is True


def test_auto_connect_env_override(monkeypatch):
    monkeypatch.setenv("AGENT_BROWSER_AUTO_CONNECT", "false")
    monkeypatch.setattr(
        "alice_cli.config.read_raw_config",
        lambda: {"browser": {"auto_connect": True}},
    )
    assert bt._get_auto_connect() is False


def test_auto_connect_defaults_off(monkeypatch):
    monkeypatch.delenv("AGENT_BROWSER_AUTO_CONNECT", raising=False)
    monkeypatch.setattr("alice_cli.config.read_raw_config", lambda: {})
    assert bt._get_auto_connect() is False


def test_install_hint_uses_native_binary_not_npm():
    hint = bt._browser_install_hint()
    assert "agent-browser install" in hint
    assert "npm" not in hint
