"""Tests for profile-local wiki generation from the learning graph."""

import json
from pathlib import Path

from alice_cli.wiki import build_wiki, render_wiki


def test_build_wiki_is_profile_scoped_and_omits_raw_memory_bodies(tmp_path, monkeypatch):
    monkeypatch.setenv("ALICE_HOME", str(tmp_path))
    (tmp_path / "skills" / "creative" / "demo-skill").mkdir(parents=True)
    (tmp_path / "skills" / "creative" / "demo-skill" / "SKILL.md").write_text(
        "---\nname: demo-skill\ndescription: \"Demo learned skill.\"\nauthor: Alice\n---\n\n# Demo\n",
        encoding="utf-8",
    )
    (tmp_path / "skills" / ".usage.json").write_text(
        json.dumps({"demo-skill": {"use_count": 3, "created_by": "agent"}}), encoding="utf-8"
    )
    (tmp_path / "memories").mkdir()
    (tmp_path / "memories" / "MEMORY.md").write_text(
        "# Prefers concise docs\n§\n# SECRET_API_KEY=do-not-leak-123\n", encoding="utf-8"
    )
    report = build_wiki(tmp_path)
    assert report["wiki_dir"] == str(tmp_path / "wiki")
    assert set(report["pages"]) == {"graph.json", "index.md", "llms.txt", "memories.md", "skills.md"}
    assert report["learned_skills"] >= 1
    assert report["memory_nodes"] >= 1

    skills_md = (tmp_path / "wiki" / "skills.md").read_text(encoding="utf-8")
    memories_md = (tmp_path / "wiki" / "memories.md").read_text(encoding="utf-8")
    assert "demo-skill" in skills_md
    assert "Prefers concise docs" in memories_md
    assert "do-not-leak-123" not in memories_md
    assert "do-not-leak-123" not in (tmp_path / "wiki" / "index.md").read_text(encoding="utf-8")
    assert "do-not-leak-123" not in (tmp_path / "wiki" / "graph.json").read_text(encoding="utf-8")
    # Idempotent output
    first = {p.name: p.read_text(encoding="utf-8") for p in (tmp_path / "wiki").iterdir()}
    build_wiki(tmp_path)
    second = {p.name: p.read_text(encoding="utf-8") for p in (tmp_path / "wiki").iterdir()}
    assert first == second


def test_render_wiki_backlinks():
    graph = {
        "nodes": [
            {"id": "alpha", "kind": "skill", "category": "creative", "useCount": 2,
             "state": "active", "pinned": False},
            {"id": "beta", "kind": "skill", "category": "research", "useCount": 1,
             "state": "active", "pinned": True},
        ],
        "edges": [{"source": "beta", "target": "alpha"}],
        "memory": [],
    }
    pages = render_wiki(graph)
    assert "[beta](skills.md#beta)" in pages["skills.md"]
    assert "## alpha" in pages["skills.md"]
    assert json.loads(pages["graph.json"])["edges"] == [{"source": "beta", "target": "alpha"}]


def test_wiki_parser_exists():
    import argparse
    from alice_cli.subcommands.wiki import build_wiki_parser
    parser = argparse.ArgumentParser()
    build_wiki_parser(parser.add_subparsers())
    assert parser.parse_args(["wiki", "--json"]).json is True
