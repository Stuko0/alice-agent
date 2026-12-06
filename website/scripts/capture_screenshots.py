#!/usr/bin/env python3
"""Regenerate the dashboard screenshots used by the docs.

The old screenshots in ``website/static/img`` still showed the upstream fork's
branding.  This script boots the real Alice dashboard against a throw-away
``ALICE_HOME``, seeds a small board + a few sessions, and captures the pages
the docs reference.

Usage (from the repo root, with the project venv active)::

    .venv/bin/python website/scripts/capture_screenshots.py

Requirements:
  * the dashboard frontend must be buildable (``cd web && npm run build``);
  * Playwright with Chromium (``python -m playwright install chromium``).

The temp home lives under ``/tmp`` and is removed at the end unless
``--keep-home`` is passed.  Nothing in the script touches the user's real
``~/.alice``.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
WEBSITE = REPO_ROOT / "website"
DASHBOARD_DIR = WEBSITE / "static" / "img" / "dashboard"
MODELS_DIR = WEBSITE / "static" / "img" / "docs" / "dashboard-models"
KANBAN_DIR = WEBSITE / "static" / "img" / "kanban-tutorial"


# ---------------------------------------------------------------------------
# Seed data
# ---------------------------------------------------------------------------

def seed_home(home: Path) -> None:
    home.mkdir(parents=True, exist_ok=True)
    (home / "config.yaml").write_text(
        "model:\n"
        "  provider: openrouter\n"
        "  model: anthropic/claude-sonnet-4.6\n"
        "dashboard:\n"
        "  show_token_analytics: true\n",
        encoding="utf-8",
    )
    (home / ".env").write_text("OPENROUTER_API_KEY=sk-or-demo\n", encoding="utf-8")

    os.environ["ALICE_HOME"] = str(home)
    sys.path.insert(0, str(REPO_ROOT))

    from alice_state import SessionDB
    from alice_cli import kanban_db as kb

    now = int(time.time())
    db = SessionDB()
    sessions = [
        ("s_refactor_auth", "cli", "Refactor the auth module", "anthropic/claude-sonnet-4.6", 84_210, 12_980, 62_000, 0.42, "~/Projects/acme-api"),
        ("s_daily_brief", "telegram", "Morning briefing — Mar 18", "anthropic/claude-sonnet-4.6", 31_200, 5_100, 21_000, 0.11, "~/"),
        ("s_kanban_auth", "cli", "Kanban auth pipeline", "anthropic/claude-sonnet-4.6", 128_400, 18_900, 96_000, 0.64, "~/Projects/acme-api"),
    ]
    for sid, source, title, model, _inp, _out, _cache, _cost, cwd in sessions:
        db.create_session(sid, source=source, model=model, cwd=cwd)
        db.append_message(sid, "user", "Refactor the auth module and keep the public API stable.")
        db.append_message(
            sid,
            "assistant",
            "I'll map the current auth flow, then extract the token handling into a small module with tests.",
        )
        db.set_session_title(sid, title)

    with sqlite3.connect(home / "state.db") as conn:
        for sid, _source, _title, _model, inp, out, cache, cost, _cwd in sessions:
            conn.execute(
                "UPDATE sessions SET started_at=?, input_tokens=?, output_tokens=?, "
                "cache_read_tokens=?, estimated_cost_usd=? WHERE id=?",
                (now - 3600, inp, out, cache, cost, sid),
            )
        conn.commit()

    path = kb.init_db()
    conn = kb.connect(path)
    conn.row_factory = sqlite3.Row
    try:
        _seed_kanban(conn, now)
        conn.commit()
    finally:
        conn.close()


def _seed_kanban(conn: sqlite3.Connection, now: int) -> None:
    def add_task(tid, title, status, assignee=None, tenant=None, priority=2, body="", parents=()):
        conn.execute(
            "INSERT OR REPLACE INTO tasks "
            "(id,title,body,assignee,status,priority,created_by,created_at,tenant,workspace_kind) "
            "VALUES (?,?,?,?,?,?,?,?,?, 'scratch')",
            (tid, title, body, assignee, status, priority, "you", now, tenant),
        )
        for parent in parents:
            conn.execute(
                "INSERT OR IGNORE INTO task_links (parent_id,child_id) VALUES (?,?)",
                (parent, tid),
            )
        conn.execute(
            "INSERT INTO task_events (task_id,kind,payload,created_at) VALUES (?,?,?,?)",
            (tid, "created", json.dumps({"by": "you"}), now),
        )

    def add_run(tid, profile, status, outcome, started, ended, summary=None, metadata=None, error=None):
        cur = conn.execute(
            "INSERT INTO task_runs "
            "(task_id,profile,status,started_at,ended_at,outcome,summary,metadata,error) "
            "VALUES (?,?,?,?,?,?,?,?,?)",
            (
                tid,
                profile,
                status,
                started,
                ended,
                outcome,
                summary,
                json.dumps(metadata) if metadata else None,
                error,
            ),
        )
        return cur.lastrowid

    add_task("t_billing_spec", "Spec: billing portal", "triage", "pm", "billing", 1, "Turn the rough idea into an actionable spec.")
    add_task("t_launch_check", "Launch readiness checklist", "triage", None, "ops", 1, "Collect the launch gates from each team.")
    add_task("t_tests", "Write auth integration tests", "todo", "qa-dev", "auth-project", 2, "Cover happy path, wrong password, expired token, concurrent refresh.", parents=("t_api",))
    add_task("t_docs", "Write auth API documentation", "todo", "backend-dev", "auth-project", 1, "Document the new endpoints and error codes.", parents=("t_api",))
    add_task("t_dep_audit", "Nightly dependency audit", "scheduled", "ops-bot", "ops", 1, "Scan the lockfiles and open an issue for CVEs.")
    add_task("t_review", "Review password reset PR", "ready", "reviewer", "auth-project", 3, "Review the implementation and leave actionable comments.", parents=("t_impl",))
    add_task("t_translate_es", "Translate homepage to Spanish", "ready", "translator", "content-ops", 2, "Match the existing marketing voice.")
    add_task("t_translate_de", "Translate homepage to German", "ready", "translator", "content-ops", 2, "Match the existing marketing voice.")
    add_task("t_transcribe_4", "Transcribe Q3 customer call #4", "running", "transcriber", "content-ops", 2, "Produce a speaker-labelled transcript with timestamps.")
    add_task("t_deploy", "Deploy to staging (missing creds)", "blocked", "deploy-bot", "ops", 3, "Deploy the auth branch to staging.", parents=("t_api",))
    add_task("t_schema", "Design auth schema", "done", "backend-dev", "auth-project", 2, "Design the user/session/token schema for the auth module.")
    add_task("t_api", "Implement auth API endpoints", "done", "backend-dev", "auth-project", 2, "POST /register, POST /login, POST /refresh, POST /logout.", parents=("t_schema",))
    add_task("t_spec_reset", "Spec: password reset flow", "done", "pm", "auth-project", 2, "Acceptance criteria for the reset flow.")
    add_task("t_impl", "Implement password reset flow", "done", "backend-dev", "auth-project", 2, "Implement the flow agreed in the spec.", parents=("t_spec_reset",))
    add_task("t_transcribe_1", "Transcribe Q3 customer call #1", "done", "transcriber", "content-ops", 2, "Done.")
    add_task("t_transcribe_2", "Transcribe Q3 customer call #2", "done", "transcriber", "content-ops", 2, "Done.")
    add_task("t_translate_fr", "Translate homepage to French", "done", "translator", "content-ops", 2, "Done.")
    add_task("t_migration", "Migrate legacy sessions table", "done", "backend-dev", "ops", 2, "Chunked migration of the legacy table.")
    add_task("t_pipeline_done", "Review: auth pipeline", "done", "reviewer", "auth-project", 2, "Approved.")

    for parent, child in [
        ("t_schema", "t_api"),
        ("t_api", "t_tests"),
        ("t_api", "t_docs"),
        ("t_spec_reset", "t_impl"),
        ("t_impl", "t_review"),
        ("t_api", "t_deploy"),
    ]:
        conn.execute(
            "INSERT OR IGNORE INTO task_links (parent_id,child_id) VALUES (?,?)",
            (parent, child),
        )

    run = add_run(
        "t_schema",
        "backend-dev",
        "done",
        "completed",
        now - 7200,
        now - 6900,
        "users(id, email, pw_hash), sessions(id, user_id, jti, expires_at); "
        "refresh tokens stored as sessions with type='refresh'",
        {
            "changed_files": ["migrations/001_users.sql", "migrations/002_sessions.sql"],
            "decisions": [
                "bcrypt for hashing",
                "JWT for session tokens",
                "7-day refresh, 15-min access",
            ],
        },
    )
    conn.execute(
        "UPDATE tasks SET completed_at=?, result=?, started_at=? WHERE id='t_schema'",
        (now - 6900, "done", now - 7200),
    )
    conn.execute(
        "INSERT INTO task_events (task_id,run_id,kind,payload,created_at) VALUES (?,?,?,?,?)",
        ("t_schema", run, "completed", json.dumps({"summary": "schema drafted"}), now - 6900),
    )

    run = add_run(
        "t_api",
        "backend-dev",
        "done",
        "completed",
        now - 6300,
        now - 5200,
        "All four endpoints implemented and covered by contract tests.",
        {"changed_files": ["auth/api.py", "auth/tests/test_api.py"], "tests_run": 14},
    )
    conn.execute(
        "UPDATE tasks SET completed_at=?, started_at=? WHERE id='t_api'",
        (now - 5200, now - 6300),
    )
    conn.execute(
        "INSERT INTO task_events (task_id,run_id,kind,payload,created_at) VALUES (?,?,?,?,?)",
        ("t_api", run, "completed", json.dumps({"summary": "API implemented"}), now - 5200),
    )

    run1 = add_run(
        "t_impl",
        "backend-dev",
        "blocked",
        "blocked",
        now - 4800,
        now - 4500,
        None,
        None,
        "Review: password strength check missing, reset link isn't single-use "
        "(can be replayed within 30min)",
    )
    run2 = add_run(
        "t_impl",
        "backend-dev",
        "done",
        "completed",
        now - 4300,
        now - 3800,
        "added zxcvbn strength check, reset tokens are now single-use "
        "(stored + deleted on success)",
        {
            "changed_files": [
                "auth/reset.py",
                "auth/tests/test_reset.py",
                "migrations/003_single_use_reset_tokens.sql",
            ],
            "tests_run": 11,
            "review_iteration": 2,
        },
    )
    conn.execute(
        "UPDATE tasks SET completed_at=?, started_at=? WHERE id='t_impl'",
        (now - 3800, now - 4800),
    )
    conn.execute(
        "INSERT INTO task_events (task_id,run_id,kind,payload,created_at) VALUES (?,?,?,?,?)",
        ("t_impl", run1, "blocked", json.dumps({"reason": "password check missing"}), now - 4500),
    )
    conn.execute(
        "INSERT INTO task_events (task_id,run_id,kind,payload,created_at) VALUES (?,?,?,?,?)",
        ("t_impl", run2, "completed", json.dumps({"summary": "reset flow complete"}), now - 3800),
    )

    run = add_run("t_transcribe_4", "transcriber", "running", None, now - 420, None)
    conn.execute(
        "UPDATE tasks SET current_run_id=?, started_at=? WHERE id='t_transcribe_4'",
        (run, now - 420),
    )
    conn.execute(
        "INSERT INTO task_events (task_id,run_id,kind,payload,created_at) VALUES (?,?,?,?,?)",
        ("t_transcribe_4", run, "claimed", json.dumps({"profile": "transcriber"}), now - 420),
    )

    runs = []
    for offset in (3600, 3500, 3400):
        runs.append(
            (
                add_run(
                    "t_deploy",
                    "deploy-bot",
                    "released" if offset != 3400 else "blocked",
                    "spawn_failed" if offset != 3400 else "gave_up",
                    now - offset,
                    now - offset,
                    None,
                    None,
                    "AWS_ACCESS_KEY_ID not set in deploy-bot env",
                ),
                "gave_up" if offset == 3400 else "spawn_failed",
            )
        )
    conn.execute(
        "UPDATE tasks SET last_failure_error=?, consecutive_failures=3, max_retries=3 WHERE id='t_deploy'",
        ("AWS_ACCESS_KEY_ID not set in deploy-bot env",),
    )
    for run_id, kind in runs:
        conn.execute(
            "INSERT INTO task_events (task_id,run_id,kind,payload,created_at) VALUES (?,?,?,?,?)",
            ("t_deploy", run_id, kind, json.dumps({"error": "AWS_ACCESS_KEY_ID not set"}), now - 3400),
        )

    run1 = add_run(
        "t_migration",
        "backend-dev",
        "crashed",
        "crashed",
        now - 9000,
        now - 8700,
        None,
        None,
        "OOM kill at row 2.3M (process 99999 gone)",
    )
    run2 = add_run(
        "t_migration",
        "backend-dev",
        "done",
        "completed",
        now - 8600,
        now - 8100,
        "strategy: chunked with LIMIT + WHERE id > last_id",
        {"strategy": "chunked with LIMIT + WHERE id > last_id"},
    )
    conn.execute(
        "INSERT INTO task_events (task_id,run_id,kind,payload,created_at) VALUES (?,?,?,?,?)",
        ("t_migration", run1, "crashed", json.dumps({"error": "OOM kill"}), now - 8700),
    )
    conn.execute(
        "INSERT INTO task_events (task_id,run_id,kind,payload,created_at) VALUES (?,?,?,?,?)",
        ("t_migration", run2, "completed", json.dumps({"strategy": "chunked"}), now - 8100),
    )

    for tid, profile, minutes in [
        ("t_translate_fr", "translator", 240),
        ("t_transcribe_1", "transcriber", 300),
        ("t_transcribe_2", "transcriber", 270),
        ("t_pipeline_done", "reviewer", 120),
    ]:
        add_run(tid, profile, "done", "completed", now - minutes * 60, now - minutes * 60 + 60, f"{profile} completed the task.")
        conn.execute(
            "UPDATE tasks SET completed_at=?, started_at=? WHERE id=?",
            (now - minutes * 60 + 60, now - minutes * 60, tid),
        )


# ---------------------------------------------------------------------------
# Dashboard + Playwright
# ---------------------------------------------------------------------------

def ensure_frontend() -> None:
    dist = REPO_ROOT / "alice_cli" / "web_dist" / "index.html"
    if dist.exists():
        return
    print("Building dashboard frontend...")
    subprocess.run(["npm", "run", "build"], cwd=REPO_ROOT / "web", check=True)


def ensure_tui() -> None:
    dist = REPO_ROOT / "ui-tui" / "dist" / "entry.js"
    if dist.exists():
        return
    print("Building TUI bundle...")
    subprocess.run(["npm", "run", "build"], cwd=REPO_ROOT / "ui-tui", check=True)


def wait_for_dashboard(url: str, timeout: float = 45.0) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(url + "/", timeout=2) as resp:
                if resp.status == 200:
                    return
        except Exception:
            time.sleep(0.4)
    raise RuntimeError(f"dashboard did not become ready at {url}")


def start_dashboard(home: Path, port: int) -> subprocess.Popen:
    env = os.environ.copy()
    env["ALICE_HOME"] = str(home)
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "alice_cli.main",
            "dashboard",
            "--no-open",
            "--port",
            str(port),
            "--skip-build",
        ],
        cwd=REPO_ROOT,
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.STDOUT,
    )
    wait_for_dashboard(f"http://127.0.0.1:{port}")
    return proc


def zoom_board(page) -> None:
    page.evaluate(
        """() => {
          const el = document.querySelector('.alice-kanban-columns');
          if (el) el.style.zoom = '0.68';
        }"""
    )


def capture(page, path: Path, *, full_page: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    page.screenshot(path=str(path), full_page=full_page)
    print(f"  wrote {path.relative_to(WEBSITE)}")


def capture_all(url: str) -> None:
    from playwright.sync_api import sync_playwright

    DASHBOARD_DIR.mkdir(parents=True, exist_ok=True)
    MODELS_DIR.mkdir(parents=True, exist_ok=True)
    KANBAN_DIR.mkdir(parents=True, exist_ok=True)

    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1280, "height": 720})

        def go(path: str, wait: int = 1200):
            page.goto(url + path, wait_until="networkidle")
            page.wait_for_timeout(wait)

        # Dashboard admin pages
        go("/sessions")
        capture(page, DASHBOARD_DIR / "admin-sessions.png")

        go("/channels")
        capture(page, DASHBOARD_DIR / "admin-channels.png")

        go("/config")
        capture(page, DASHBOARD_DIR / "admin-config.png")

        go("/mcp")
        capture(page, DASHBOARD_DIR / "admin-mcp.png")

        go("/webhooks")
        capture(page, DASHBOARD_DIR / "admin-webhooks.png")

        go("/pairing")
        capture(page, DASHBOARD_DIR / "admin-pairing.png")

        # Skills page (the hub search needs network; the installed grid is the
        # useful, deterministic view for docs).
        go("/skills")
        capture(page, DASHBOARD_DIR / "admin-skills-hub.png")

        # System page at three scroll positions
        go("/system")
        capture(page, DASHBOARD_DIR / "admin-system-top.png")
        page.get_by_role("heading", name="Skill curator").evaluate(
            "el => el.scrollIntoView({block: 'start'})"
        )
        page.wait_for_timeout(400)
        capture(page, DASHBOARD_DIR / "admin-system-curator.png")
        page.get_by_role("heading", name="Operations").evaluate(
            "el => el.scrollIntoView({block: 'start'})"
        )
        page.wait_for_timeout(400)
        capture(page, DASHBOARD_DIR / "admin-system-ops.png")

        # New shell hook modal
        page.get_by_role("button", name="NEW HOOK").click()
        page.wait_for_timeout(500)
        capture(page, DASHBOARD_DIR / "admin-hook-create.png")
        page.get_by_role("button", name="Close", exact=True).click()

        # Models
        go("/models")
        capture(page, MODELS_DIR / "overview.png")

        page.get_by_role("button", name="CHANGE").click()
        page.get_by_text("OpenRouter", exact=True).wait_for(timeout=15000)
        page.wait_for_timeout(500)
        capture(page, MODELS_DIR / "picker-dialog.png")
        page.get_by_role("button", name="Close", exact=True).click()

        page.get_by_role("button", name="CONFIGURE").nth(0).click()
        page.wait_for_timeout(500)
        capture(page, MODELS_DIR / "auxiliary-expanded.png")
        page.get_by_role("button", name="Close", exact=True).click()

        page.get_by_role("button", name="USE AS").click()
        page.wait_for_timeout(400)
        capture(page, MODELS_DIR / "use-as-dropdown.png")

        # Kanban (1920 viewport, board zoomed so all columns fit)
        kpage = browser.new_page(viewport={"width": 1920, "height": 1200})

        def kgo(wait: int = 2000):
            kpage.goto(url + "/kanban", wait_until="networkidle")
            kpage.wait_for_timeout(wait)
            zoom_board(kpage)
            kpage.wait_for_timeout(400)

        kgo()
        capture(kpage, KANBAN_DIR / "01-board-overview.png")

        kgo()
        kpage.get_by_text("Lanes by profile", exact=True).click()
        kpage.wait_for_timeout(500)
        capture(kpage, KANBAN_DIR / "02-board-flat.png")

        kgo()
        kpage.get_by_text("Design auth schema", exact=True).click()
        kpage.wait_for_timeout(600)
        capture(kpage, KANBAN_DIR / "03-drawer-schema-task.png")

        kgo()
        kpage.get_by_text("Implement password reset flow", exact=True).click()
        kpage.wait_for_timeout(600)
        kpage.get_by_text("Run history (2)", exact=False).scroll_into_view_if_needed()
        kpage.wait_for_timeout(400)
        capture(kpage, KANBAN_DIR / "04b-drawer-retry-history-scrolled.png")

        kgo()
        kpage.get_by_text("Migrate legacy sessions table", exact=True).click()
        kpage.wait_for_timeout(600)
        kpage.get_by_text("Run history (2)", exact=False).scroll_into_view_if_needed()
        kpage.wait_for_timeout(400)
        capture(kpage, KANBAN_DIR / "06-drawer-crash-recovery.png")

        kgo()
        kpage.get_by_placeholder("Filter cards…").fill("Transcribe")
        kpage.wait_for_timeout(700)
        capture(kpage, KANBAN_DIR / "07-fleet-transcribes.png")

        kgo()
        kpage.get_by_role("combobox").nth(1).click()
        kpage.get_by_role("option", name="auth-project").click()
        kpage.wait_for_timeout(700)
        capture(kpage, KANBAN_DIR / "08-pipeline-auth.png")

        kgo()
        kpage.get_by_text("Review password reset PR", exact=True).click()
        kpage.wait_for_timeout(600)
        capture(kpage, KANBAN_DIR / "09-drawer-pipeline-review.png")

        kgo()
        kpage.get_by_text("Transcribe Q3 customer call #4", exact=True).click()
        kpage.wait_for_timeout(600)
        capture(kpage, KANBAN_DIR / "10-drawer-in-flight.png")

        kgo()
        kpage.get_by_text("Deploy to staging (missing creds)", exact=True).click()
        kpage.wait_for_timeout(600)
        capture(kpage, KANBAN_DIR / "11-drawer-gave-up.png")

        # TUI/chat view (used by the landing page showcase)
        cpage = browser.new_page(viewport={"width": 1440, "height": 900})
        cpage.goto(url + "/chat?resume=s_refactor_auth", wait_until="networkidle")
        cpage.wait_for_timeout(7000)
        capture(cpage, DASHBOARD_DIR / "chat.png")

        browser.close()


def copy_to_landing(landing_img_dir: Path) -> None:
    """Mirror the PNGs the landing page uses into ``alice-web/public/img``."""
    if shutil.which("magick") is None and shutil.which("convert") is None:
        print("ImageMagick not found; skipping WebP copies.")
        return
    magick = shutil.which("magick") or shutil.which("convert")
    pairs = [
        (DASHBOARD_DIR, landing_img_dir / "dashboard"),
        (KANBAN_DIR, landing_img_dir / "kanban"),
    ]
    for src_dir, dst_dir in pairs:
        dst_dir.mkdir(parents=True, exist_ok=True)
        for src in sorted(src_dir.glob("*.png")):
            dst = dst_dir / (src.stem + ".webp")
            subprocess.run([magick, str(src), "-quality", "88", str(dst)], check=True)
            print(f"  wrote {dst}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=9137)
    parser.add_argument("--keep-home", action="store_true")
    parser.add_argument(
        "--landing-img-dir",
        type=Path,
        default=None,
        help="Optional alice-web/public/img directory to mirror WebP captures into.",
    )
    args = parser.parse_args()

    ensure_frontend()
    ensure_tui()
    home = Path(tempfile.mkdtemp(prefix="alice-docs-shots-"))
    print(f"Seeding {home} ...")
    seed_home(home)
    proc = start_dashboard(home, args.port)
    try:
        print(f"Capturing from http://127.0.0.1:{args.port} ...")
        capture_all(f"http://127.0.0.1:{args.port}")
        if args.landing_img_dir:
            print(f"Mirroring WebP captures into {args.landing_img_dir} ...")
            copy_to_landing(args.landing_img_dir)
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
        if args.keep_home:
            print(f"Kept temp home: {home}")
        else:
            shutil.rmtree(home, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
