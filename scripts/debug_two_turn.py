from __future__ import annotations

import asyncio
import os
import sys
import time

from dotenv import load_dotenv
from openai import AsyncOpenAI

sys.path.insert(0, "src")

from agent_framework.core.agent import BaseAgent
from agent_framework.memory.hybrid import HybridMemory
from agent_framework.memory.long_term import InMemoryLongTermMemory
from agent_framework.memory.short_term import InMemoryShortTermMemory
from agent_framework.tools.builtin import builtin_web_tools
from agent_framework.tools.registry import ToolRegistry


async def main() -> None:
    load_dotenv()
    llm = AsyncOpenAI(
        api_key=os.environ.get("OPENAI_API_KEY"),
        base_url=os.environ.get("OPENAI_BASE_URL") or None,
    )
    reg = ToolRegistry()
    reg.register_many([*builtin_web_tools()])
    agent = BaseAgent(
        llm,
        model=os.environ.get("OPENAI_MODEL", "Qwen/Qwen2.5-72B-Instruct"),
        memory_manager=HybridMemory(InMemoryShortTermMemory(), InMemoryLongTermMemory()),
        tool_registry=reg,
        max_iterations=12,
        verbose=True,
    )

    q1 = "你是哪个公司做的"
    t1 = time.perf_counter()
    a1 = await agent.run(q1)
    print(f"Q1_s={time.perf_counter() - t1:.2f} A1_len={len(a1)}")

    q2 = "你能访问我的本地设备吗"
    t2 = time.perf_counter()
    a2 = await agent.run(q2)
    print(f"Q2_s={time.perf_counter() - t2:.2f} A2_len={len(a2)}")

    print("history_roles=", [m.role for m in agent.conversation_history])


if __name__ == "__main__":
    asyncio.run(main())

