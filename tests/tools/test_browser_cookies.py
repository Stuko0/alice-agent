import json
import sqlite3
from pathlib import Path
from unittest.mock import patch

from tools.browser_cookies import read_firefox_cookies
from tools.browser_tool import browser_import_cookies


def _profile(tmp_path: Path) -> Path:
    profile = tmp_path / "zen"
    profile.mkdir()
    db = sqlite3.connect(profile / "cookies.sqlite")
    db.execute(
        "CREATE TABLE moz_cookies (name TEXT, value TEXT, host TEXT, path TEXT, "
        "expiry INTEGER, isSecure INTEGER, isHttpOnly INTEGER)"
    )
    db.execute(
        "INSERT INTO moz_cookies VALUES (?,?,?,?,?,?,?)",
        ("SID", "secret-value", ".google.com", "/", 1893456000, 1, 1),
    )
    db.execute(
        "INSERT INTO moz_cookies VALUES (?,?,?,?,?,?,?)",
        ("session", "other", "evil.example", "/", 0, 0, 0),
    )
    db.commit()
    db.close()
    return profile


def test_read_firefox_cookies_filters_domains(tmp_path):
    profile = _profile(tmp_path)
    cookies = read_firefox_cookies(
        profile / "cookies.sqlite", ["google.com"], limit=10
    )
    assert len(cookies) == 1
    assert cookies[0]["name"] == "SID"
    assert cookies[0]["value"] == "secret-value"
    assert cookies[0]["httpOnly"] is True


def test_import_tool_redacts_values(tmp_path):
    profile = _profile(tmp_path)
    with patch("tools.browser_surface.import_cookies", return_value=1):
        result = json.loads(browser_import_cookies(
            "google.com", profile_path=str(profile), task_id="t"
        ))
    assert result["success"] is True
    assert result["injected"] == 1
    assert "secret-value" not in json.dumps(result)
    assert "SID" in result["names"]


def test_import_tool_requires_domains():
    result = json.loads(browser_import_cookies(""))
    assert result["success"] is False
