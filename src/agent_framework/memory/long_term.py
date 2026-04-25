from __future__ import annotations

import uuid
from typing import Any, Dict, List, Optional

import numpy as np

from agent_framework.memory.base import MemoryBackend
from agent_framework.memory.embeddings import EmbeddingFn, hash_embed


class InMemoryLongTermMemory(MemoryBackend):
    """Simple cosine-similarity store over embeddings (good for demos/tests)."""

    def __init__(
        self,
        embed: Optional[EmbeddingFn] = None,
        dim: int = 256,
        score_threshold: float = 0.0,
    ) -> None:
        if embed is None:

            async def _default_embed(text: str) -> List[float]:
                return await hash_embed(text, dim=dim)

            self._embed: EmbeddingFn = _default_embed
        else:
            self._embed = embed
        self._dim = dim
        self._score_threshold = score_threshold
        self._rows: List[Dict[str, Any]] = []

    async def add(self, content: str, metadata: Optional[Dict[str, Any]] = None) -> str:
        vec = np.array(await self._embed(content), dtype=np.float32)
        memory_id = f"ltm:{uuid.uuid4().hex}"
        self._rows.append(
            {
                "id": memory_id,
                "vector": vec,
                "content": content,
                "metadata": metadata or {},
            }
        )
        return memory_id

    async def search(self, query: str, top_k: int = 5) -> List[Dict[str, Any]]:
        if not self._rows:
            return []
        q = np.array(await self._embed(query), dtype=np.float32)
        qn = float(np.linalg.norm(q) or 1.0)
        scores: List[tuple[float, Dict[str, Any]]] = []
        for row in self._rows:
            v = row["vector"]
            vn = float(np.linalg.norm(v) or 1.0)
            sim = float(np.dot(q, v) / (qn * vn))
            if sim >= self._score_threshold:
                scores.append(
                    (
                        sim,
                        {
                            "content": row["content"],
                            "metadata": row.get("metadata", {}),
                            "score": sim,
                        },
                    )
                )
        scores.sort(key=lambda x: x[0], reverse=True)
        return [item for _, item in scores[:top_k]]


class LongTermMemory(MemoryBackend):
    """Adapter for an external vector DB (expects embed + db hooks)."""

    def __init__(
        self,
        embed: EmbeddingFn,
        vector_db: Any,
        score_threshold: float = 0.7,
    ) -> None:
        self._embed = embed
        self._vector_db = vector_db
        self._score_threshold = score_threshold

    async def add(self, content: str, metadata: Optional[Dict[str, Any]] = None) -> str:
        embedding = await self._embed(content)
        return self._vector_db.insert(vector=embedding, payload={"content": content, "metadata": metadata or {}})

    async def search(self, query: str, top_k: int = 5) -> List[Dict[str, Any]]:
        query_embedding = await self._embed(query)
        return self._vector_db.search(
            vector=query_embedding,
            top_k=top_k,
            score_threshold=self._score_threshold,
        )
