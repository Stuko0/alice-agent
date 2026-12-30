"""Profile-local wiki generated from Alice's learning graph (never published).

Reuses ``agent/learning_graph.py`` (learned skills + memory cards + edges) and
writes Markdown + llms.txt + graph.json under ``$ALICE_HOME/wiki/``. All paths
are profile-aware via ``get_alice_home()``; no secret values or raw memory
contents are written to the Markdown indexes.
"""

from __future__ import annotations

import json
import re
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict

from alice_constants import display_alice_home, get_alice_home

WIKI_DIR = "wiki"
SECRET_RE = re.compile(
    r"(?i)(sk-[A-Za-z0-9]{16,}|ghp_[A-Za-z0-9]{16,}|AKIA[0-9A-Z]{16}|"
    r"(?:api_key|token|password|secret)\s*[:=]\s*\S+)"
)


def _safe(text: Any) -> str:
    return SECRET_RE.sub("<redacted>", str(text or ""))


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9-]+", "-", str(text).lower()).strip("-") or "item"


def render_wiki(graph: Dict[str, Any]) -> Dict[str, str]:
    nodes = graph.get("nodes") or []
    edges = graph.get("edges") or []
    skills = [n for n in nodes if n.get("kind") == "skill"]
    memories = [n for n in nodes if n.get("kind") == "memory"]
    incoming: Dict[str, list[str]] = defaultdict(list)
    outgoing: Dict[str, list[str]] = defaultdict(list)
    for e in edges:
        src, dst = str(e.get("source") or ""), str(e.get("target") or "")
        if src and dst:
            outgoing[src].append(dst)
            incoming[dst].append(src)

    index = [
        "# Alice wiki (profile-local)", "",
        "Generated offline from `agent/learning_graph.py`. Never auto-published.",
        "",
        f"- Learned skills: **{len(skills)}**",
        f"- Memory nodes: **{len(memories)}**",
        f"- Edges: **{len(edges)}**",
        "",
        "## Pages",
        "- [skills.md](skills.md) — learned skills, usage and backlinks",
        "- [memories.md](memories.md) — memory node titles and links (no raw contents)",
        "- [graph.json](graph.json) — full machine-readable learning graph",
        "- [llms.txt](llms.txt) — curated index for agent consumption",
        "",
    ]

    skill_lines = ["# Learned skills", "", "Profile-local; generated from the learning graph.", ""]
    for node in sorted(skills, key=lambda n: str(n.get("id") or "")):
        name = str(node.get("id") or "unknown")
        skill_lines += [
            f"## {name}", "",
            f"- Category: {node.get('category') or 'uncategorized'}",
            f"- Uses: {node.get('useCount') or 0}",
            f"- State: {node.get('state') or 'active'}",
            f"- Pinned: {bool(node.get('pinned'))}",
            f"- Backlinks: {', '.join(f'[{s}](skills.md#{_slug(s)})' for s in sorted(set(incoming.get(name, [])))) or 'none'}",
            f"- Links to: {', '.join(f'[{t}](skills.md#{_slug(t)})' for t in sorted(set(outgoing.get(name, [])))) or 'none'}",
            "",
        ]

    memory_lines = ["# Memory nodes", "",
                    "Titles and links only — raw memory contents are intentionally omitted.", ""]
    for node in sorted(memories, key=lambda n: str(n.get("id") or "")):
        mid = str(node.get("id") or "unknown")
        memory_lines.append(
            f"- `{mid}` — {_safe(node.get('label'))} "
            f"(source: {node.get('memorySource') or 'unknown'}, "
            f"backlinks: {len(incoming.get(mid, []))})"
        )
    memory_lines.append("")

    # Persist a sanitized graph: drop raw memory bodies and redact labels.
    safe_graph = dict(graph)
    safe_nodes = []
    for node in nodes:
        clean = dict(node)
        if clean.get("kind") == "memory" and "label" in clean:
            clean["label"] = _safe(clean["label"])
        safe_nodes.append(clean)
    safe_graph["nodes"] = safe_nodes
    safe_graph["memory"] = [
        {k: (_safe(v) if k == "title" else v) for k, v in card.items() if k != "body"}
        for card in (graph.get("memory") or []) if isinstance(card, dict)
    ]

    llms = [
        "# Alice profile wiki", "",
        "> Profile-local knowledge index generated from the learning graph.",
        "",
        "- [Learned skills](skills.md)",
        "- [Memory nodes](memories.md)",
        "- [Graph JSON](graph.json)",
        "",
    ]

    return {
        "index.md": "\n".join(index),
        "skills.md": "\n".join(skill_lines),
        "memories.md": "\n".join(memory_lines),
        "llms.txt": "\n".join(llms),
        "graph.json": json.dumps(safe_graph, indent=2, ensure_ascii=False) + "\n",
    }


def build_wiki(home: Path | None = None) -> Dict[str, Any]:
    """Build the profile-local wiki; returns a summary without secrets."""
    from agent.learning_graph import build_learning_graph

    root = Path(home) if home else get_alice_home()
    graph = build_learning_graph()
    pages = render_wiki(graph)
    target = root / WIKI_DIR
    target.mkdir(parents=True, exist_ok=True)
    for name, content in pages.items():
        (target / name).write_text(content, encoding="utf-8")
    return {
        "home": str(root),
        "wiki_dir": str(target),
        "pages": sorted(pages),
        "learned_skills": sum(1 for n in graph.get("nodes", []) if n.get("kind") == "skill"),
        "memory_nodes": sum(1 for n in graph.get("nodes", []) if n.get("kind") == "memory"),
        "edges": len(graph.get("edges", [])),
        "display_home": display_alice_home(),
    }
