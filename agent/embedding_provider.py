"""Embedding provider wiring for hybrid retrieval (RSI atom A7.1).

``hybrid_retrieval`` already knows how to fuse embeddings with BM25; until now
nothing ever produced embeddings. This module connects the optional
``auxiliary.embedding`` config to that hook, with two cost controls:

* a **disk cache** keyed by (namespace, sha256(text)) so the same memory entry
  or session snippet is never embedded twice, and
* a **graceful fallback**: no config, no credentials or a failing client simply
  leaves the provider unset, and retrieval stays lexical.

No new dependencies: it reuses the auxiliary OpenAI-compatible client.
"""

from __future__ import annotations

import hashlib
import json
import logging
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from alice_constants import get_alice_home

logger = logging.getLogger(__name__)

CACHE_LIMIT = 2000


def embedding_cache_path() -> Path:
    return get_alice_home() / "state" / "embeddings.db"


class EmbeddingCache:
    """Small SQLite cache: (namespace, text hash) → vector JSON."""

    def __init__(self, path: Optional[Path] = None, namespace: str = "", limit: int = CACHE_LIMIT):
        self.path = Path(path) if path else embedding_cache_path()
        self.namespace = str(namespace or "")
        self.limit = max(1, int(limit))
        self._lock = threading.Lock()
        self._memory: Dict[str, List[float]] = {}
        self._ensure_schema()

    @staticmethod
    def key_for(text: str) -> str:
        return hashlib.sha256(str(text).encode("utf-8", "ignore")).hexdigest()

    def _connect(self) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.path, timeout=10)
        connection.execute(
            "CREATE TABLE IF NOT EXISTS embeddings ("
            "namespace TEXT NOT NULL, key TEXT NOT NULL, vector TEXT NOT NULL, "
            "created_at REAL NOT NULL, PRIMARY KEY(namespace, key))"
        )
        return connection

    def _ensure_schema(self) -> None:
        with self._lock:
            connection = self._connect()
            try:
                connection.commit()
            finally:
                connection.close()

    def get(self, text: str) -> Optional[List[float]]:
        key = self.key_for(text)
        if key in self._memory:
            return self._memory[key]

        with self._lock:
            try:
                connection = self._connect()
                try:
                    row = connection.execute(
                        "SELECT vector FROM embeddings WHERE namespace = ? AND key = ?",
                        (self.namespace, key),
                    ).fetchone()
                finally:
                    connection.close()
            except sqlite3.Error:
                return None

        if not row:
            return None

        try:
            vector = json.loads(row[0])
        except (TypeError, ValueError):
            return None

        if isinstance(vector, list):
            self._memory[key] = [float(value) for value in vector]
            return self._memory[key]

        return None

    def put(self, text: str, vector: Sequence[float]) -> None:
        key = self.key_for(text)
        values = [float(value) for value in vector]

        # Mirror the disk cap in memory (insertion order ≈ age).
        self._memory.pop(key, None)
        self._memory[key] = values
        while len(self._memory) > self.limit:
            self._memory.pop(next(iter(self._memory)))

        with self._lock:
            try:
                connection = self._connect()
                try:
                    connection.execute(
                        "INSERT OR REPLACE INTO embeddings (namespace, key, vector, created_at) "
                        "VALUES (?, ?, ?, ?)",
                        (self.namespace, key, json.dumps(values), time.time()),
                    )
                    count = connection.execute(
                        "SELECT COUNT(*) FROM embeddings WHERE namespace = ?", (self.namespace,)
                    ).fetchone()[0]
                    excess = int(count) - self.limit
                    if excess > 0:
                        connection.execute(
                            "DELETE FROM embeddings WHERE rowid IN ("
                            "SELECT rowid FROM embeddings WHERE namespace = ? "
                            "ORDER BY created_at ASC LIMIT ?)",
                            (self.namespace, excess),
                        )
                    connection.commit()
                finally:
                    connection.close()
            except sqlite3.Error as exc:
                logger.debug("embedding cache write failed: %s", exc)


def cached_embedder(embed: Any, cache: EmbeddingCache) -> Any:
    """Wrap an embedder so each text is embedded at most once."""

    def wrapped(texts: Sequence[str]) -> List[List[float]]:
        text_list = [str(text) for text in texts]
        missing = [text for text in text_list if cache.get(text) is None]

        if missing:
            vectors = list(embed(missing))

            if len(vectors) != len(missing):
                raise ValueError(
                    f"embedder returned {len(vectors)} vectors for {len(missing)} inputs"
                )

            for text, vector in zip(missing, vectors):
                cache.put(text, vector)

        return [cache.get(text) or [] for text in text_list]

    return wrapped


def client_embedder(client: Any, model: str, *, batch_size: int = 64) -> Any:
    """OpenAI-compatible embeddings call (``client.embeddings.create``)."""

    def embed(texts: Sequence[str]) -> List[List[float]]:
        vectors: List[List[float]] = []
        text_list = list(texts)

        for index in range(0, len(text_list), max(1, batch_size)):
            batch = text_list[index : index + batch_size]
            response = client.embeddings.create(model=model, input=batch)
            vectors.extend([list(item.embedding) for item in response.data])

        return vectors

    return embed


def build_embedding_provider(
    *,
    client: Any = None,
    model: Optional[str] = None,
    cache_path: Optional[Path] = None,
    namespace: Optional[str] = None,
) -> Optional[Any]:
    """Resolve the configured embedder, or None to keep lexical retrieval.

    Tests inject ``client``/``model``/``cache_path``; production passes nothing
    and reads ``auxiliary.embedding`` through the auxiliary client.
    """
    if client is None:
        try:
            from agent.auxiliary_client import get_text_auxiliary_client

            client, _default_model = get_text_auxiliary_client("embedding")
        except Exception as exc:  # noqa: BLE001 - no embeddings is a valid state
            logger.debug("embedding provider unavailable: %s", exc)
            return None

        # Only an explicitly configured embedding model is trusted: the aux
        # client falls back to the chat model, which cannot produce embeddings.
        if not model:
            try:
                from alice_cli.config import load_config

                embedding_cfg = (load_config().get("auxiliary") or {}).get("embedding") or {}
                model = str(embedding_cfg.get("model") or "") or None
            except Exception:  # noqa: BLE001
                model = None

    if client is None or not model:
        return None

    base_url = str(getattr(client, "base_url", "") or "")
    cache = EmbeddingCache(
        path=cache_path,
        namespace=namespace or f"{base_url}|{model}",
    )

    return cached_embedder(client_embedder(client, str(model)), cache)
