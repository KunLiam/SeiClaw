from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import List

from agent_framework.core.types import Message


class SessionStore:
    """Persist `conversation_history` to disk (claw-style session files, Python-native)."""

    def __init__(self, root: Path | None = None) -> None:
        self.root = root or (Path.cwd() / ".agent" / "sessions")
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, session_id: str) -> Path:
        safe = "".join(c for c in session_id if c.isalnum() or c in ("-", "_"))[:128]
        if not safe:
            safe = "default"
        return self.root / f"{safe}.json"

    def load(self, session_id: str) -> List[Message]:
        p = self._path(session_id)
        if not p.is_file():
            return []
        raw = json.loads(p.read_text(encoding="utf-8"))
        msgs = raw.get("messages") or []
        return [Message.from_record(m) for m in msgs]

    def save(self, session_id: str, messages: List[Message]) -> None:
        p = self._path(session_id)
        payload = {"session_id": session_id, "messages": [m.to_record() for m in messages]}
        p.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def new_session_id() -> str:
    return uuid.uuid4().hex
