import json
from unittest.mock import patch

from tools import browser_tool as bt


def test_browser_wait_ready_reaches_all_stages():
    console_payload = json.dumps({
        "success": True,
        "result": {"state": "complete", "resources": 10, "href": "https://x/"},
    })
    snap_payload = json.dumps({
        "success": True, "snapshot": "- button \"Go\" [ref=e1]", "url": "https://x/"
    })
    with patch.object(bt, "browser_console", return_value=console_payload), patch.object(
        bt, "browser_snapshot", return_value=snap_payload
    ), patch.object(bt.time, "sleep"):
        result = json.loads(bt.browser_wait_ready(task_id="t", timeout_ms=1000, spa=True))
    assert result["ready"] is True
    assert result["checks"] == {
        "load": True, "network_idle": True, "spa_stable": True
    }


def test_browser_wait_ready_reports_timeout():
    payload = json.dumps({
        "success": True,
        "result": {"state": "loading", "resources": 3, "href": "https://x/"},
    })
    with patch.object(bt, "browser_console", return_value=payload), patch.object(
        bt.time, "sleep"
    ), patch.object(bt.time, "time", side_effect=[0, 0.1, 0.2, 0.3, 1.1] + [1.1] * 20):
        result = json.loads(bt.browser_wait_ready(task_id="t", timeout_ms=500, spa=False))
    assert result["ready"] is False
    assert result["checks"]["load"] is False
