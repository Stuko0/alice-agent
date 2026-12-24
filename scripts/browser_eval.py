#!/usr/bin/env python3
"""Reproducible browser-harness evaluation (no browser, no external network).

Serves a tiny local fixture site and scores 12 WebVoyager-style tasks using the
same pure perception/verification primitives the browser tools use. It measures
the agent-facing contract (finding elements, verifying state, login walls), not
visual grounding in a real browser.

Usage:
    scripts/browser_eval.py [--json OUT]
"""

from __future__ import annotations

import argparse
import json
import sys
import threading
from html.parser import HTMLParser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from tools.browser_perception import (
    dom_fallback, fingerprint_page, login_wall, observe, parse_snapshot,
    verification_result,
)

HOME = """<!doctype html><html><body>
<nav><a href='/docs'>Docs</a> <a href='/form'>Form</a> <a href='/table'>Table</a>
<a href='/login'>Sign in</a></nav>
<h1>Alice test site</h1><p>Choose a section.</p>
</body></html>"""

FORM = """<!doctype html><html><body>
<form><label>Email <input name='email' type='text'></label>
<button type='submit'>Send</button></form>
</body></html>"""

TABLE = """<!doctype html><html><body>
<table><tr><th>Plan</th><th>Price</th></tr>
<tr><td>Basic</td><td>10</td></tr><tr><td>Pro</td><td>25</td></tr></table>
</body></html>"""

LOGIN = """<!doctype html><html><body>
<h1>Sign in to continue</h1><label>Password <input type='password' name='password'></label><button>Log in</button>
</body></html>"""

PAGES = {"/": HOME, "/docs": HOME, "/form": FORM, "/table": TABLE, "/login": LOGIN}


class _Text(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts: list[str] = []

    def handle_data(self, data):
        text = data.strip()
        if text:
            self.parts.append(text)


def page_text(html: str) -> str:
    parser = _Text()
    parser.feed(html)
    return "\n".join(parser.parts)


def snapshot_from_text(text: str) -> str:
    """Mimic an aria-snapshot: one element per text line with a ref."""
    return "\n".join(
        f'- text: {line} [ref=e{i + 1}]' for i, line in enumerate(text.splitlines())
    )


def _tasks(base_url: str) -> list[tuple[str, object]]:
    def fetch(path: str) -> str:
        with urlopen(base_url + path, timeout=5) as response:
            return response.read().decode("utf-8")

    home = page_text(fetch("/"))
    form = page_text(fetch("/form"))
    table = page_text(fetch("/table"))
    login = page_text(fetch("/login"))

    return [
        ("home_has_title", lambda: "Alice test site" in home),
        ("find_docs_link", lambda: bool(observe(snapshot_from_text(home), "Docs"))),
        ("find_form_link", lambda: any("Form" in c["name"] for c in observe(snapshot_from_text(home), "Form"))),
        ("find_email_input", lambda: any("Email" in c["name"] for c in observe(snapshot_from_text(form), "Email"))),
        ("find_send_button", lambda: any(c["name"] == "Send" for c in observe(snapshot_from_text(form), "Send"))),
        ("find_table_price", lambda: "25" in table),
        ("table_text_fallback", lambda: bool(dom_fallback(table, "Pro"))),
        ("login_wall_detected", lambda: bool(login_wall(login))),
        ("non_login_no_wall", lambda: login_wall(home) is None),
        ("parse_snapshot_refs", lambda: len(parse_snapshot(snapshot_from_text(form))) >= 2),
        ("fingerprint_changes", lambda: fingerprint_page(home) != fingerprint_page(form)),
        ("verification_no_change", lambda: verification_result(home, home)["changed"] is False),
        ("verification_changed", lambda: verification_result(home, form)["changed"] is True),
    ]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", help="Write JSON results here")
    args = ap.parse_args()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            body = PAGES.get(self.path, "").encode("utf-8")
            self.send_response(200 if body else 404)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        base = f"http://127.0.0.1:{server.server_port}"
        results = []
        for name, check in _tasks(base):
            try:
                ok = bool(check())
                error = ""
            except Exception as exc:
                ok, error = False, f"{type(exc).__name__}: {exc}"
            results.append({"task": name, "ok": ok, "error": error})
    finally:
        server.shutdown()
        server.server_close()

    passed = sum(1 for row in results if row["ok"])
    payload = {
        "scope": "browser harness contract (local fixture, no real browser)",
        "passed": passed, "total": len(results),
        "success_rate": round(passed / len(results), 3),
        "tasks": results,
    }
    text = json.dumps(payload, indent=2)
    print(text)
    if args.json:
        Path(args.json).write_text(text + "\n", encoding="utf-8")
    sys.exit(0 if passed == len(results) else 1)


if __name__ == "__main__":
    main()
