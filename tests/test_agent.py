from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any, Dict, List, Optional

import pytest

from agent_framework.core.agent import BaseAgent
from agent_framework.memory.short_term import InMemoryShortTermMemory
from agent_framework.tools.decorators import tool
from agent_framework.tools.registry import ToolRegistry


class FakeCompletions:
    def __init__(self, scripted: List[Dict[str, Any]]) -> None:
        self._scripted = scripted
        self._i = 0

    async def create(self, **kwargs: Any) -> Any:
        msg = self._scripted[self._i]
        self._i += 1
        return SimpleNamespace(choices=[SimpleNamespace(message=msg)])


class FakeOpenAI:
    def __init__(self, scripted_messages: List[Any]) -> None:
        self.chat = SimpleNamespace(completions=FakeCompletions(scripted_messages))


@pytest.mark.asyncio
async def test_agent_tool_loop_then_answer() -> None:
    reg = ToolRegistry()

    @tool(name="echo", description="echo")
    async def echo(text: str) -> str:
        return f"ECHO:{text}"

    reg.register(echo)

    tool_call = SimpleNamespace(
        id="call_1",
        type="function",
        function=SimpleNamespace(name="echo", arguments=json.dumps({"text": "hi"})),
    )

    assistant_with_tools = SimpleNamespace(content="", tool_calls=[tool_call])
    final = SimpleNamespace(content="done", tool_calls=None)

    agent = BaseAgent(
        FakeOpenAI([assistant_with_tools, final]),
        tool_registry=reg,
        memory_manager=InMemoryShortTermMemory(),
        verbose=False,
    )

    out = await agent.run("please echo hi")
    assert out == "done"


@pytest.mark.asyncio
async def test_agent_direct_answer() -> None:
    reg = ToolRegistry()
    final = SimpleNamespace(content="no tools", tool_calls=None)
    agent = BaseAgent(FakeOpenAI([final]), tool_registry=reg, verbose=False)
    assert await agent.run("hello") == "no tools"
