from __future__ import annotations

from typing import Any, Dict, List, Optional

from agent_framework.memory.base import MemoryBackend


class HybridMemory(MemoryBackend):
    """Combines short-term + long-term recall. Implements `search` for BaseAgent."""

    def __init__(self, short_term: MemoryBackend, long_term: Optional[MemoryBackend] = None) -> None:
        self.short_term = short_term
        self.long_term = long_term

    async def remember(self, content: str, importance: float = 0.5, metadata: Optional[Dict[str, Any]] = None) -> None:
        await self.short_term.add(content, metadata)
        if self.long_term and importance > 0.7:
            await self.long_term.add(content, metadata)

    async def add(self, content: str, metadata: Optional[Dict[str, Any]] = None) -> str:
        return await self.short_term.add(content, metadata)

    async def search(self, query: str, top_k: int = 5) -> List[Dict[str, Any]]:
        short_k = max(1, top_k // 2)
        long_k = max(1, top_k - short_k)
        short_results = await self.short_term.search(query, top_k=short_k)
        long_results: List[Dict[str, Any]] = []
        if self.long_term:
            long_results = await self.long_term.search(query, top_k=long_k)

        merged: List[Dict[str, Any]] = []
        for r in short_results:
            merged.append({"source": "short_term", **r})
        for r in long_results:
            merged.append({"source": "long_term", **r})
        return merged[:top_k]

    async def recall(self, query: str, top_k: int = 5) -> List[Dict[str, Any]]:
        short_k = max(1, top_k // 2)
        long_k = max(1, top_k - short_k)
        short_results = await self.short_term.search(query, top_k=short_k)
        long_results: List[Dict[str, Any]] = []
        if self.long_term:
            long_results = await self.long_term.search(query, top_k=long_k)
        return (short_results + long_results)[:top_k]
