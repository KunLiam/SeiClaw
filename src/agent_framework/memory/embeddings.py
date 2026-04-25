from __future__ import annotations

import hashlib
import math
from typing import Any, List, Protocol


class EmbeddingFn(Protocol):
    async def __call__(self, text: str) -> List[float]: ...


def _hash_embedding(text: str, dim: int = 256) -> List[float]:
    """Deterministic pseudo-embedding for demos without an API call."""
    h = hashlib.sha256(text.encode("utf-8", errors="replace")).digest()
    vec: List[float] = []
    for i in range(dim):
        b = h[i % len(h)]
        vec.append((b / 255.0) * 2.0 - 1.0)
    norm = math.sqrt(sum(x * x for x in vec)) or 1.0
    return [x / norm for x in vec]


async def hash_embed(text: str, dim: int = 256) -> List[float]:
    return _hash_embedding(text, dim=dim)


def make_openai_embedder(client: Any, model: str = "text-embedding-3-small") -> EmbeddingFn:
    async def embed(text: str) -> List[float]:
        r = await client.embeddings.create(model=model, input=text)
        return list(r.data[0].embedding)

    return embed
