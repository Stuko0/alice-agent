"""Invariant tests for the generated wiki drift index."""

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "generate_wiki.py"
OUT = ROOT / "website" / "docs" / "reference" / "generated-wiki-index.md"


def _load():
    spec = importlib.util.spec_from_file_location("generate_wiki_test", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_wiki_generator_is_deterministic_and_committed():
    mod = _load()
    rendered = mod.render()
    assert OUT.read_text(encoding="utf-8") == rendered


def test_wiki_index_covers_live_definitions():
    from toolsets import TOOLSETS
    from alice_cli.mcp_catalog import list_catalog
    from alice_cli.presets import load_presets

    text = OUT.read_text(encoding="utf-8")
    assert "This page is **generated**" in text
    for name in sorted(TOOLSETS):
        assert f"| `{name}` |" in text
    for entry in list_catalog():
        assert f"| `{entry.name}` |" in text
    for pid in load_presets():
        assert f"| `{pid}` |" in text
