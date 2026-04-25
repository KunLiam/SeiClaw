from __future__ import annotations

import time
from contextlib import asynccontextmanager
from typing import Any, AsyncIterator, Dict, List


class LatencyTracker:
    def __init__(self) -> None:
        self.spans: List[Dict[str, Any]] = []

    @asynccontextmanager
    async def span(self, name: str) -> AsyncIterator[None]:
        t0 = time.perf_counter()
        try:
            yield
        finally:
            dt_ms = (time.perf_counter() - t0) * 1000.0
            self.spans.append({"name": name, "ms": dt_ms})
