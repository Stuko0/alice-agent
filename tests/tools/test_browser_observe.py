import json
from unittest.mock import patch

from tools.browser_tool import browser_observe

SNAPSHOT = """- generic:
  - button "Solicitar indexación" [ref=e12]
  - textbox "Inspeccionar una URL" [ref=e3]
  - link "Sitemaps" [ref=e4]
"""


def test_browser_observe_ranks_relevant_candidates():
    with patch(
        "tools.browser_tool.browser_snapshot",
        return_value=json.dumps({"success": True, "snapshot": SNAPSHOT}),
    ):
        result = json.loads(browser_observe("indexación"))
    assert result["success"] is True
    assert result["count"] >= 1
    assert result["candidates"][0]["name"] == "Solicitar indexación"
    assert result["candidates"][0]["ref"] == "e12"


def test_browser_observe_reports_login_wall():
    wall_snapshot = '- textbox "Password" [ref=e1]\n- button "Sign in" [ref=e2]'
    with patch(
        "tools.browser_tool.browser_snapshot",
        return_value=json.dumps({"success": True, "snapshot": wall_snapshot}),
    ):
        result = json.loads(browser_observe("sign in"))
    assert result["login_wall"]["detected"] is True


def test_browser_observe_blocks_login_wall_with_api_route():
    with patch(
        "tools.browser_tool.browser_snapshot",
        return_value=json.dumps({
            "success": True,
            "snapshot": '- textbox "Password" [ref=e1]\n- button "Sign in" [ref=e2]',
        }),
    ):
        result = json.loads(browser_observe("password"))
    assert result["success"] is False
    assert result["blocked"] is True
    assert result["api_route"]["service"] in {"google", "generic"}


def test_browser_snapshot_reports_truncation_counts(monkeypatch):
    from tools import browser_tool as bt

    long_snapshot = "\n".join(f"- button \"B{i}\" [ref=e{i}]" for i in range(3000))
    monkeypatch.setattr(
        bt, "_run_browser_command",
        lambda task_id, command, args=None, timeout=None, **kw: {
            "success": True,
            "data": {"snapshot": long_snapshot, "refs": {}},
        },
    )
    result = json.loads(bt.browser_snapshot(full=True, task_id="trunc"))
    assert result["success"] is True
    assert result["truncation"]["truncated"] is True
    assert result["truncation"]["omitted_lines"] > 0


def test_browser_click_resolves_stable_identity_to_current_ref():
    from tools import browser_tool as bt
    from tools.browser_perception import parse_snapshot, stable_identity

    identity = stable_identity(
        parse_snapshot('- button "Send" [ref=e1]')[0]
    )
    snap = json.dumps({
        "success": True,
        "snapshot": '- button "Send" [ref=e42]',
    })
    with patch.object(bt, "browser_snapshot", return_value=snap), patch.object(
        bt, "_run_browser_command", return_value={"success": True}
    ) as run:
        result = json.loads(bt.browser_click("", task_id="t", identity=identity))
    assert result["success"] is True
    assert run.call_args.args[2] == ["@e42"]


def test_browser_click_accepts_stable_identity():
    from tools import browser_tool as bt

    snap = json.dumps({
        "success": True,
        "snapshot": '- button "Send" [ref=e9]',
    })
    with patch.object(bt, "browser_snapshot", return_value=snap), patch.object(
        bt, "_run_browser_command", return_value={"success": True}
    ) as run:
        result = json.loads(bt.browser_click("", task_id="t", identity="some-id"))
    # Identity is only used when it actually resolves; an unknown identity is
    # rejected without clicking.
    assert result["success"] is False
    assert not run.called


def test_browser_observe_falls_back_to_dom_text():
    with patch(
        "tools.browser_tool.browser_snapshot",
        return_value=json.dumps({
            "success": True,
            "snapshot": "Rendimiento\nSolicitar indexación de la URL\nConfiguración",
        }),
    ):
        result = json.loads(browser_observe("indexación"))
    assert result["source"] == "dom-text"
    assert result["candidates"][0]["name"] == "Solicitar indexación de la URL"
