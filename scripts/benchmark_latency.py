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
    model = os.environ.get("OPENAI_MODEL", "Qwen/Qwen2.5-72B-Instruct")
    llm = AsyncOpenAI(
        api_key=os.environ.get("OPENAI_API_KEY"),
        base_url=os.environ.get("OPENAI_BASE_URL") or None,
    )

    t0 = time.perf_counter()
    await llm.chat.completions.create(
        model=model,
        messages=[{"role": "user", "content": "用一句话介绍你自己"}],
        temperature=0.2,
        max_tokens=80,
    )
    direct = time.perf_counter() - t0

    reg = ToolRegistry()
    reg.register_many([*builtin_web_tools()])
    agent = BaseAgent(
        llm,
        model=model,
        memory_manager=HybridMemory(InMemoryShortTermMemory(), InMemoryLongTermMemory()),
        tool_registry=reg,
        max_iterations=12,
        verbose=False,
    )

    t1 = time.perf_counter()
    answer = await agent.run("深圳今天天气怎么样")
    weather = time.perf_counter() - t1
    tool_msgs = sum(1 for m in agent.conversation_history if m.role == "tool")

    print(f"model={model}")
    print(f"direct_llm_s={direct:.2f}")
    print(f"agent_weather_s={weather:.2f}")
    print(f"tool_message_count={tool_msgs}")
    preview = answer[:120].replace(chr(10), " ")
    safe_preview = preview.encode("gbk", errors="replace").decode("gbk", errors="replace")
    print(f"answer_preview={safe_preview}")


if __name__ == "__main__":
    asyncio.run(main())

