"""
通用智能体示例（默认进入多轮对话）：需要 LLM 的 API Key（变量名仍为 OPENAI_API_KEY）。

兼容 OpenAI 官方与硅基流动等 OpenAI-compatible 网关：
  硅基流动: OPENAI_BASE_URL=https://api.siliconflow.cn/v1
           OPENAI_MODEL=在「模型广场」里复制的模型 ID（如 Qwen/Qwen2.5-72B-Instruct）

运行（在项目根目录）:
  复制 .env.example 为 .env 并填写 Key（与 agentfw CLI 一样，不必每次在终端里 set 变量）
  pip install -e .   # 可选；未安装时脚本会把 src 加入路径
  python examples/customer_service.py                         # 默认多轮对话
  python examples/customer_service.py --single "你好，介绍一下你自己"  # 单轮问答
  python examples/customer_service.py -v                      # 多轮 + 打印迭代日志

内置免费联网工具（无需 Key）：天气 Open-Meteo、中文维基 opensearch、汇率 Frankfurter、随机冷知识 uselessfacts。
"""

from __future__ import annotations

import sys
from pathlib import Path

# 从仓库根执行 `python examples/customer_service.py` 时，尚未 `pip install -e .` 也能找到包。
_root = Path(__file__).resolve().parent.parent
_src = _root / "src"
if _src.is_dir() and str(_src) not in sys.path:
    sys.path.insert(0, str(_src))


def _load_dotenv_files() -> None:
    """与 CLI 一致：从磁盘读 `.env`，避免每次新开终端都要手动 export（不覆盖已在环境里的变量）。"""
    try:
        from dotenv import load_dotenv
    except ImportError:
        return
    seen: set[Path] = set()
    for p in (Path.cwd() / ".env", _root / ".env"):
        try:
            key = p.resolve()
        except OSError:
            continue
        if key in seen or not p.is_file():
            continue
        seen.add(key)
        load_dotenv(p, override=False)


import argparse
import asyncio
import os
from typing import Optional

from openai import AsyncOpenAI

from agent_framework.core.agent import BaseAgent
from agent_framework.harness.config import LLMConfig
from agent_framework.harness.secrets import resolve_api_key, resolve_base_url
from agent_framework.memory.hybrid import HybridMemory
from agent_framework.memory.long_term import InMemoryLongTermMemory
from agent_framework.memory.short_term import InMemoryShortTermMemory
from agent_framework.tools.builtin import builtin_web_tools
from agent_framework.tools.registry import ToolRegistry


class UniversalAssistantAgent(BaseAgent):
    """通用智能体：默认可对话、推理、写作，并按需调用内置联网工具。"""

    def __init__(self, **kwargs: object) -> None:
        registry: ToolRegistry = kwargs.pop("tool_registry", ToolRegistry())  # type: ignore[assignment]
        registry.register_many([*builtin_web_tools()])
        kwargs["tool_registry"] = registry
        super().__init__(**kwargs)

    def _build_system_prompt(self, context: str) -> str:
        base = super()._build_system_prompt(context)
        return (
            base
            + "\n\n# Assistant 行为\n"
            + "- 你是通用智能体助手，可进行多轮对话、解释、写作、代码协助与通识问答。\n"
            + "- 用户需要实时天气时调用 get_weather；需要百科摘要/链接时调用 wikipedia_search；"
            + "需要汇率时调用 exchange_rate；要随机冷知识时调用 random_fact。\n"
            + "- 未明确需要外部信息时，优先直接回答，不强行调用工具。\n"
        )


async def main() -> None:
    parser = argparse.ArgumentParser(description="通用智能体示例（默认多轮对话）")
    parser.add_argument(
        "--single",
        type=str,
        default=None,
        help="单轮问答模式：传入一条问题并直接输出答案；不传则默认进入多轮对话",
    )
    parser.add_argument(
        "--verbose",
        "-v",
        action="store_true",
        help="打印每轮「迭代」日志；默认关闭",
    )
    args = parser.parse_args()

    _load_dotenv_files()
    llm_cfg = LLMConfig()
    api_key, _key_src = resolve_api_key(llm_cfg)
    if not api_key:
        raise SystemExit(
            "未找到 API Key。\n"
            "请按以下任一方式设置后重试：\n"
            "1) 推荐：在项目根创建 `.env`（复制 `.env.example`），填写 `OPENAI_API_KEY=你的key`\n"
            "2) 或在当前 PowerShell 执行：$env:OPENAI_API_KEY=\"你的key\"\n"
            "若使用硅基流动，再补充：`OPENAI_BASE_URL=https://api.siliconflow.cn/v1` 与 `OPENAI_MODEL=模型ID`。"
        )
    base_url, _base_src = resolve_base_url(llm_cfg)
    llm = AsyncOpenAI(api_key=api_key, base_url=base_url)
    memory = HybridMemory(short_term=InMemoryShortTermMemory(), long_term=InMemoryLongTermMemory())

    agent = UniversalAssistantAgent(
        llm_client=llm,
        model=os.environ.get("OPENAI_MODEL", "Qwen/Qwen2.5-72B-Instruct"),
        memory_manager=memory,
        max_iterations=12,
        verbose=bool(args.verbose),
    )

    if args.single:
        print("用户:", args.single)
        print("助手:", await agent.run(args.single))
        return

    print("多轮对话模式：输入内容后回车发送；空行或 quit / exit 结束。\n")
    while True:
        try:
            line = input("用户> ").strip()
        except EOFError:
            break
        if not line or line.lower() in ("quit", "exit", "q"):
            break
        reply = await agent.run(line)
        print("助手:", reply, end="\n\n")


if __name__ == "__main__":
    asyncio.run(main())
