# SeiClaw

面向生产的 Agent 框架：**LLM + 记忆 + 工具（多轮 Function Calling）+ 规划器 + 可选 ReAct**，并带 **CLI（会话、配置、健康检查）**。

PyPI / 安装名：`seiclaw`。源码与导入使用的 Python 包目录为 `src/agent_framework/`（导入示例见下文）。

## 项目结构

```text
SeiClaw/
├── pyproject.toml          # 包元数据、依赖、入口 agentfw
├── requirements.txt
├── .env.example            # 环境变量模板
├── .agent.example.json     # CLI 可选配置示例
├── agentfw.cmd / agentfw.ps1   # Windows 下快捷调用 CLI（可选）
├── examples/
│   └── customer_service.py     # 通用智能体演示（默认多轮）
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
| ---- | ---- |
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

推荐用 `.env`（一次配置，长期生效，不用每次手动 set 变量）：

1) 在项目根新建 `.env`（可直接复制 `.env.example`）  
2) 至少填写以下内容：

```env
# 二选一：OPENAI 官方或兼容网关 Key
OPENAI_API_KEY=sk-xxxx
# 或
# SILICONFLOW_API_KEY=sk-xxxx

# 可选：兼容网关地址（硅基流动示例）
OPENAI_BASE_URL=https://api.siliconflow.cn/v1

# 模型名：OpenAI 可不填（默认 gpt-4o-mini），兼容网关建议显式填写
OPENAI_MODEL=Qwen/Qwen2.5-72B-Instruct
```

变量说明：

- `OPENAI_API_KEY`：OpenAI 或兼容网关 Key（最常用）
- `SILICONFLOW_API_KEY`：硅基流动 Key（和上面二选一）
- `OPENAI_BASE_URL`：使用兼容网关时填写（如硅基）
- `OPENAI_MODEL`：模型 ID；使用兼容网关时通常必须和平台模型广场一致
- `REDIS_URL`：仅在你使用 Redis 短期记忆时需要

读取行为：

- `agentfw` / `python -m agent_framework ...` 会自动读取项目根 `.env`
- `python examples/customer_service.py` 也会自动读取 `.env`
- 已在终端里手动设置的变量优先，不会被 `.env` 覆盖

如果你不想用 `.env`，也可以手动设置：

### Windows PowerShell（仅当前终端有效）

```powershell
$env:OPENAI_API_KEY="sk-xxxx"
$env:OPENAI_MODEL="gpt-4o-mini"
```

### Windows PowerShell（用户级长期生效）

```powershell
setx OPENAI_API_KEY "sk-xxxx"
setx OPENAI_MODEL "gpt-4o-mini"
```

执行 `setx` 后请重新打开终端。

## 快速运行

**CLI：**

```bash
pip install -e .
agentfw doctor
# 或
python -m agent_framework doctor
```

**通用智能体示例：**

```bash
pip install -e .
# 先在 .env 里设置 OPENAI_API_KEY（兼容网关再加 BASE_URL、MODEL）：
python examples/customer_service.py
# 单轮问答：
python examples/customer_service.py --single "你好，介绍一下你自己"
# 打开迭代日志：
python examples/customer_service.py -v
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
