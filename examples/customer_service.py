"""
政务大厅智能客服示例：需要 LLM 的 API Key（变量名仍为 OPENAI_API_KEY）。

兼容 OpenAI 官方与硅基流动等 OpenAI-compatible 网关：
  硅基流动: OPENAI_BASE_URL=https://api.siliconflow.cn/v1
           OPENAI_MODEL=在「模型广场」里复制的模型 ID（如 Qwen/Qwen2.5-72B-Instruct）

运行（在项目根目录）:
  pip install -e .
  python examples/customer_service.py              # 单次演示（verbose 开）
  python examples/customer_service.py --chat       # 多轮对话（默认不刷「迭代」日志）
  python examples/customer_service.py --chat -v    # 多轮 + 打印迭代日志

内置免费联网工具（无需 Key）：天气 Open-Meteo、中文维基 opensearch、汇率 Frankfurter、随机冷知识 uselessfacts。
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from typing import Any, Dict, List, Optional

from openai import AsyncOpenAI

from agent_framework.core.agent import BaseAgent
from agent_framework.harness.config import LLMConfig
from agent_framework.harness.secrets import resolve_api_key, resolve_base_url
from agent_framework.memory.hybrid import HybridMemory
from agent_framework.memory.long_term import InMemoryLongTermMemory
from agent_framework.memory.short_term import InMemoryShortTermMemory
from agent_framework.tools.builtin import builtin_web_tools
from agent_framework.tools.decorators import tool
from agent_framework.tools.registry import ToolRegistry


class MockKnowledgeBase:
    def __init__(self) -> None:
        self._docs = [
            "社保卡申领需要：身份证原件、一寸照片、填写《社保卡申领表》。",
            "身份证办理需要：户口簿或旧身份证、现场拍照。",
        ]
        self._guides = {
            "社保卡申领": "1) 取号 2) 提交材料 3) 录入信息 4) 制卡周期约15个工作日",
            "身份证办理": "1) 预约 2) 现场拍照 3) 缴费 4) 领取回执",
        }

    async def search(self, query: str, top_k: int = 3) -> List[Dict[str, Any]]:
        q = query.lower()
        hits = [d for d in self._docs if any(tok in d.lower() for tok in q.split()) or not q]
        return [{"content": d} for d in hits[:top_k]] or [{"content": self._docs[0]}]

    async def get_guide(self, service_type: str) -> str:
        for k, v in self._guides.items():
            if k in service_type or service_type in k:
                return v
        return "未找到对应流程，请转人工确认业务名称。"


class MockTicketSystem:
    async def create(self, *, category: str, description: str, priority: str = "normal") -> str:
        return f"T-{category}-{priority}-1024"

    async def human_transfer(self, reason: str) -> int:
        _ = reason
        return 3


class CustomerServiceAgent(BaseAgent):
    """政务能力作为「可选工具」挂载在通用助手之上；闲聊/常识不强制套办事话术。"""

    def __init__(self, knowledge_base: MockKnowledgeBase, ticket_system: MockTicketSystem, **kwargs: Any) -> None:
        registry: ToolRegistry = kwargs.pop("tool_registry", ToolRegistry())

        kb = knowledge_base
        tickets = ticket_system

        @tool(name="search_policy", description="从知识库搜索相关政策与材料说明")
        async def search_policy(query: str) -> str:
            results = await kb.search(query, top_k=3)
            return "\n".join(r["content"] for r in results)

        @tool(name="get_process_guide", description="获取指定业务的办事流程")
        async def get_process_guide(service_type: str) -> str:
            return await kb.get_guide(service_type)

        @tool(name="create_ticket", description="创建服务工单")
        async def create_ticket(category: str, description: str, priority: str = "normal") -> str:
            ticket_id = await tickets.create(category=category, description=description, priority=priority)
            return f"工单已创建，编号：{ticket_id}，我们将在1个工作日内处理"

        @tool(name="transfer_to_human", description="转人工客服")
        async def transfer_to_human(reason: str) -> str:
            n = await tickets.human_transfer(reason)
            return f"已为您转接人工客服，当前排队人数：{n}人，预计等待约 {n * 2} 分钟"

        registry.register_many(
            [*builtin_web_tools(), search_policy, get_process_guide, create_ticket, transfer_to_human]
        )

        kwargs["tool_registry"] = registry
        super().__init__(**kwargs)
        self.knowledge_base = knowledge_base
        self.ticket_system = ticket_system
        self._session_intent: str = "general"

    def _build_system_prompt(self, context: str) -> str:
        base = super()._build_system_prompt(context)
        intent = getattr(self, "_session_intent", "general") or "general"
        if intent == "general":
            return (
                base
                + "\n\n# 当前轮次（一般对话）\n"
                "- 可正常闲聊、推理、写段子等。\n"
                "- 用户问**实时天气**请调用 **get_weather**；需要**百科摘要/链接**调用 **wikipedia_search**；"
                "问**汇率**用 **exchange_rate**；要**随机冷知识**用 **random_fact**。\n"
                "- **不要**在用户未提到政务办事时调用 search_policy / get_process_guide / create_ticket / transfer_to_human；"
                "也不要为凑字数罗列上述办事工具清单。"
            )
        return base + "\n\n# 当前轮次办事侧重\n" + self._get_system_prompt(intent)

    async def handle_customer_query(self, user_input: str) -> str:
        raw_intent = await self._detect_intent(user_input)
        self._session_intent = self._normalize_intent(raw_intent)
        return await self.run(user_input)

    @staticmethod
    def _normalize_intent(raw: str) -> str:
        r = (raw or "").strip().lower()
        for key in ("policy_inquiry", "process_guide", "complaint", "complex", "general"):
            if key in r:
                return key
        return "general"

    async def _detect_intent(self, user_input: str) -> str:
        intent_prompt = f"""分类以下用户输入的意图，只返回下面列表中的一个英文代码（不要解释、不要标点以外的多余文字）：

