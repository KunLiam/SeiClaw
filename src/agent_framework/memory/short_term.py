from __future__ import annotations

import json
import time
import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional

from agent_framework.memory.base import MemoryBackend


class InMemoryShortTermMemory(MemoryBackend):
    """Session-scoped FIFO memory (no Redis required)."""

    def __init__(self, max_items: int = 200) -> None:
        self._items: List[Dict[str, Any]] = []
        self._max_items = max_items

    async def add(self, content: str, metadata: Optional[Dict[str, Any]] = None) -> str:
        memory_id = f"mem:{uuid.uuid4().hex}"
        self._items.append(
            {
                "id": memory_id,
                "content": content,
                "metadata": metadata or {},
                "timestamp": datetime.now().isoformat(),
            }
        )
        if len(self._items) > self._max_items:
            self._items = self._items[-self._max_items :]
        return memory_id

    async def search(self, query: str, top_k: int = 5) -> List[Dict[str, Any]]:
        q = (query or "").lower()
        scored: List[tuple[float, Dict[str, Any]]] = []
        for item in self._items:
            text = str(item.get("content", "")).lower()
            score = 1.0 if q and q in text else 0.0
            scored.append((score, item))
        scored.sort(key=lambda x: (x[0], x[1].get("timestamp", "")), reverse=True)
        return [it for _, it in scored[:top_k]]


class ShortTermMemory(MemoryBackend):
    """Redis-backed short-term memory."""

    def __init__(self, redis_url: str = "redis://localhost:6379/0", ttl: int = 3600, key_prefix: str = "agent:stm:") -> None:
        import redis as redis_lib

        self.client = redis_lib.from_url(redis_url, decode_responses=True)
        self.ttl = ttl
        self.key_prefix = key_prefix

    async def add(self, content: str, metadata: Optional[Dict[str, Any]] = None) -> str:
        memory_id = f"{self.key_prefix}{uuid.uuid4().hex}"
        memory_data = {
            "content": content,
            "metadata": metadata or {},
            "timestamp": datetime.now().isoformat(),
        }
        self.client.setex(memory_id, self.ttl, json.dumps(memory_data, ensure_ascii=False))
        self.client.zadd(f"{self.key_prefix}index", {memory_id: time.time()})
        self.client.expire(f"{self.key_prefix}index", self.ttl)
        return memory_id

    async def search(self, query: str, top_k: int = 5) -> List[Dict[str, Any]]:
        ids = self.client.zrevrange(f"{self.key_prefix}index", 0, max(top_k * 5 - 1, 0))
        q = (query or "").lower()
        out: List[Dict[str, Any]] = []
        for key in ids:
            raw = self.client.get(key)
            if not raw:
                continue
            data = json.loads(raw)
            text = str(data.get("content", "")).lower()
            if not q or q in text:
                out.append(data)
            if len(out) >= top_k:
                break
        return out[:top_k]
