"""Android QA tools over ADB (service-gated mobile toolset)."""

import json
from pathlib import Path
from unittest.mock import patch

import pytest

import tools.mobile_adb as ma


@pytest.fixture
def fake_adb(monkeypatch, tmp_path):
    script = tmp_path / "adb"
    script.write_text(r"""#!/bin/sh
if [ "$1" = "devices" ]; then
  echo 'List of devices attached'
  printf 'emulator-5554\tdevice\n'
  exit 0
fi
if [ "$3" = "exec-out" ]; then
  python3 -c 'import sys; sys.stdout.buffer.write(b"\x89PNG\r\n\x1a\nFAKEPNG")'
  exit 0
fi
echo 'OK: $@'
""")
    script.chmod(0o755)
    monkeypatch.setattr(ma, "_mobile_config", lambda: {"adb_path": str(script)})
    monkeypatch.delenv("ALICE_HOME", raising=False)
    return script


def test_check_requires_adb_and_device(fake_adb):
    assert ma.check_mobile_requirements() is True
    with patch.object(ma, "_adb_bin", return_value=""):
        assert ma.check_mobile_requirements() is False


def test_devices_and_tap(fake_adb):
    data = json.loads(ma.mobile_devices())
    assert data["success"] is True
    assert data["devices"] == [{"serial": "emulator-5554", "state": "device"}]

    res = json.loads(ma.mobile_tap(10, 20))
    assert res == {"success": True, "action": "tap", "x": 10, "y": 20}


def test_screenshot_writes_png(fake_adb, tmp_path):
    out = tmp_path / "shot.png"
    res = json.loads(ma.mobile_screenshot(path=str(out)))
    assert res["success"] is True
    assert out.read_bytes().startswith(b"\x89PNG")
    assert "vision_analyze" in res["hint"]


def test_invalid_coordinates_and_serial(fake_adb):
    assert "error" in json.loads(ma.mobile_tap(-1, 5))
    assert "error" in json.loads(ma.mobile_screenshot(device="../escape"))


def test_registry_entries_service_gated(fake_adb):
    from tools.registry import registry
    for name in ("mobile_devices", "mobile_screenshot", "mobile_tap",
                 "mobile_swipe", "mobile_input_text", "mobile_install_apk",
                 "mobile_ui_dump", "mobile_logcat"):
        entry = registry.get_entry(name)
        assert entry is not None, name
        assert entry.toolset == "mobile"
        assert entry.check_fn is ma.check_mobile_requirements


def test_toolset_resolves_mobile_tools():
    from toolsets import get_toolset
    tools = get_toolset("mobile")["tools"]
    assert "mobile_screenshot" in tools
