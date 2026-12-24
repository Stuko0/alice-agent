"""Read cookies from a copied Firefox/Zen profile for browser session handoff.

Never opens the user's live profile: callers copy ``cookies.sqlite`` first (or
use SQLite's immutable mode) so an in-use browser is never locked or mutated.
Cookie values are returned to the caller for injection but must never be
logged; the tool layer redacts them from its response.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any, Dict, List, Optional

from alice_constants import get_alice_home


def discover_firefox_profiles() -> List[Path]:
    """Known Firefox/Zen profile roots, newest first when possible."""
    roots = [
        Path.home() / ".var/app/app.zen_browser.zen/.zen",
        Path.home() / ".mozilla/firefox",
        Path.home() / "snap/firefox/common/.mozilla/firefox",
        Path.home() / "Library/Application Support/Firefox/Profiles",
        Path.home() / "AppData/Roaming/Mozilla/Firefox/Profiles",
    ]
    found: List[Path] = []
    for root in roots:
        if not root.is_dir():
            continue
        if (root / "cookies.sqlite").exists():
            found.append(root)
        for child in sorted(root.iterdir(), reverse=True):
            if child.is_dir() and (child / "cookies.sqlite").exists():
                found.append(child)
    return found


def read_firefox_cookies(
    db_path: Path, domains: List[str], *, limit: int = 300
) -> List[Dict[str, Any]]:
    """Read matching cookies from a Firefox cookies.sqlite (read-only)."""
    needles = [d.strip().lower().lstrip(".") for d in domains if d and d.strip()]
    if not needles or not db_path.exists():
        return []
    uri = f"file:{db_path}?immutable=1"
    conn = sqlite3.connect(uri, uri=True, timeout=5)
    try:
        rows = conn.execute(
            "SELECT name, value, host, path, expiry, isSecure, isHttpOnly "
            "FROM moz_cookies LIMIT 5000"
        ).fetchall()
    finally:
        conn.close()

    out: List[Dict[str, Any]] = []
    for name, value, host, path, expiry, secure, http_only in rows:
        host_l = str(host or "").lower().lstrip(".")
        if not any(host_l == n or host_l.endswith("." + n) for n in needles):
            continue
        cookie: Dict[str, Any] = {
            "name": name, "value": value,
            "domain": str(host or ""),
            "path": str(path or "/"),
        }
        if isinstance(expiry, (int, float)) and expiry > 0:
            cookie["expires"] = float(expiry)
        if bool(secure):
            cookie["secure"] = True
        if bool(http_only):
            cookie["httpOnly"] = True
        out.append(cookie)
        if len(out) >= limit:
            break
    return out
