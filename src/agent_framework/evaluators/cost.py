from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List


@dataclass
class CostTracker:
    """Lightweight token/call accounting (plug in your pricing table)."""

    total_prompt_tokens: int = 0
    total_completion_tokens: int = 0
    calls: int = 0
    events: List[Dict[str, Any]] = field(default_factory=list)

    def record_usage(self, usage: Any) -> None:
        if usage is None:
            return
        pt = getattr(usage, "prompt_tokens", None)
        ct = getattr(usage, "completion_tokens", None)
        if pt is not None:
            self.total_prompt_tokens += int(pt)
        if ct is not None:
            self.total_completion_tokens += int(ct)
        self.calls += 1
        self.events.append(
            {
                "prompt_tokens": int(pt or 0),
                "completion_tokens": int(ct or 0),
            }
        )

    def estimate_usd(self, *, prompt_per_1m: float, completion_per_1m: float) -> float:
        return (self.total_prompt_tokens / 1_000_000) * prompt_per_1m + (self.total_completion_tokens / 1_000_000) * completion_per_1m
