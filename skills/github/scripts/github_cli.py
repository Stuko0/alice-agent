#!/usr/bin/env python3
"""Shared GitHub REST/CLI helper for the bundled github skills.

Uses only the stdlib. Resolves credentials from ``GITHUB_TOKEN`` (env or
``~/.alice/.env``) and prefers ``gh`` when authenticated; never prints the
token. Commands:

  python3 skills/github/scripts/github_cli.py whoami
  python3 skills/github/scripts/github_cli.py api GET /repos/owner/repo/issues
  python3 skills/github/scripts/github_cli.py pr-diff owner/repo 123
  python3 skills/github/scripts/github_cli.py pr-comment owner/repo 123 "LGTM"
  python3 skills/github/scripts/github_cli.py issue-create owner/repo "Title" "Body" [--labels bug]
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional

API = "https://api.github.com"


def _read_env_token() -> str:
    env_file = Path(os.getenv("ALICE_HOME") or (Path.home() / ".alice")) / ".env"
    if not env_file.is_file():
        return ""
    for line in env_file.read_text(encoding="utf-8", errors="ignore").splitlines():
        if line.startswith("GITHUB_TOKEN="):
            return line.split("=", 1)[1].strip().strip('"').strip("'")
    return ""


def auth_headers() -> Dict[str, str]:
    token = os.getenv("GITHUB_TOKEN", "").strip() or _read_env_token()
    if not token:
        raise RuntimeError("No GITHUB_TOKEN found; run the github-auth skill first")
    return {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "alice-agent",
    }


def api(method: str, path: str, body: Optional[Dict[str, Any]] = None) -> Any:
    url = path if path.startswith("https://") else API + path
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, method=method.upper(), headers=auth_headers())
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            raw = resp.read().decode("utf-8", "replace")
            return json.loads(raw) if raw.strip() else {}
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:400]
        raise RuntimeError(f"GitHub API {method} {path} failed ({exc.code}): {detail}") from exc


def gh(*args: str) -> str:
    binary = shutil.which("gh")
    if not binary:
        raise RuntimeError("gh CLI not installed; use `api` subcommands with GITHUB_TOKEN")
    res = subprocess.run([binary, *args], capture_output=True, text=True, timeout=60)
    if res.returncode != 0:
        raise RuntimeError((res.stderr or res.stdout or "gh failed").strip()[:400])
    return res.stdout.strip()


def main(argv: List[str]) -> int:
    if not argv:
        print(__doc__)
        return 2
    cmd, args = argv[0], argv[1:]
    try:
        if cmd == "whoami":
            if shutil.which("gh") and subprocess.run(
                ["gh", "auth", "status"], capture_output=True, timeout=10
            ).returncode == 0:
                print(json.dumps({"method": "gh", "login": gh("api", "user", "--jq", ".login")}))
            else:
                user = api("GET", "/user")
                print(json.dumps({"method": "token", "login": user.get("login")}))
        elif cmd == "api" and len(args) >= 2:
            result = api(args[0], args[1])
            print(json.dumps(result, indent=2, ensure_ascii=False)[:40000])
        elif cmd == "pr-diff" and len(args) == 2:
            owner_repo, number = args
            print(gh("pr", "diff", number, "--repo", owner_repo))
        elif cmd == "pr-comment" and len(args) == 3:
            owner_repo, number, body = args
            result = api("POST", f"/repos/{owner_repo}/issues/{number}/comments", {"body": body})
            print(json.dumps({"id": result.get("id"), "html_url": result.get("html_url")}))
        elif cmd == "issue-create" and len(args) >= 3:
            owner_repo, title, body = args[:3]
            payload: Dict[str, Any] = {"title": title, "body": body}
            if "--labels" in args:
                idx = args.index("--labels")
                payload["labels"] = [s.strip() for s in args[idx + 1].split(",") if s.strip()]
            result = api("POST", f"/repos/{owner_repo}/issues", payload)
            print(json.dumps({"number": result.get("number"), "html_url": result.get("html_url")}))
        else:
            print(f"Unknown command: {cmd}", file=sys.stderr)
            return 2
        return 0
    except Exception as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
