"""Hybrid retrieval: lexical BM25 fused with optional embeddings (RSI A3.2).

FTS5 is a great first stage but a poor ranker on its own: exact-term BM25 misses
paraphrases. When an embedding provider is available we fuse both rankings with
reciprocal rank fusion (RRF); when it is not (the default, and every offline
surface), we fall back to lexical-only without changing behavior.

Pure and dependency-free: callers pass documents and, optionally, an
``embed(texts) -> list[list[float]]`` callable.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

Embedder = Callable[[Sequence[str]], Sequence[Sequence[float]]]


def tokenize(text: Any) -> List[str]:
    return re.findall(r"[a-z0-9_]+", str(text or "").lower())


def bm25_rank(
    query: str, documents: Sequence[Tuple[str, str]], *, k1: float = 1.5, b: float = 0.75
) -> List[Tuple[str, float]]:
    """Rank (id, text) documents against a query. Higher is better."""
    if not documents:
        return []

    doc_tokens = [tokenize(text) for _, text in documents]
    avg_len = (sum(len(tokens) for tokens in doc_tokens) / len(doc_tokens)) or 1.0
    doc_freq: Counter = Counter()

    for tokens in doc_tokens:
        for term in set(tokens):
            doc_freq[term] += 1

    total = len(doc_tokens)
    query_terms = tokenize(query)
    scores: Dict[str, float] = {}

    for (doc_id, _), tokens in zip(documents, doc_tokens):
        term_freq = Counter(tokens)
        length = len(tokens) or 1
        score = 0.0

        for term in query_terms:
            freq = term_freq.get(term, 0)

            if not freq:
                continue

            idf = math.log(1 + (total - doc_freq[term] + 0.5) / (doc_freq[term] + 0.5))
            score += idf * (freq * (k1 + 1)) / (
                freq + k1 * (1 - b + b * length / avg_len)
            )

        scores[str(doc_id)] = score

    return sorted(scores.items(), key=lambda item: (-item[1], item[0]))


def cosine(a: Sequence[float], b: Sequence[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0

    dot = sum(x * y for x, y in zip(a, b))
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(y * y for y in b))

    if not norm_a or not norm_b:
        return 0.0

    return dot / (norm_a * norm_b)


def embedding_rank(
    query: str,
    documents: Sequence[Tuple[str, str]],
    embed: Embedder,
) -> Optional[List[Tuple[str, float]]]:
    """Rank by cosine similarity, or None when the embedder is unavailable."""
    if not documents:
        return []

    try:
        vectors = list(embed([query] + [text for _, text in documents]))
    except Exception:  # noqa: BLE001 - fallback path, never fatal
        return None

    if len(vectors) != len(documents) + 1:
        return None

    query_vector = vectors[0]
    scored = [
        (str(doc_id), cosine(query_vector, vector))
        for (doc_id, _), vector in zip(documents, vectors[1:])
    ]

    return sorted(scored, key=lambda item: (-item[1], item[0]))


def reciprocal_rank_fusion(
    rankings: Sequence[Sequence[Tuple[str, float]]],
    *,
    k: int = 60,
    weights: Optional[Sequence[float]] = None,
) -> List[Tuple[str, float]]:
    """Fuse ranked lists by reciprocal rank (rank position, not raw score)."""
    fused: Dict[str, float] = {}

    for list_index, ranking in enumerate(rankings):
        weight = weights[list_index] if weights else 1.0

        for rank, (doc_id, _score) in enumerate(ranking):
            fused[str(doc_id)] = fused.get(str(doc_id), 0.0) + weight / (k + rank + 1)

    return sorted(fused.items(), key=lambda item: (-item[1], item[0]))


def hybrid_rank(
    query: str,
    documents: Sequence[Tuple[str, str]],
    *,
    embed: Optional[Embedder] = None,
    rrf_k: int = 60,
    weights: Tuple[float, float] = (1.0, 1.0),
) -> List[Dict[str, Any]]:
    """Rank documents lexically, fusing embeddings when they are available.

    Each row is ``{id, score, source}`` where source is ``hybrid`` or
    ``lexical`` (the fallback when no embedder is configured or it fails).
    """
    lexical = bm25_rank(query, documents)
    semantic = embedding_rank(query, documents, embed) if embed else None

    if semantic is None:
        return [
            {"id": doc_id, "score": round(score, 4), "source": "lexical"}
            for doc_id, score in lexical
        ]

    fused = reciprocal_rank_fusion([lexical, semantic], k=rrf_k, weights=list(weights))

    return [
        {"id": doc_id, "score": round(score, 6), "source": "hybrid"}
        for doc_id, score in fused
    ]


def rerank_rows(
    rows: Iterable[Dict[str, Any]],
    query: str,
    *,
    embed: Optional[Embedder] = None,
    text_key: str = "snippet",
    id_key: str = "id",
) -> List[Dict[str, Any]]:
    """Re-rank FTS rows in place-ish: same rows, hybrid order when possible.

    With no embedder (or one that fails) the incoming order is preserved, so
    existing FTS5 behavior is untouched.
    """
    row_list = [row for row in rows if isinstance(row, dict)]

    if not row_list or embed is None:
        return row_list

    by_id = {str(row.get(id_key)): row for row in row_list}
    documents = [(str(row.get(id_key)), str(row.get(text_key) or "")) for row in row_list]
    ranked = hybrid_rank(query, documents, embed=embed)

    if not ranked or ranked[0].get("source") != "hybrid":
        return row_list

    return [by_id[item["id"]] for item in ranked if item["id"] in by_id]


# ── Optional embedding provider ─────────────────────────────────────────────
# Nothing registers one by default (offline surfaces, no credentials), so every
# caller gets the lexical fallback unless a plugin/aux integration opts in.

_embedding_provider: Optional[Embedder] = None
_embedding_provider_resolved = False


def set_embedding_provider(provider: Optional[Embedder]) -> None:
    global _embedding_provider, _embedding_provider_resolved
    _embedding_provider = provider
    _embedding_provider_resolved = True


def reset_embedding_provider() -> None:
    """Forget the resolved provider (tests / config reloads)."""
    global _embedding_provider, _embedding_provider_resolved
    _embedding_provider = None
    _embedding_provider_resolved = False


def get_embedding_provider() -> Optional[Embedder]:
    """The configured embedder, resolved once; None keeps retrieval lexical."""
    global _embedding_provider, _embedding_provider_resolved

    if not _embedding_provider_resolved:
        _embedding_provider_resolved = True

        try:
            from agent.embedding_provider import build_embedding_provider

            _embedding_provider = build_embedding_provider()
        except Exception:  # noqa: BLE001 - optional capability
            _embedding_provider = None

    return _embedding_provider
