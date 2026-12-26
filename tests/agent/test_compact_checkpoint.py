"""Compact-mode sidecar checkpoints (F0–F4).

A character-capped endpoint trims history aggressively; the checkpoint keeps
goal/progress/next steps in a small Markdown file under `ALICE_HOME` and
injects a byte-stable block into the first user API message so prompt caching
survives every API call within a turn.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from agent import compact_checkpoint as cc
from agent.request_budget import fit_messages_to_char_budget


@pytest.fixture
def home(tmp_path, monkeypatch):
    h = tmp_path / ".alice"
    h.mkdir()
    monkeypatch.setenv("ALICE_HOME", str(h))
    return h


def _messages():
    return [
        {"role": "system", "content": "You are Alice Agent."},
        {"role": "user", "content": "Implementar fases 2 a 6 del plan clinic"},
        {"role": "assistant", "content": "", "tool_calls": [
            {"id": "c1", "type": "function",
             "function": {"name": "patch", "arguments": "{}"}}
        ]},
        {"role": "tool", "tool_call_id": "c1", "tool_name": "patch",
         "content": json.dumps({"success": True, "path": "docs/USER_GUIDE.md"})},
        {"role": "assistant", "content": "Avancé fase 2."},
    ]


def test_checkpoint_path_is_profile_aware(home):
    path = cc.checkpoint_path("session/with:weird chars", home)
    assert path.parent == home / "checkpoints"
    assert path.name == "session_with_weird_chars.md"


def test_build_and_refresh_carry_goal_progress_next(home):
    agent = SimpleNamespace(
        session_id="s1",
        cwd="/work/clinic",
        todos=SimpleNamespace(format_for_injection=lambda: "[>] Fase 3: migraciones\n[ ] Fase 4: seed"),
    )
    msgs = _messages()
    text = cc.refresh_checkpoint("s1", msgs, agent=agent, alice_home=home, max_chars=1200)

    assert (home / "checkpoints" / "s1.md").read_text(encoding="utf-8") == text
    assert "## Goal" in text and "Implementar fases 2 a 6" in text
    assert "patch: docs/USER_GUIDE.md" in text
    assert "Fase 3: migraciones" in text
    assert "cwd: /work/clinic" in text
    assert "revision: 1" in text

    # Next turn: Goal and Next carry forward even if history is trimmed away.
    text2 = cc.build_checkpoint("s1", [msgs[0], msgs[1]], agent=agent, alice_home=home)
    assert "revision: 2" in text2
    assert "patch: docs/USER_GUIDE.md" in text2
    assert "Fase 3: migraciones" in text2


def test_checkpoint_pulls_next_step_from_active_plan(home, tmp_path):
    plan_dir = tmp_path / "project" / ".alice" / "plans"
    plan_dir.mkdir(parents=True)
    (plan_dir / "clinic-plan.md").write_text(
        "# Plan\n\n## Tasks\n- [x] Fase 1\n- [ ] Fase 2: aplicar migraciones clinic\n- [ ] Fase 3: seed\n",
        encoding="utf-8",
    )
    agent = SimpleNamespace(session_id="s2", cwd=str(tmp_path / "project"))
    text = cc.build_checkpoint(
        "s2",
        [{"role": "user", "content": "Implementar el plan clinic"}],
        agent=agent,
        alice_home=home,
    )
    assert "Fase 2: aplicar migraciones clinic" in text


def test_checkpoint_respects_max_chars(home):
    msgs = _messages()
    text = cc.build_checkpoint("s1", msgs, alice_home=home, max_chars=400)
    assert len(text) <= 400
    for heading in ("## Goal", "## Progress", "## Next", "## Constraints"):
        assert heading in text


def test_injection_is_byte_stable_and_keeps_role_alternation(home):
    agent = SimpleNamespace(
        _lean_prompt=True,
        max_request_chars=16000,
        session_id="s1",
        _compact_checkpoint_text=cc.build_checkpoint("s1", _messages(), alice_home=home),
    )
    api_messages = [{"role": "system", "content": "sys"}, *_messages()[1:]]
    tools = [{"type": "function", "function": {"name": "patch", "description": "d" * 300, "parameters": {}}}]

    first = cc.inject_compact_checkpoint(agent, api_messages, tools)
    second = cc.inject_compact_checkpoint(agent, api_messages, tools)

    assert first is api_messages and second is api_messages
    assert api_messages[1]["content"] == second[1]["content"]  # byte-stable, idempotent
    assert cc.render_checkpoint_block(agent._compact_checkpoint_text) in api_messages[1]["content"]
    roles = [m["role"] for m in api_messages]
    assert "tool" not in roles[:2]
    # No synthetic user message added mid-loop.
    assert len(api_messages) == len(_messages())


def test_no_user_tail_is_left_unchanged_to_preserve_role_alternation(home):
    """Tool-only tails `[system, assistant(tool_calls), tool]` have no user
    anchor to carry the checkpoint. Injecting a synthetic user message mid-loop
    would violate the strict role-alternation invariant, and mutating the
    system prompt would break caching — so injection is a safe no-op here.
    The checkpoint file itself is still written for the next turn.
    """
    agent = SimpleNamespace(
        _lean_prompt=True,
        max_request_chars=16000,
        session_id="s1",
        _compact_checkpoint_text=cc.refresh_checkpoint("s1", _messages(), alice_home=home),
    )
    tail = [
        {"role": "system", "content": "sys"},
        {"role": "assistant", "content": "", "tool_calls": [
            {"id": "c1", "type": "function", "function": {"name": "read_file", "arguments": "{}"}}
        ]},
        {"role": "tool", "tool_call_id": "c1", "content": "ok"},
    ]
    before = [m.copy() for m in tail]
    assert cc.inject_compact_checkpoint(agent, tail) is tail
    assert tail == before
    assert (home / "checkpoints" / "s1.md").read_text(encoding="utf-8").startswith("# Checkpoint")


def test_injection_survives_budget_fitting_without_orphan_tools(home):
    agent = SimpleNamespace(
        _lean_prompt=True,
        max_request_chars=16000,
        session_id="s1",
        _compact_checkpoint_text=cc.build_checkpoint("s1", _messages(), alice_home=home),
    )
    tools = [{"type": "function", "function": {"name": n, "description": "d" * 300, "parameters": {}}}
             for n in ("patch", "read_file", "search_files", "write_file")]
    fitted, _ = fit_messages_to_char_budget(_messages(), 16000, tools)
    cc.inject_compact_checkpoint(agent, fitted, tools)

    assert cc.render_checkpoint_block(agent._compact_checkpoint_text) in fitted[1]["content"]
    avail, resolved = set(), set()
    for m in fitted:
        if m["role"] == "assistant":
            avail |= {c["id"] for c in (m.get("tool_calls") or [])}
        elif m["role"] == "tool":
            resolved.add(m.get("tool_call_id"))
    assert avail == resolved
