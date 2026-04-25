from __future__ import annotations

import json
import time
from typing import Any, Dict, List, Optional

from agent_framework.core.types import AgentState, Message
from agent_framework.tools.registry import ToolRegistry
from agent_framework.utils.logger import get_logger


class BaseAgent:
    """Agent loop: memory retrieval → system prompt → LLM → tools (multi-step) → answer."""

    def __init__(
        self,
        llm_client: Any,
        *,
        model: str = "gpt-4o-mini",
        memory_manager: Any = None,
        tool_registry: Optional[ToolRegistry] = None,
        max_iterations: int = 10,
        verbose: bool = True,
    ) -> None:
        self.llm = llm_client
        self.model = model
        self.memory = memory_manager
        self.tools = tool_registry
        self.max_iterations = max_iterations
        self.verbose = verbose
        self.state = AgentState.IDLE
        self.conversation_history: List[Message] = []
        self._log = get_logger(self.__class__.__name__)
        # `"none"` = 本回合禁止工具（由子类按场景设置）；`None` = 交给 API 默认 auto
        self._tool_choice: Optional[str] = None

    def replace_history(self, messages: List[Message]) -> None:
        """Restore or replace transcript (e.g. session load)."""
        self.conversation_history = list(messages)

    def _agent_log(self, msg: str) -> None:
        if self.verbose:
            self._log.info(msg)

    async def run(self, user_input: str, *, tool_choice: Optional[str] = None) -> str:
        """tool_choice: 传入 ``\"none\"`` 时本回合禁止函数调用（适合纯闲聊/常识题）。"""
        self._tool_choice = tool_choice
        self.conversation_history.append(Message(role="user", content=user_input, timestamp=time.time()))
        self.state = AgentState.THINKING

        for iteration in range(self.max_iterations):
            self._agent_log(f"迭代 {iteration + 1}/{self.max_iterations}")

            context = await self._retrieve_context(user_input)
            system_prompt = self._build_system_prompt(context)
            assistant_message = await self._llm_inference(system_prompt)

            tool_calls = getattr(assistant_message, "tool_calls", None)
            if tool_calls:
                self.state = AgentState.ACTING
                serialized = self._serialize_tool_calls(tool_calls)
                content = assistant_message.content or ""
                self.conversation_history.append(
                    Message(
                        role="assistant",
                        content=content,
                        tool_calls=serialized,
                        timestamp=time.time(),
                    )
                )

                tool_results = await self._execute_tools(tool_calls)
                for tr in tool_results:
                    self.conversation_history.append(
                        Message(
                            role="tool",
                            content=tr["content"],
                            tool_call_id=tr["tool_call_id"],
                            name=tr.get("name"),
                            timestamp=time.time(),
                        )
                    )
                self.state = AgentState.THINKING
                continue

            final_text = assistant_message.content or ""
            self.state = AgentState.IDLE
            self.conversation_history.append(Message(role="assistant", content=final_text, timestamp=time.time()))
            if self.memory and hasattr(self.memory, "remember"):
                try:
                    await self.memory.remember(f"Q: {user_input}\nA: {final_text}", importance=0.35)
                except Exception:
                    await self.memory.add(f"Q: {user_input}\nA: {final_text}")
            elif self.memory and hasattr(self.memory, "add"):
                await self.memory.add(f"Q: {user_input}\nA: {final_text}")
            return final_text

        self.state = AgentState.ERROR
        return "超过最大迭代次数，任务未完成"

    async def _retrieve_context(self, query: str) -> str:
        if not self.memory:
            return ""
        raw = await self.memory.search(query, top_k=5)
        if isinstance(raw, str):
            return raw
        lines: List[str] = []
        for item in raw:
            src = item.get("source")
            body = item.get("content", "")
            prefix = f"[{src}] " if src else ""
            lines.append(f"{prefix}{body}".strip())
        return "\n".join(lines).strip()

    def _build_system_prompt(self, context: str) -> str:
        tool_block = self.tools.get_tool_descriptions() if self.tools else "无"
        return f"""你是一个通用智能助手：具备常识推理、解释与多轮对话能力；请直接回答用户问题，语气自然。

# 可选工具（仅在确实需要查库、办事流程、工单或转人工时使用）
{tool_block}

# 相关记忆（检索片段，可能为空）
{context or "（无）"}

# 使用工具的边界
- 用户问身份、模型、闲聊、百科、与下方工具场景无关的问题：**正常作答**，不要开场就罗列工具清单。
- 用户明确问「你能做什么 / 有哪些功能」时，可**简要**说明你能提供的办事类能力即可。
- 仅当需要**准确引用知识库政策/材料**、**办事步骤**、**建工单**、**转人工**时，再调用对应工具；调用后根据工具返回组织答案。
- 若工具结果为空或不适用，如实说明，不要编造。"""

    def _history_to_openai(self, system_prompt: str) -> List[Dict[str, Any]]:
        msgs: List[Dict[str, Any]] = [{"role": "system", "content": system_prompt}]
        for m in self.conversation_history:
            if m.role == "tool":
                msgs.append(
                    {
                        "role": "tool",
                        "tool_call_id": m.tool_call_id or "",
                        "content": m.content,
                    }
                )
                continue
            if m.tool_calls:
                msgs.append({"role": "assistant", "content": m.content or None, "tool_calls": m.tool_calls})
                continue
            msgs.append({"role": m.role, "content": m.content})
        return msgs

    async def _llm_inference(self, system_prompt: str) -> Any:
        messages = self._history_to_openai(system_prompt)
        kwargs: Dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": 0.2,
        }
        if self.tools and self.tools.get_tool_schemas() and self._tool_choice != "none":
            kwargs["tools"] = self.tools.get_tool_schemas()
            kwargs["tool_choice"] = self._tool_choice or "auto"

        response = await self.llm.chat.completions.create(**kwargs)
        return response.choices[0].message

    def _serialize_tool_calls(self, tool_calls: Any) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        for tc in tool_calls:
            fn = tc.function
            out.append(
                {
                    "id": tc.id,
                    "type": getattr(tc, "type", "function") or "function",
                    "function": {"name": fn.name, "arguments": fn.arguments},
                }
            )
        return out

    async def _execute_tools(self, tool_calls: Any) -> List[Dict[str, Any]]:
        results: List[Dict[str, Any]] = []
        if not self.tools:
            return results

        for call in tool_calls:
            name = call.function.name
            try:
                args = json.loads(call.function.arguments or "{}")
            except json.JSONDecodeError:
                args = {}

            self._agent_log(f"调用工具: {name} | 参数: {args}")
            tool = self.tools.get_tool(name)
            if not tool:
                results.append(
                    {
                        "tool_call_id": call.id,
                        "name": name,
                        "content": json.dumps({"error": f"unknown tool: {name}"}, ensure_ascii=False),
                    }
                )
                continue
            try:
                payload = await tool.execute(**args)
                results.append(
                    {
                        "tool_call_id": call.id,
                        "name": name,
                        "content": json.dumps(payload, ensure_ascii=False) if not isinstance(payload, str) else payload,
                    }
                )
            except Exception as e:
                results.append(
                    {
                        "tool_call_id": call.id,
                        "name": name,
                        "content": json.dumps({"error": str(e)}, ensure_ascii=False),
                    }
                )
        return results
