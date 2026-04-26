from __future__ import annotations

import re
from typing import Any, Dict, List

from agent_framework.core.agent import BaseAgent
from agent_framework.defaults import DEFAULT_LLM_MODEL


class TaskPlanner:
    def __init__(self, llm_client: Any, *, model: str = DEFAULT_LLM_MODEL) -> None:
        self.llm = llm_client
        self.model = model

    async def plan(self, goal: str) -> List[Dict[str, Any]]:
        prompt = f"""将以下目标分解为具体的、可执行的子任务列表。

目标：{goal}

请按以下格式输出（每行一个）：
1. 任务描述
2. 任务描述

要求：
- 每个任务应该独立且可执行
- 任务之间应该有逻辑顺序
- 尽量细化到可以直接执行"""

        response = await self.llm.chat.completions.create(
            model=self.model,
            messages=[{"role": "user", "content": prompt}],
            temperature=0.2,
        )
        text = response.choices[0].message.content or ""

        tasks: List[Dict[str, Any]] = []
        for line in text.splitlines():
            line = line.strip()
            if not line:
                continue
            m = re.match(r"^\d+\.\s*(.+)$", line)
            task_desc = m.group(1).strip() if m else line
            tasks.append({"task": task_desc, "order": len(tasks) + 1, "status": "pending", "dependencies": []})
        return tasks

    async def execute_plan(self, agent: BaseAgent, tasks: List[Dict[str, Any]]) -> Dict[str, Any]:
        completed: List[Dict[str, Any]] = []
        failed: List[Dict[str, Any]] = []

        for task in tasks:
            print(f"\n执行任务 {task['order']}: {task['task']}")
            try:
                result = await agent.run(task["task"])
                task["status"] = "completed"
                task["result"] = result
                completed.append(task)
            except Exception as e:
                task["status"] = "failed"
                task["error"] = str(e)
                failed.append(task)

        return {
            "success": len(failed) == 0,
            "completed_tasks": completed,
            "failed_tasks": failed,
            "final_result": completed[-1]["result"] if completed else None,
        }
