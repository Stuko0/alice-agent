"""A7.2: session_search re-ranks FTS rows when an embedder is registered."""

from agent import hybrid_retrieval as hr
from tools.session_search_tool import _rerank_discovery


def rows():
    return [
        {"id": 1, "snippet": "a poem about the sea"},
        {"id": 2, "snippet": "notes on kubernetes"},
        {"id": 3, "snippet": "docker deploy steps"},
        {"id": 4, "snippet": "a random fact"},
    ]


def semantic_embed(texts):
    out = []
    for text in texts:
        lowered = text.lower()
        if any(word in lowered for word in ("docker", "container", "deploy", "orchestration")):
            out.append([1.0, 0.0])
        elif "poem" in lowered:
            out.append([0.0, 1.0])
        elif "kubernetes" in lowered:
            out.append([0.4, 0.9])
        else:
            out.append([0.6, 0.8])
    return out


def test_no_provider_keeps_the_fts_order(monkeypatch):
    hr.reset_embedding_provider()
    monkeypatch.setattr("agent.embedding_provider.build_embedding_provider", lambda: None)

    assert _rerank_discovery(rows(), "container orchestration") == rows()


def test_semantic_provider_reorders():
    hr.set_embedding_provider(semantic_embed)
    try:
        out = _rerank_discovery(rows(), "container orchestration")
    finally:
        hr.reset_embedding_provider()

    assert [row["id"] for row in out][0] == 3
    assert [row["id"] for row in out] != [row["id"] for row in rows()]


def test_failing_provider_falls_back_to_the_fts_order():
    def broken(_texts):
        raise RuntimeError("embedding backend down")

    hr.set_embedding_provider(broken)
    try:
        assert _rerank_discovery(rows(), "docker") == rows()
    finally:
        hr.reset_embedding_provider()
