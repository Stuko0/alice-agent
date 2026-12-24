"""A3.1: memory tool actions `compact` and `apply_compaction`."""

import json
from pathlib import Path

import pytest

from tools.memory_tool import MemoryStore, memory_tool


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setenv("ALICE_HOME", str(tmp_path))
    s = MemoryStore()
    s.load_from_disk()
    return s


def _payload(raw):
    return json.loads(raw)


def test_compact_reports_duplicates_and_writes_nothing(store):
    store.add("memory", "User prefers concise answers")
    store.add("memory", "User prefers concise answers.")
    store.add("memory", "Deploy with docker")

    before = store._entries_for("memory")
    report = _payload(memory_tool(action="compact", target="memory", store=store))

    assert report["entries"] == 3
    assert len(report["duplicate_clusters"]) == 1
    assert report["duplicate_clusters"][0]["keep"] == "User prefers concise answers"
    assert store._entries_for("memory") == before


def test_apply_compaction_removes_the_approved_duplicate(store):
    store.add("memory", "User prefers concise answers")
    store.add("memory", "User prefers concise answers.")
    store.add("memory", "Deploy with docker")

    result = _payload(
        memory_tool(
            action="apply_compaction",
            target="memory",
            merges=[{"keep": "User prefers concise answers", "remove": ["User prefers concise answers."]}],
            store=store,
        )
    )

    assert result["success"] is True
    assert store._entries_for("memory") == ["User prefers concise answers", "Deploy with docker"]


def test_apply_compaction_rejects_unknown_entries_without_writing(store):
    store.add("memory", "a fact")

    result = _payload(
        memory_tool(
            action="apply_compaction",
            target="memory",
            merges=[{"keep": "missing", "remove": ["a fact"]}],
            store=store,
        )
    )

    assert result["success"] is False
    assert store._entries_for("memory") == ["a fact"]


def test_apply_compaction_requires_merges(store):
    result = _payload(memory_tool(action="apply_compaction", target="memory", store=store))

    assert result["success"] is False


def test_search_ranks_entries_with_the_lexical_fallback(store):
    store.add("memory", "Deploy with docker compose")
    store.add("memory", "User likes haikus")

    result = _payload(memory_tool(action="search", target="memory", query="docker", store=store))

    assert result["success"] is True
    assert result["results"][0]["entry"] == "Deploy with docker compose"
    assert result["results"][0]["source"] == "lexical"


def test_search_uses_embeddings_when_a_provider_is_registered(store):
    from agent import hybrid_retrieval as hr

    store.add("memory", "Deploy with docker compose")
    store.add("memory", "User likes haikus")
    hr.set_embedding_provider(
        lambda texts: [[1.0, 0.0] if "docker" in t else [0.0, 1.0] for t in texts]
    )
    try:
        result = _payload(memory_tool(action="search", target="memory", query="deploy", store=store))
    finally:
        hr.set_embedding_provider(None)

    assert result["results"][0]["source"] == "hybrid"
    assert result["results"][0]["entry"] == "Deploy with docker compose"


def _semantic_embed(texts):
    """Meaning-based vectors: docker/container/deploy vs poem/notes."""
    out = []
    for text in texts:
        lowered = text.lower()
        if any(word in lowered for word in ("docker", "container", "deploy", "orchestration")):
            out.append([1.0, 0.0])
        elif "haiku" in lowered:
            out.append([0.0, 1.0])
        elif "kubernetes" in lowered:
            out.append([0.4, 0.9])
        else:
            out.append([0.6, 0.8])
    return out


def test_search_finds_a_paraphrase_that_lexical_misses(store):
    from agent import hybrid_retrieval as hr

    # No shared tokens with "container orchestration": lexical rank is insertion
    # order, so the poem comes first.
    store.add("memory", "User likes haikus")
    store.add("memory", "Notes about kubernetes")
    store.add("memory", "Deploy with docker compose")
    store.add("memory", "A random fact")

    lexical = _payload(memory_tool(action="search", target="memory", query="container orchestration", store=store))
    assert [row["entry"] for row in lexical["results"]][0] == "User likes haikus"

    hr.set_embedding_provider(_semantic_embed)
    try:
        semantic = _payload(
            memory_tool(action="search", target="memory", query="container orchestration", store=store)
        )
    finally:
        hr.set_embedding_provider(None)

    assert semantic["results"][0]["entry"] == "Deploy with docker compose"
    assert semantic["results"][0]["source"] == "hybrid"
