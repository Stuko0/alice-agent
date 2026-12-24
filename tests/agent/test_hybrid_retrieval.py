"""A3.2: hybrid retrieval ranking and its lexical fallback."""

from agent.hybrid_retrieval import (
    bm25_rank,
    cosine,
    embedding_rank,
    hybrid_rank,
    reciprocal_rank_fusion,
    rerank_rows,
)


def _embedder(vectors):
    calls = []

    def embed(texts):
        calls.append(list(texts))
        return vectors

    return embed, calls


def test_bm25_prefers_the_matching_document():
    documents = [("a", "deploy the docker image"), ("b", "write a haiku"), ("c", "docker compose up")]

    ranked = bm25_rank("docker deploy", documents)

    assert ranked[0][0] == "a"
    assert set(doc for doc, score in ranked if score > 0) == {"a", "c"}


def test_cosine_handles_orthogonal_and_degenerate_vectors():
    assert cosine([1, 0], [1, 0]) == 1
    assert cosine([1, 0], [0, 1]) == 0
    assert cosine([], [1]) == 0
    assert cosine([0, 0], [1, 1]) == 0


def test_embedding_rank_orders_by_similarity():
    documents = [("a", "docker deploy"), ("b", "poem")]
    embed, calls = _embedder([[1.0, 0.0], [1.0, 0.0], [0.0, 1.0]])

    ranked = embedding_rank("docker", documents, embed)

    assert [doc for doc, _ in ranked] == ["a", "b"]
    assert calls[0][0] == "docker"


def test_embedding_rank_returns_none_when_the_embedder_fails():
    def broken(_texts):
        raise RuntimeError("no embeddings here")

    assert embedding_rank("q", [("a", "x")], broken) is None


def test_rrf_fuses_by_position_not_raw_score():
    lexical = [("a", 100.0), ("b", 1.0)]
    semantic = [("b", 0.99), ("a", 0.01)]

    fused = reciprocal_rank_fusion([lexical, semantic])

    # Both appear first once; tie broken by id.
    assert {doc for doc, _ in fused} == {"a", "b"}
    assert fused[0][1] == fused[1][1]


def test_hybrid_rank_falls_back_to_lexical_without_embeddings():
    documents = [("a", "docker deploy"), ("b", "poem")]

    rows = hybrid_rank("docker", documents)

    assert rows[0]["id"] == "a"
    assert {row["source"] for row in rows} == {"lexical"}


def test_hybrid_rank_uses_embeddings_when_available():
    documents = [("a", "docker deploy"), ("b", "poem")]
    embed, _ = _embedder([[1.0, 0.0], [0.0, 1.0], [1.0, 0.0]])

    rows = hybrid_rank("docker", documents, embed=embed)

    assert rows[0]["id"] == "a"
    assert {row["source"] for row in rows} == {"hybrid"}


def test_hybrid_rank_falls_back_when_the_embedder_raises():
    def broken(_texts):
        raise RuntimeError("down")

    rows = hybrid_rank("docker", [("a", "docker deploy"), ("b", "poem")], embed=broken)

    assert {row["source"] for row in rows} == {"lexical"}


def test_rerank_rows_preserves_fts_order_without_an_embedder():
    rows = [{"id": 2, "snippet": "b"}, {"id": 1, "snippet": "a"}]

    assert rerank_rows(rows, "anything") == rows


def test_rerank_rows_reorders_with_embeddings():
    rows = [{"id": 2, "snippet": "poem"}, {"id": 1, "snippet": "docker deploy"}]
    embed, _ = _embedder([[1.0, 0.0], [1.0, 0.0], [0.0, 1.0]])

    ranked = rerank_rows(rows, "docker", embed=embed)

    assert [row["id"] for row in ranked] == [1, 2]