用户输入：{user_input}

可选代码（必须五选一）：
- policy_inquiry  （政策/材料/条件等政务信息）
- process_guide   （办事步骤/流程/去哪办）
- complaint       （投诉/不满/要反馈）
- complex         （多件事缠在一起或必须人工才能处理）
- general         （闲聊、常识、问你是谁/什么模型、与政务办事无关的一般问题）

只返回代码："""
        response = await self.llm.chat.completions.create(
            model=self.model,
            messages=[{"role": "user", "content": intent_prompt}],
            temperature=0.0,
        )
        return (response.choices[0].message.content or "").strip()

    def _get_system_prompt(self, intent: str) -> str:
        return {
            "policy_inquiry": "侧重：准确引用知识库与政策要点；需要时请调用 search_policy。",
            "process_guide": "侧重：步骤清晰、可执行；需要时请调用 get_process_guide。",
            "complaint": "侧重：先共情与澄清事实，必要时 create_ticket 记录。",
            "complex": "侧重：说明限制并建议 transfer_to_human；不要硬编结论。",
            "general": "侧重：直接自然回答。",
        }.get(intent, "侧重：礼貌、准确。")


async def main() -> None:
    parser = argparse.ArgumentParser(description="智能客服示例（支持多轮对话）")
    parser.add_argument(
        "--chat",
        "-c",
        action="store_true",
        help="进入多轮对话：同一 Agent 实例会保留 conversation_history，可追问上下文",
    )
    parser.add_argument(
        "--verbose",
        "-v",
        action="store_true",
        help="打印每轮「迭代」日志；默认在 --chat 下关闭以减少刷屏",
    )
    args = parser.parse_args()

    llm_cfg = LLMConfig()
    api_key, _key_src = resolve_api_key(llm_cfg)
    if not api_key:
        raise SystemExit("请先设置 API Key：OPENAI_API_KEY 或 SILICONFLOW_API_KEY（硅基流动）等")
    base_url, _base_src = resolve_base_url(llm_cfg)
    llm = AsyncOpenAI(api_key=api_key, base_url=base_url)
    kb = MockKnowledgeBase()
    tickets = MockTicketSystem()

    memory = HybridMemory(short_term=InMemoryShortTermMemory(), long_term=InMemoryLongTermMemory())

    verbose = bool(args.verbose or not args.chat)
    agent = CustomerServiceAgent(
        kb,
        tickets,
        llm_client=llm,
        model=os.environ.get("OPENAI_MODEL", "gpt-4o-mini"),
        memory_manager=memory,
        max_iterations=12,
        verbose=verbose,
    )

    if args.chat:
        print("多轮对话模式：输入内容后回车发送；空行或 quit / exit 结束。\n")
        while True:
            try:
                line = input("用户> ").strip()
            except EOFError:
                break
            if not line or line.lower() in ("quit", "exit", "q"):
                break
            reply = await agent.handle_customer_query(line)
            print("助手:", reply, end="\n\n")
        return

    q = "我想办理社保卡，需要准备什么材料？"
    print("用户:", q)
    print("助手:", await agent.handle_customer_query(q))
    print("\n提示: 需要连续追问请运行: python examples/customer_service.py --chat", file=sys.stderr)


if __name__ == "__main__":
    asyncio.run(main())
