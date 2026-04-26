from __future__ import annotations

import json
import os
import time
from typing import Any, Callable, Dict, List, Optional, Sequence

from agent_framework.core.types import AgentState, Message
from agent_framework.defaults import DEFAULT_LLM_MODEL
from agent_framework.tools.registry import ToolRegistry
from agent_framework.utils.logger import get_logger


class BaseAgent:
    """Agent loop: memory retrieval → system prompt → LLM → tools (multi-step) → answer."""

    def __init__(
        self,
        llm_client: Any,
        *,
        model: str = DEFAULT_LLM_MODEL,
        memory_manager: Any = None,
        tool_registry: Optional[ToolRegistry] = None,
        max_iterations: int = 10,
        verbose: bool = True,
        llm_timeout_s: float = 45.0,
        max_output_tokens: int = 1200,
        event_callback: Optional[Callable[[str, Dict[str, Any]], None]] = None,
    ) -> None:
        self.llm = llm_client
        self.model = model
        self.memory = memory_manager
        self.tools = tool_registry
        self.max_iterations = max_iterations
        self.verbose = verbose
        self.llm_timeout_s = llm_timeout_s
        self.max_output_tokens = max_output_tokens
        self.event_callback = event_callback
        self.state = AgentState.IDLE
        self.conversation_history: List[Message] = []
        self._log = get_logger(self.__class__.__name__)
        # `"none"` = 本回合禁止工具（由子类按场景设置）；`None` = 交给 API 默认 auto
        self._tool_choice: Any = None

    def replace_history(self, messages: List[Message]) -> None:
        """Restore or replace transcript (e.g. session load)."""
        self.conversation_history = list(messages)

    def _agent_log(self, msg: str) -> None:
        if self.verbose:
            self._log.info(msg)

    def _emit_event(self, event: str, payload: Dict[str, Any]) -> None:
        if not self.event_callback:
            return
        try:
            self.event_callback(event, payload)
        except Exception:
            # Do not break core agent flow on UI/logging callback errors.
            return

    async def run(
        self,
        user_input: str,
        *,
        tool_choice: Optional[str] = None,
        user_content_parts: Optional[Sequence[Dict[str, Any]]] = None,
    ) -> str:
        """tool_choice: 传入 ``\"none\"`` 时本回合禁止函数调用（适合纯闲聊/常识题）。

        user_content_parts: 多模态用户消息（OpenAI Chat Completions 的 content 数组），
        与纯文本二选一；传入时 `user_input` 仍用于记忆摘要等文本字段。
        """
        requested_tool_choice: Any = tool_choice
        self._tool_choice = requested_tool_choice
        forced_tool_once = False
        tool_log_once: set[str] = set()
        parts_list: Optional[List[Dict[str, Any]]] = None
        if user_content_parts is not None:
            parts_list = [dict(p) for p in user_content_parts]
        self.conversation_history.append(
            Message(
                role="user",
                content=user_input,
                content_parts=parts_list,
                timestamp=time.time(),
            )
        )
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

                tool_results = await self._execute_tools(tool_calls, tool_log_once=tool_log_once)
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
                # 兜底强制仅用于“触发一次工具调用”；拿到工具结果后恢复默认 auto。
                if forced_tool_once and requested_tool_choice is None:
                    self._tool_choice = None
                continue

            final_text = assistant_message.content or ""
            # 某些模型会输出类似 {get_weather(...)} 文本而不返回结构化 tool_calls，这里做一次兜底强制调用。
            if (not forced_tool_once) and self.tools and self._tool_choice != "none":
                forced_tool = self._infer_tool_from_query(user_input)
                if forced_tool and self.tools.get_tool(forced_tool):
                    self._agent_log(f"未触发 tool_calls，兜底强制工具: {forced_tool}")
                    self._tool_choice = {"type": "function", "function": {"name": forced_tool}}
                    forced_tool_once = True
                    continue

            self.state = AgentState.IDLE
            self.conversation_history.append(Message(role="assistant", content=final_text, timestamp=time.time()))
            # 硅基等：VL 会话若仍携带历史 image_url，后续轮次可能对 tools 报 20037；助手落盘后去掉像素只留摘要。
            self._strip_vision_pixels_from_history()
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

    @staticmethod
    def _infer_tool_from_query(query: str) -> Optional[str]:
        q = (query or "").lower()
        if any(k in q for k in ("天气", "weather", "温度", "湿度")):
            return "get_weather"
        if any(k in q for k in ("汇率", "兑换", "exchange rate")):
            return "exchange_rate"
        if any(k in q for k in ("维基", "百科", "wikipedia")):
            return "wikipedia_search"
        if any(k in q for k in ("冷知识", "random fact", "facts")):
            return "random_fact"
        # 本机目录：覆盖「在D盘建文件夹」「D盘创建YSQ」等口语变体
        if any(x in q for x in ("写成txt", "做成txt", "保存成txt", "写入txt")):
            if "\\" in (query or "") or ":/" in q:
                return "write_file"
        if "写入文件" in q and ("\\" in (query or "") or ":/" in q):
            return "write_file"
        if "mkdir" in q:
            return "local_shell"
        if "盘" in q and ("文件夹" in q or "目录" in q) and any(
            k in q for k in ("创建", "新建", "建立", "建", "mkdir")
        ):
            return "local_shell"
        if any(
            k in q
            for k in (
                "创建文件夹",
                "新建文件夹",
                "创建目录",
                "建立文件夹",
                "本机",
                "本地d盘",
                "本地e盘",
                "本地c盘",
            )
        ):
            if "盘" in q or "mkdir" in q or "目录" in q or "文件夹" in q:
                return "local_shell"
        return None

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

    @staticmethod
    def _messages_include_live_user_images(messages: List[Dict[str, Any]]) -> bool:
        """OpenAI 请求里若仍含 image_url，硅基等 VL 网关常与 tools 二选一，需省略 tools。"""
        for m in messages:
            if m.get("role") != "user":
                continue
            c = m.get("content")
            if isinstance(c, list) and any(
                isinstance(p, dict) and p.get("type") == "image_url" for p in c
            ):
                return True
        return False

    def _strip_vision_pixels_from_history(self) -> None:
        """将已结束轮次中的用户图片从内存 transcript 转为纯文本，便于下一问正常 function calling。"""
        new_hist: List[Message] = []
        for m in self.conversation_history:
            if m.role != "user" or not m.content_parts:
                new_hist.append(m)
                continue
            if not any(isinstance(p, dict) and p.get("type") == "image_url" for p in m.content_parts):
                new_hist.append(m)
                continue
            new_hist.append(
                Message(
                    role="user",
                    content=self._user_message_image_placeholder(m),
                    content_parts=None,
                    tool_calls=m.tool_calls,
                    tool_call_id=m.tool_call_id,
                    name=m.name,
                    timestamp=m.timestamp,
                    metadata=dict(m.metadata),
                )
            )
        self.conversation_history = new_hist

    @staticmethod
    def _user_message_image_placeholder(m: Message) -> str:
        parts = m.content_parts or []
        texts = [str(p.get("text", "")).strip() for p in parts if isinstance(p, dict) and p.get("type") == "text"]
        n_img = sum(1 for p in parts if isinstance(p, dict) and p.get("type") == "image_url")
        body = "\n".join(t for t in texts if t) or (m.content or "").strip() or "（用户发送了图片）"
        return body + f"\n[本条曾含 {n_img} 张图片；像素已省略以便本对话继续使用工具]"

    def _history_to_openai(self, system_prompt: str) -> List[Dict[str, Any]]:
        msgs: List[Dict[str, Any]] = [{"role": "system", "content": system_prompt}]
        hist = self.conversation_history
        n = len(hist)
        for i, m in enumerate(hist):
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
            if m.role == "user" and m.content_parts:
                has_img = any(
                    isinstance(p, dict) and p.get("type") == "image_url" for p in m.content_parts
                )
                has_following = i + 1 < n
                if has_img and has_following:
                    msgs.append({"role": "user", "content": self._user_message_image_placeholder(m)})
                else:
                    msgs.append({"role": "user", "content": m.content_parts})
                continue
            msgs.append({"role": m.role, "content": m.content})
        return msgs

    @staticmethod
    def _openai_base_url_lower() -> str:
        return (os.environ.get("OPENAI_BASE_URL") or os.environ.get("SILICONFLOW_BASE_URL") or "").strip().lower()

    @staticmethod
    def _is_siliconflow_like_gateway() -> bool:
        return "siliconflow" in BaseAgent._openai_base_url_lower()

    @staticmethod
    def _model_tag_suggests_vlm(model: str) -> bool:
        m = (model or "").lower()
        if "-vl-" in m or "/vl" in m or "vl-" in m:
            return True
        return "vision" in m and ("qwen" in m or "glm" in m)

    @staticmethod
    def _tool_routing_model(user_selected_model: str) -> str:
        """硅基上部分 Qwen-VL 在带 tools 时固定报 20037；工具轮改用支持 FC 的文本模型。"""
        if not BaseAgent._is_siliconflow_like_gateway():
            return user_selected_model
        if not BaseAgent._model_tag_suggests_vlm(user_selected_model):
            return user_selected_model
        alt = (os.environ.get("SEICLAW_TOOL_MODEL") or "Qwen/Qwen2.5-72B-Instruct").strip()
        return alt or user_selected_model

    async def _llm_inference(self, system_prompt: str) -> Any:
        messages = self._history_to_openai(system_prompt)
        kwargs: Dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": 0.2,
            "timeout": self.llm_timeout_s,
            "max_tokens": self.max_output_tokens,
        }
        # 仅当本请求 messages 里仍有 image_url 时省略 tools（硅基 VL 常见 20037）；历史图片已压成纯文本后可恢复 tools。
        allow_tools = self._tool_choice != "none" and not self._messages_include_live_user_images(messages)
        if self.tools and self.tools.get_tool_schemas() and allow_tools:
            kwargs["tools"] = self.tools.get_tool_schemas()
            kwargs["tool_choice"] = self._tool_choice or "auto"
            routed = self._tool_routing_model(self.model)
            if routed != self.model:
                kwargs["model"] = routed
                self._agent_log(
                    f"本请求含 tools，硅基 VL 模型改为使用 {routed}（对话模型仍为 {self.model}，可通过 SEICLAW_TOOL_MODEL 覆盖）"
                )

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

    async def _execute_tools(self, tool_calls: Any, *, tool_log_once: Optional[set[str]] = None) -> List[Dict[str, Any]]:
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
            should_emit = tool_log_once is None or name not in tool_log_once
            started_at = time.perf_counter()
            if should_emit:
                self._emit_event("tool_start", {"name": name, "args": args})
            tool = self.tools.get_tool(name)
            if not tool:
                if should_emit:
                    self._emit_event(
                        "tool_end",
                        {"name": name, "ok": False, "error": f"unknown tool: {name}", "elapsed_s": 0.0},
                    )
                    if tool_log_once is not None:
                        tool_log_once.add(name)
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
                elapsed_s = round(time.perf_counter() - started_at, 2)
                if should_emit:
                    self._emit_event("tool_end", {"name": name, "ok": True, "elapsed_s": elapsed_s})
                    if tool_log_once is not None:
                        tool_log_once.add(name)
                results.append(
                    {
                        "tool_call_id": call.id,
                        "name": name,
                        "content": json.dumps(payload, ensure_ascii=False) if not isinstance(payload, str) else payload,
                    }
                )
            except Exception as e:
                elapsed_s = round(time.perf_counter() - started_at, 2)
                if should_emit:
                    self._emit_event("tool_end", {"name": name, "ok": False, "error": str(e), "elapsed_s": elapsed_s})
                    if tool_log_once is not None:
                        tool_log_once.add(name)
                results.append(
                    {
                        "tool_call_id": call.id,
                        "name": name,
                        "content": json.dumps({"error": str(e)}, ensure_ascii=False),
                    }
                )
        return results
