"""A7.1: embedding provider wiring with a disk cache and lexical fallback."""

import types
from pathlib import Path

import pytest

from agent import hybrid_retrieval as hr
from agent.embedding_provider import (
    EmbeddingCache,
    build_embedding_provider,
    cached_embedder,
    client_embedder,
)


class FakeEmbeddings:
    def __init__(self):
        self.calls = []

    def create(self, *, model, input):
        self.calls.append(list(input))
        return types.SimpleNamespace(
            data=[types.SimpleNamespace(embedding=[float(len(text)), 1.0]) for text in input]
        )


class FakeClient:
    base_url = "http://fake.local/v1"

    def __init__(self):
        self.embeddings = FakeEmbeddings()


def test_cache_hits_avoid_second_embedding_call(tmp_path):
    client = FakeClient()
    embedder = build_embedding_provider(
        client=client, model="text-embedding-test", cache_path=tmp_path / "emb.db"
    )

    first = embedder(["alpha", "beta"])
    second = embedder(["alpha"])

    assert first == [[5.0, 1.0], [4.0, 1.0]]
    assert second == [[5.0, 1.0]]
    assert client.embeddings.calls == [["alpha", "beta"]]


def test_cache_persists_across_instances(tmp_path):
    path = tmp_path / "emb.db"
    client = FakeClient()

    build_embedding_provider(client=client, model="m", cache_path=path)(["same text"])

    other_client = FakeClient()
    build_embedding_provider(client=other_client, model="m", cache_path=path)(["same text"])

    assert other_client.embeddings.calls == []


def test_cache_namespace_separates_models(tmp_path):
    path = tmp_path / "emb.db"
    first = FakeClient()
    second = FakeClient()

    build_embedding_provider(client=first, model="model-a", cache_path=path)(["x"])
    build_embedding_provider(client=second, model="model-b", cache_path=path)(["x"])

    assert second.embeddings.calls == [["x"]]


def test_cache_is_bounded(tmp_path):
    cache = EmbeddingCache(path=tmp_path / "emb.db", namespace="n", limit=2)

    for index in range(4):
        cache.put(f"text-{index}", [float(index)])

    assert cache.get("text-0") is None
    assert cache.get("text-3") == [3.0]


def test_embedder_mismatch_raises():
    cache = EmbeddingCache(path=Path("/tmp/opencode/never-written.db"), namespace="n")

    with pytest.raises(ValueError):
        cached_embedder(lambda texts: [[1.0]], cache)(["a", "b"])


def test_no_configured_model_keeps_retrieval_lexical(monkeypatch):
    client = FakeClient()
    monkeypatch.setattr(
        "agent.auxiliary_client.get_text_auxiliary_client", lambda task: (client, "chat-model")
    )
    monkeypatch.setattr("alice_cli.config.load_config", lambda: {"auxiliary": {"embedding": {"model": ""}}})

    assert build_embedding_provider() is None


def test_configured_model_builds_a_provider(monkeypatch, tmp_path):
    client = FakeClient()
    monkeypatch.setattr(
        "agent.auxiliary_client.get_text_auxiliary_client", lambda task: (client, "chat-model")
    )
    monkeypatch.setattr(
        "alice_cli.config.load_config",
        lambda: {"auxiliary": {"embedding": {"model": "text-embedding-test"}}},
    )
    monkeypatch.setattr("agent.embedding_provider.embedding_cache_path", lambda: tmp_path / "e.db")

    embedder = build_embedding_provider()

    assert embedder is not None
    assert embedder(["hello"]) == [[5.0, 1.0]]


def test_registration_and_fallback(monkeypatch):
    hr.reset_embedding_provider()
    monkeypatch.setattr("agent.embedding_provider.build_embedding_provider", lambda: None)

    assert hr.get_embedding_provider() is None

    fake = lambda texts: [[1.0] for _ in texts]  # noqa: E731
    hr.set_embedding_provider(fake)

    assert hr.get_embedding_provider() is fake

    # With no provider, ranking silently stays lexical.
    rows = hr.hybrid_rank("docker", [("a", "docker deploy")])
    assert {row["source"] for row in rows} == {"lexical"}

    hr.reset_embedding_provider()


def test_client_embedder_batches():
    client = FakeClient()
    embed = client_embedder(client, "m", batch_size=2)

    embed(["a", "b", "c"])

    assert client.embeddings.calls == [["a", "b"], ["c"]]
