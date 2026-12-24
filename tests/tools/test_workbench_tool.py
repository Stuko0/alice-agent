"""The `workbench` tool: schema + dispatcher over the renderer callback."""

import json

from tools.workbench_tool import check_workbench_requirements, workbench_tool


def test_requires_a_desktop_callback():
    result = json.loads(workbench_tool("list"))

    assert "error" in result
    assert "desktop" in result["error"].lower()


def test_rejects_unknown_actions_and_missing_targets():
    calls = []

    def callback(**kwargs):
        calls.append(kwargs)
        return "{}"

    assert "error" in json.loads(workbench_tool("explode", callback=callback))
    assert "error" in json.loads(workbench_tool("show", callback=callback))
    assert calls == []


def test_dispatches_show_with_normalized_arguments():
    calls = []

    def callback(**kwargs):
        calls.append(kwargs)
        return json.dumps({"ok": True, "key": "file:///tmp/plan.md"})

    result = json.loads(
        workbench_tool("show", target="  /tmp/plan.md  ", mode="PREVIEW", activate=False, callback=callback)
    )

    assert result == {"ok": True, "key": "file:///tmp/plan.md"}
    assert calls == [
        {"action": "show", "target": "/tmp/plan.md", "mode": "preview", "activate": False}
    ]


def test_invalid_mode_falls_back_to_keep():
    calls = []

    def callback(**kwargs):
        calls.append(kwargs)
        return "{}"

    workbench_tool("show", target="review", mode="nonsense", callback=callback)

    assert calls[0]["mode"] == "keep"


def test_wraps_plain_text_and_reports_timeout():
    assert json.loads(workbench_tool("list", callback=lambda **_: "two tabs open")) == {
        "result": "two tabs open"
    }
    assert "error" in json.loads(workbench_tool("list", callback=lambda **_: ""))


def test_requirements_follow_the_desktop_env(monkeypatch):
    monkeypatch.setenv("ALICE_DESKTOP", "1")
    assert check_workbench_requirements() is True

    monkeypatch.setenv("ALICE_DESKTOP", "0")
    assert check_workbench_requirements() is False
