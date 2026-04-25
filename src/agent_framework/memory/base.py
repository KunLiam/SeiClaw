from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, Dict, List, Optional


class MemoryBackend(ABC):
    @abstractmethod
    async def add(self, content: str, metadata: Optional[Dict[str, Any]] = None) -> str:
        raise NotImplementedError

    @abstractmethod
    async def search(self, query: str, top_k: int = 5) -> List[Dict[str, Any]]:
        raise NotImplementedError
