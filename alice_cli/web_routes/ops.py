"""Curator, learning-graph and diagnostics routes for the dashboard API.

Extracted from ``alice_cli/web_server.py`` with explicit dependency injection
(``RouteDeps``) instead of reaching into god-file globals. Additional route
domains should follow this pattern so ``web_server.py`` becomes a composer.
"""

from __future__ import annotations

import asyncio
from typing import Any, Optional

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from alice_cli.web_routes import RouteDeps


def register(app: FastAPI, deps: RouteDeps) -> None:
    #
    # The curator periodically reviews skills (archive stale, prune, pin).  The
    # dashboard surfaces its state and the pause/resume/run-now controls that
    # `alice curator` exposes.
    # ---------------------------------------------------------------------------


    @app.get("/api/curator")
    async def get_curator_status():
        try:
            from agent import curator
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"Curator unavailable: {exc}")
        try:
            state = curator.load_state()
        except Exception:
            state = {}
        return {
            "enabled": deps.safe_call(curator, "is_enabled", True),
            "paused": deps.safe_call(curator, "is_paused", False),
            "interval_hours": deps.safe_call(curator, "get_interval_hours", None),
            "last_run_at": state.get("last_run_at"),
            "min_idle_hours": deps.safe_call(curator, "get_min_idle_hours", None),
            "stale_after_days": deps.safe_call(curator, "get_stale_after_days", None),
            "archive_after_days": deps.safe_call(curator, "get_archive_after_days", None),
        }


    class CuratorPause(BaseModel):
        paused: bool


    @app.put("/api/curator/paused")
    async def set_curator_paused(body: CuratorPause):
        from agent import curator

        curator.set_paused(bool(body.paused))
        return {"ok": True, "paused": bool(body.paused)}


    @app.post("/api/curator/run")
    async def run_curator():
        """Trigger a curator review now (backgrounded; tail via action status)."""
        try:
            proc = deps.spawn_alice_action(["curator", "run"], "curator-run")
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"Failed to run curator: {exc}")
        return {"ok": True, "pid": proc.pid, "name": "curator-run"}


    @app.get("/api/learning/graph")
    async def get_learning_graph(profile: Optional[str] = None):
        """Learning graph payload for the desktop panel.

        Profile-scoped view of learned, non-base skills plus memory chunks, with
        graph links derived from skill relations and memory-skill overlap.
        """
        try:
            from agent.learning_graph import build_learning_graph

            with deps.profile_scope(profile):
                return build_learning_graph()
        except Exception:
            deps.logger.exception("GET /api/learning/graph failed")
            raise HTTPException(status_code=500, detail="Failed to build learning graph")


    class LearningNodeRef(BaseModel):
        id: str
        profile: Optional[str] = None


    class LearningNodeEdit(BaseModel):
        id: str
        content: str
        profile: Optional[str] = None


    @app.get("/api/learning/node")
    async def get_learning_node(id: str, profile: Optional[str] = None):
        """Current content of a journey node (skill SKILL.md or memory chunk), for an edit prefill."""
        from agent.learning_mutations import node_detail

        with deps.profile_scope(profile):
            res = node_detail(id)
        if not res.get("ok"):
            raise HTTPException(status_code=404, detail=res.get("message", "not found"))
        return res


    @app.delete("/api/learning/node")
    async def delete_learning_node(body: LearningNodeRef):
        """Delete a journey node — skills are archived (restorable), memories removed."""
        from agent.learning_mutations import delete_node

        with deps.profile_scope(body.profile):
            res = delete_node(body.id)
        if not res.get("ok"):
            raise HTTPException(status_code=400, detail=res.get("message", "delete failed"))
        return res


    @app.put("/api/learning/node")
    async def update_learning_node(body: LearningNodeEdit):
        """Rewrite a journey node's content (SKILL.md or memory chunk)."""
        from agent.learning_mutations import edit_node

        with deps.profile_scope(body.profile):
            res = edit_node(body.id, body.content)
        if not res.get("ok"):
            raise HTTPException(status_code=400, detail=res.get("message", "edit failed"))
        return res



    # ---------------------------------------------------------------------------
    # Diagnostics: prompt-size, support dump, debug upload, config migrate.
    # All produce text output, so they spawn background actions tailed via
    # /api/actions/<name>/status.
    # ---------------------------------------------------------------------------


    @app.post("/api/ops/prompt-size")
    async def run_prompt_size():
        try:
            proc = deps.spawn_alice_action(["prompt-size"], "prompt-size")
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"Failed: {exc}")
        return {"ok": True, "pid": proc.pid, "name": "prompt-size"}


    @app.post("/api/ops/dump")
    async def run_dump():
        try:
            proc = deps.spawn_alice_action(["dump"], "dump")
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"Failed: {exc}")
        return {"ok": True, "pid": proc.pid, "name": "dump"}


    @app.post("/api/ops/config-migrate")
    async def run_config_migrate():
        try:
            proc = deps.spawn_alice_action(["config", "migrate"], "config-migrate")
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"Failed: {exc}")
        return {"ok": True, "pid": proc.pid, "name": "config-migrate"}


    class DebugShareRequest(BaseModel):
        # Redaction is ON by default — force-mode scrubs credential-shaped tokens
        # out of log content before it leaves the machine. The toggle exists so an
        # operator who knows the logs are clean can opt out for fuller fidelity.
        redact: bool = True
        # Recent log lines included in the summary tail (full logs are separate).
        lines: int = 200


    @app.post("/api/ops/debug-share")
    async def run_debug_share_endpoint(body: DebugShareRequest | None = None):
        """Upload a redacted debug report + full logs and return the paste URLs.

        Unlike the other diagnostics actions (doctor, dump, prompt-size) this is
        *synchronous*: the whole point of ``debug share`` is the set of shareable
        URLs it produces, so we run the upload in a worker thread and return the
        structured ``{urls, failures, redacted, ...}`` payload directly. The
        dashboard renders those as real, copyable links instead of scraping a log
        tail. Pastes auto-delete after 6 hours (handled inside the share core).
        """
        from alice_cli.debug import build_debug_share

        req = body or DebugShareRequest()
        try:
            result = await asyncio.to_thread(
                build_debug_share,
                log_lines=max(1, min(int(req.lines), 5000)),
                redact=bool(req.redact),
            )
        except RuntimeError as exc:
            # Required summary-report upload failed (offline / paste service down).
            raise HTTPException(status_code=502, detail=f"Upload failed: {exc}")
        except Exception as exc:
            deps.logger.exception("debug share failed")
            raise HTTPException(status_code=500, detail=f"Failed: {exc}")

        return {
            "ok": True,
            "urls": result.urls,
            "failures": result.failures,
            "redacted": result.redacted,
            "auto_delete_seconds": result.auto_delete_seconds,
        }
