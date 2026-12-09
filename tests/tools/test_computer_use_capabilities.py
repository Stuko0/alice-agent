"""computer_use advertises its real capabilities to the model."""

from __future__ import annotations

import json
from unittest.mock import patch

from tools.computer_use.tool import _NoopBackend, handle_computer_use


def test_capabilities_action_is_read_only_and_returns_defaults():
    backend = _NoopBackend()
    with patch("tools.computer_use.tool._get_backend", return_value=backend):
        raw = handle_computer_use({"action": "capabilities"})
    payload = json.loads(raw)
    caps = payload["capabilities"]
    assert caps["backend"] == "_NoopBackend"
    assert "element_source" in caps
    assert "background_input" in caps


def test_audit_writes_one_jsonl_line(tmp_path, monkeypatch):
    import alice_constants

    monkeypatch.setattr(alice_constants, "get_alice_home", lambda: tmp_path)
    backend = _NoopBackend()
    with patch(
        "alice_cli.config.load_config",
        return_value={"computer_use": {"audit": True}},
    ), patch("tools.computer_use.tool._get_backend", return_value=backend):
        handle_computer_use({"action": "wait", "seconds": 0})

    audit = tmp_path / "logs" / "computer_use_audit.jsonl"
    assert audit.exists()
    assert '"action": "wait"' in audit.read_text(encoding="utf-8")


def test_capture_response_carries_capabilities():
    backend = _NoopBackend()
    with patch("tools.computer_use.tool._get_backend", return_value=backend):
        raw = handle_computer_use({"action": "capture", "mode": "ax"})
    payload = json.loads(raw)
    assert "capabilities" in payload
    assert payload["capabilities"]["backend"] == "_NoopBackend"
