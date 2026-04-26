from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional


# OpenAI Chat Completions multimodal user message blocks, e.g. text + image_url.
ContentPart = Dict[str, Any]


class AgentState(str, Enum):
    IDLE = "idle"
    THINKING = "thinking"
    ACTING = "acting"
    WAITING = "waiting"
    ERROR = "error"


@dataclass
class Message:
    role: str
    content: str
    tool_calls: Optional[List[Dict[str, Any]]] = None
    tool_call_id: Optional[str] = None
    name: Optional[str] = None
    timestamp: Optional[float] = None
    metadata: Dict[str, Any] = field(default_factory=dict)
    # When set (typically role=user), Chat Completions `messages[].content` is this list instead of `content` string.
    content_parts: Optional[List[ContentPart]] = None

    def to_record(self) -> Dict[str, Any]:
        return {
            "role": self.role,
            "content": self.content,
            "tool_calls": self.tool_calls,
            "tool_call_id": self.tool_call_id,
            "name": self.name,
            "timestamp": self.timestamp,
            "metadata": self.metadata,
            "content_parts": self.content_parts,
        }

    @staticmethod
    def from_record(data: Dict[str, Any]) -> "Message":
        return Message(
            role=str(data["role"]),
            content=str(data.get("content", "")),
            tool_calls=data.get("tool_calls"),
            tool_call_id=data.get("tool_call_id"),
            name=data.get("name"),
            timestamp=data.get("timestamp"),
            metadata=dict(data.get("metadata") or {}),
            content_parts=data.get("content_parts"),
        )
