"""Windows Terminator MCP backend adapter."""

import json
import sys
from unittest.mock import patch

import tools.computer_use.terminator_backend as tb


def test_terminator_only_available_on_windows():
    if sys.platform != "win32":
        with patch.object(tb.shutil, "which", return_value="/usr/bin/terminator-mcp-agent"):
            assert tb.terminator_available() is False


def test_terminator_backend_capabilities():
    caps = tb.TerminatorBackend().capabilities()
    assert caps["platform"] == "win32"
    assert caps["element_source"] == "uia-tree"
    assert caps["background_input"] is False


def test_terminator_mcp_client_initializes_and_dispatches_tools():
    class _FakeProc:
        def __init__(self):
            self.stdin = _FakeStdin()
            self.lines = iter([
                json.dumps({"jsonrpc": "2.0", "id": 1, "result": {"capabilities": {}}}) + "\n",
                json.dumps({"jsonrpc": "2.0", "id": 2, "result": {
                    "content": [{"type": "text", "text": json.dumps({
                        "elements": [{"index": 1, "role": "Button", "name": "OK",
                                      "bounds": [10, 20, 30, 40]}],
                    })}],
                }}) + "\n",
            ])
            self.stdout = self
            self.sent = []

        def __iter__(self):
            return self

        def __next__(self):
            return next(self.lines)

        def poll(self):
            return None

        def terminate(self):
            pass

        def wait(self, timeout=None):
            return 0

    class _FakeStdin:
        def write(self, s):
            self.last = s

        def flush(self):
            pass

    proc = _FakeProc()
    client = tb._StdioMCPClient("terminator-mcp-agent")
    with patch.object(tb.subprocess, "Popen", return_value=proc):
        client.start()
        result = client.tool("capture_screen", {"mode": "ax"})
    assert "elements" in result["content"][0]["text"]
    assert "initialize" in proc.stdin.last or "tools/call" in proc.stdin.last
    client.stop()


def test_terminator_backend_capture_parses_uia_elements():
    class _FakeClient:
        def tool(self, name, args):
            return {"content": [
                {"type": "text", "text": json.dumps({
                    "elements": [{"index": 1, "role": "Button", "name": "Save",
                                  "bounds": [0, 0, 20, 20]}],
                })},
            ]}

    backend = tb.TerminatorBackend(client=_FakeClient())
    cap = backend.capture(mode="ax")
    assert len(cap.elements) == 1
    assert cap.elements[0].label == "Save"
    assert backend.click(element=1).ok
