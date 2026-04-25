# SeiClaw

面向生产的 Agent 框架：**LLM + 记忆 + 工具（多轮 Function Calling）+ 规划器 + 可选 ReAct**，并带 **CLI（会话、配置、健康检查）**。

PyPI / 安装名：`seiclaw`。源码与导入使用的 Python 包目录为 `src/agent_framework/`（导入示例见下文）。

## 项目结构

```
SeiClaw/
├── pyproject.toml          # 包元数据、依赖、入口 agentfw
├── requirements.txt
├── .env.example            # 环境变量模板
├── .agent.example.json     # CLI 可选配置示例
├── agentfw.cmd / agentfw.ps1   # Windows 下快捷调用 CLI（可选）
├── examples/
│   └── customer_service.py     # 智能客服演示
├── tests/
└── src/
    └── agent_framework/
        ├── __main__.py         # python -m agent_framework
        ├── cli.py              # agentfw 入口
        ├── core/               # BaseAgent、ReAct、TaskPlanner
        ├── memory/             # 短期 / 长期 / HybridMemory
        ├── tools/              # 注册表、@tool、内置工具
        ├── harness/            # 配置、会话落盘、协调占位
        └── evaluators/         # token / 耗时等轻量统计
```

| 区域 | 作用 |
|------|------|
| `core` | `BaseAgent` 主循环；`ReActAgent`；`TaskPlanner` 拆任务并调用 `agent.run` |
| `memory` | `HybridMemory`（短期 + 长期）；长期默认内存向量检索，可选 Redis 短期 |
| `tools` | `ToolRegistry`、`@tool`、与 OpenAI tools 对齐的 JSON Schema |
| `harness` | `.agent.json`、会话目录、与 CLI 联动的工程层 |
| `evaluators` | 可选的性能 / 用量统计扩展点 |

## 环境

- Python **3.10+**
- 使用 `openai` 的 `AsyncOpenAI`（兼容 OpenAI 及多数 OpenAI 兼容网关）

## 安装

在仓库根目录：

```bash
pip install -e .
# 可选：开发依赖（pytest）
pip install -e ".[dev]"
```

安装后提供命令 **`agentfw`**。若命令不在 PATH（常见于 Windows 用户级安装），请使用：

```bash
python -m agent_framework doctor
python -m agent_framework prompt "用一句话介绍你自己" --session demo
python -m agent_framework chat --session demo
```

可选：`agentfw doctor --network`。会话默认写在 `./.agent/sessions/`；可在项目根放 `.agent.json`（参考 `.agent.example.json`）或 `--config` 指定路径。

**Windows 提示：** 用户目录下的 Python `Scripts` 可能未加入 PATH；可用 `python -c "import sysconfig; print(sysconfig.get_path('scripts'))"` 查看脚本路径，或在本仓库根执行 `.\agentfw.cmd doctor`（不要用裸 `agentfw`，当前目录不在 PATH）。

## 配置

复制 `.env.example` 为 `.env`，至少配置：

- `OPENAI_API_KEY`：官方 Key 或兼容网关的 `sk-…`。也支持 **`SILICONFLOW_API_KEY`**（与 OpenAI Key 二选一语义由框架处理）。
- 可选：`OPENAI_BASE_URL`（例如硅基流动 `https://api.siliconflow.cn/v1`，保留末尾 `/v1`）
- 可选：`REDIS_URL`（若使用基于 Redis 的短期记忆）
- 可选：`OPENAI_MODEL`（默认 `gpt-4o-mini`；换网关时改为该平台模型 ID）

在仓库根运行 CLI 时，若存在 `.env` 会自动加载（不覆盖已在 shell 里设置过的变量）。

## 快速运行

**CLI：**

```bash
pip install -e .
agentfw doctor
# 或
python -m agent_framework doctor
```

**客服示例：**

```bash
pip install -e .
# 设置 OPENAI_API_KEY（及按需的 BASE_URL、MODEL）后：
python examples/customer_service.py
# 多轮对话：
python examples/customer_service.py --chat
```

**最小代码（直接使用框架 API）：**

```python
import asyncio
import os
from openai import AsyncOpenAI

from agent_framework import BaseAgent, HybridMemory, ToolRegistry, tool
from agent_framework.memory.long_term import InMemoryLongTermMemory
from agent_framework.memory.short_term import InMemoryShortTermMemory

@tool(name="add", description="整数相加")
async def add(a: int, b: int) -> int:
    return a + b

async def main():
    reg = ToolRegistry()
    reg.register(add)

    llm = AsyncOpenAI(api_key=os.environ["OPENAI_API_KEY"])
    memory = HybridMemory(InMemoryShortTermMemory(), InMemoryLongTermMemory())

    agent = BaseAgent(
        llm,
        model=os.environ.get("OPENAI_MODEL", "gpt-4o-mini"),
        memory_manager=memory,
        tool_registry=reg,
    )
    print(await agent.run("请用工具计算 12+30"))

asyncio.run(main())
```

## 测试

```bash
pytest -q
```
