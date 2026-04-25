from __future__ import annotations

"""
Lightweight coordination hooks inspired by the broader claw / OmO idea:
separate "direction" from "execution" and keep side-channel noise out of the LLM loop.

This module is intentionally small: wire your own reviewers, notifiers, and task queues here.
"""

from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List


@dataclass
class AgentEvent:
    kind: str
    payload: Dict[str, Any] = field(default_factory=dict)


EventHandler = Callable[[AgentEvent], None]


class InProcessEventBus:
    """Minimal stand-in for an external notification router (clawhip-style, in-process)."""

    def __init__(self) -> None:
        self._subs: Dict[str, List[EventHandler]] = {}

    def subscribe(self, kind: str, fn: EventHandler) -> None:
        self._subs.setdefault(kind, []).append(fn)

    def publish(self, event: AgentEvent) -> None:
        for fn in self._subs.get(event.kind, []):
            fn(event)
