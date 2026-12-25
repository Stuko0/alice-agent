"""The agent name in plan templates and identity stays Alice, never substituted."""

from __future__ import annotations

from pathlib import Path

from agent.prompt_builder import DEFAULT_AGENT_IDENTITY
from alice_cli.default_soul import DEFAULT_SOUL_MD

ROOT = Path(__file__).resolve().parents[2]


def test_plan_skill_header_is_alice_verbatim():
    text = (ROOT / "skills/software-development/plan/SKILL.md").read_text(encoding="utf-8")
    assert "> **For Alice:** Use subagent-driven-development skill to implement this plan task-by-task." in text
    assert "never substitute another name" in text
    assert "For Lydia" not in text
    docs = (ROOT / "website/docs/user-guide/skills/bundled/software-development/software-development-plan.md")
    assert "> **For Alice:** Use subagent-driven-development skill to implement this plan task-by-task." in docs.read_text(encoding="utf-8")


def test_identity_enforces_alice_name():
    for identity in (DEFAULT_AGENT_IDENTITY, DEFAULT_SOUL_MD):
        assert "Your name is Alice" in identity
        assert "never substitute another name" in identity
        assert "Lydia" in identity  # named as a legacy name to avoid, never to use
