from __future__ import annotations

import re
from typing import Any, Dict, Optional, Tuple

from agent_framework.core.agent import BaseAgent
from agent_framework.tools.registry import ToolRegistry


class ReActAgent(BaseAgent):
    """Optional ReAct-style text loop (useful without native tool calling)."""

    def _build_react_prompt(self, question: str) -> str:
        names = ", ".join(self.tools.get_tool_names()) if self.tools else ""
        return f"""使用以下格式回答问题：

Question: {question}
Thought: 你应该思考做什么
Action: 要采取的操作，应该是 [{names}] 中的一个
Action Input: JSON 参数字符串（例如 {{"query":"..."}}）
...（Thought/Action/Action Input/Observation 可重复）
Thought: 我现在知道最终答案了
Answer: 对原始问题的最终答案

开始!

Question: {question}
Thought:"""

    async def run_react(self, user_input: str) -> str:
        prompt = self._build_react_prompt(user_input)
        for _ in range(self.max_iterations):
            response = await self.llm.chat.completions.create(
                model=self.model,
                messages=[{"role": "user", "content": prompt}],
                temperature=0.2,
            )
            text = response.choices[0].message.content or ""
            thought, action, action_input = self._parse_react_response(text)

            if not action:
                m = re.search(r"Answer:\s*(.+)", text, flags=re.S)
                return (m.group(1).strip() if m else text.strip()) or thought

            if not self.tools:
                return "未配置工具，无法执行 Action"

            observation = await self._execute_react_action(action, action_input)
            prompt += f"\n{text}\nObservation: {observation}\nThought:"

        return "无法在指定迭代次数内完成"

    async def _execute_react_action(self, action: str, action_input: Optional[str]) -> str:
        tool = self.tools.get_tool(action.strip()) if self.tools else None
        if not tool:
            return f"未知工具: {action}"
        import json

        args: Dict[str, Any] = {}
        if action_input:
            try:
                args = json.loads(action_input)
            except json.JSONDecodeError:
                args = {"input": action_input}
        try:
            out = await tool.execute(**args)
            return out if isinstance(out, str) else json.dumps(out, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"error": str(e)}, ensure_ascii=False)

    def _parse_react_response(self, response: str) -> Tuple[str, Optional[str], Optional[str]]:
        thought = ""
        action: Optional[str] = None
        action_input: Optional[str] = None
        for line in response.splitlines():
            s = line.strip()
            if s.lower().startswith("thought:"):
                thought = s.split(":", 1)[1].strip()
            elif s.lower().startswith("action:") and not s.lower().startswith("action input:"):
                action = s.split(":", 1)[1].strip()
            elif s.lower().startswith("action input:"):
                action_input = s.split(":", 1)[1].strip()
        return thought, action, action_input
