import json
from pathlib import Path

import pytest

from agent_framework.core.types import Message
from agent_framework.harness.config import HarnessConfig, load_harness_config
from agent_framework.harness.session import SessionStore


def test_message_roundtrip() -> None:
    m = Message(role="assistant", content="hi", tool_calls=[{"id": "1"}], metadata={"k": 1})
    m2 = Message.from_record(m.to_record())
    assert m2.role == m.role
    assert m2.content == m.content
    assert m2.tool_calls == m.tool_calls
    assert m2.metadata == m.metadata


def test_message_multimodal_roundtrip() -> None:
    parts = [{"type": "text", "text": "hi"}, {"type": "image_url", "image_url": {"url": "data:image/png;base64,abc"}}]
    m = Message(role="user", content="hi", content_parts=parts)
    m2 = Message.from_record(m.to_record())
    assert m2.content_parts == parts


def test_session_store_roundtrip(tmp_path: Path) -> None:
    store = SessionStore(root=tmp_path)
    hist = [
        Message(role="user", content="a"),
        Message(role="assistant", content="b"),
    ]
    store.save("demo", hist)
    loaded = store.load("demo")
    assert [m.content for m in loaded] == ["a", "b"]


def test_load_harness_config_file(tmp_path: Path) -> None:
    p = tmp_path / ".agent.json"
    p.write_text(
        json.dumps({"name": "x", "llm": {"model": "m1"}, "memory": {"mode": "none"}}),
        encoding="utf-8",
    )
    cfg = load_harness_config(p)
    assert cfg.name == "x"
    assert cfg.llm.model == "m1"
    assert cfg.memory.mode == "none"
