# KunClaw

面向生产的 Agent 框架：**LLM + 记忆 + 工具（多轮 Function Calling）+ 规划器 + 可选 ReAct**，并带 **CLI（会话、配置、健康检查）**。

PyPI / 安装名：`kunclaw`。源码与导入使用的 Python 包目录为 `src/agent_framework/`（导入示例见下文）。

## 项目结构

```text
KunClaw/
├── pyproject.toml          # 包元数据、依赖、入口 agentfw
├── requirements.txt
├── .env.example            # 环境变量模板
├── .agent.example.json     # CLI 可选配置示例
├── agentfw.cmd / agentfw.ps1   # Windows 下快捷调用 CLI（可选）
├── examples/
│   └── customer_service.py     # 通用智能体演示（默认多轮）
├── scripts/
│   ├── kunclaw_gui_launcher.py # Windows GUI 启动入口（给 PyInstaller 用）
│   └── build_exe.ps1           # 一键打包 exe
├── tests/
└── src/
    └── agent_framework/
        ├── __main__.py         # python -m agent_framework
        ├── cli.py              # agentfw 入口
        ├── core/               # BaseAgent、ReAct、TaskPlanner
        ├── memory/             # 短期 / 长期 / HybridMemory
        ├── tools/              # 注册表、@tool、内置工具
        ├── gui/                # 桌面聊天 UI（Tkinter）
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

# 模型名：可不填（默认 Qwen/Qwen2.5-72B-Instruct）；硅基等兼容网关须与控制台「模型列表」完全一致（否则会 20012）
# 发图/VL 可试：Qwen/Qwen2.5-VL-32B-Instruct（部分账号上 VL-7B 已不可用）
OPENAI_MODEL=Qwen/Qwen2.5-VL-32B-Instruct

# 可选：硅基上 VL 发工具请求时用哪个「纯文本」模型（默认 Qwen/Qwen2.5-72B-Instruct）
# KUNCLAW_TOOL_MODEL=Qwen/Qwen3-14B
```

变量说明：

- `OPENAI_API_KEY`：OpenAI 或兼容网关 Key（最常用）
- `SILICONFLOW_API_KEY`：硅基流动 Key（和上面二选一）
- `OPENAI_BASE_URL`：使用兼容网关时填写（如硅基）
- `OPENAI_MODEL`：模型 ID；使用兼容网关时**必须与平台控制台一致**。硅基若报 **20012 模型不存在**：核对 BASE_URL、余额/权限，并换控制台里仍上架的 ID（如先试 `Qwen/Qwen2.5-VL-32B-Instruct`）。使用 OpenAI 官方时请在 `.env` 自行填写 `gpt-4o-mini` 等 ID。
- `KUNCLAW_TOOL_MODEL`：可选；硅基 + VL 对话模型下，**仅**在调用 `write_file` / `local_shell` 等 tools 时使用的文本模型 ID（避免 20037）。不设时默认 `Qwen/Qwen2.5-72B-Instruct`。
- `REDIS_URL`：仅在你使用 Redis 短期记忆时需要

读取行为：

- `agentfw` / `python -m agent_framework ...` 会自动读取项目根 `.env`
- `python examples/customer_service.py` 也会自动读取 `.env`
- 已在终端里手动设置的变量优先，不会被 `.env` 覆盖

如果你不想用 `.env`，也可以手动设置：

### Windows PowerShell（仅当前终端有效）

```powershell
$env:OPENAI_API_KEY="sk-xxxx"
$env:OPENAI_MODEL="Qwen/Qwen2.5-72B-Instruct"
```

### Windows PowerShell（用户级长期生效）

```powershell
setx OPENAI_API_KEY "sk-xxxx"
setx OPENAI_MODEL "Qwen/Qwen2.5-72B-Instruct"
```

执行 `setx` 后请重新打开终端。

## 快速运行

### 三种使用方法（最短路径）

先在项目根准备好 `.env`（至少有 `OPENAI_API_KEY`，若使用兼容网关再加 `OPENAI_BASE_URL`、`OPENAI_MODEL`）。

1) **命令行多轮示例（直接跑 Python）**

```bash
python examples/customer_service.py
```

1) **桌面 GUI（开发环境直接启动）**

```bash
kunclaw-gui
```

1) **打包 Windows EXE（默认快速模式）**

```powershell
.\scripts\build_exe.ps1
```

打包完成后（默认 **目录模式**）：整个文件夹 `dist\KunClaw\`（内含 `KunClaw.exe` 与 `_internal\`），需整夹分发。若只要一个文件，见下文「打包 EXE」中的 `-OneFile`。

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

**桌面 UI（Windows）：**

```bash
pip install -e .
kunclaw-gui
# 或（不安装也能直接启动）
python scripts/kunclaw_gui_launcher.py
# 或（已安装后）
python -m agent_framework.gui.app
```

默认就是连续对话（多轮）；不再限定“政务客服”场景。

提示：

- UI 结构已调整为：左侧会话列表（新建/切换/删除）、中间聊天区、底部输入框 + 模型选择。
- 聊天区采用头像 + 消息气泡样式，并支持深色模式切换。
- 聊天消息支持鼠标选中复制与 `Ctrl+C`，同时支持右键复制（单条或整段会话）；输入框/设置输入项支持复制粘贴右键菜单。
- 左侧会话列表支持双击标题重命名。
- 连接配置放在左侧「设置」弹窗里，不再占用聊天主界面。
- 顶栏提供连接健康指示灯（绿/黄/红）；网络波动时会自动重试 1 次再报错。
- 工具调用支持可视化日志（如“正在调用工具：get_weather ...”“工具已完成：get_weather”）。
- 可以在「设置」弹窗里填写 `OPENAI_API_KEY / OPENAI_BASE_URL / OPENAI_MODEL`，点击「保存到 .env」后再点「重载配置」即可，无需手改文件。
- **ADB**：默认已启用（本机需安装 `adb` 并在 PATH）；不需要时在设置中取消勾选并保存，或设 `KUNCLAW_ENABLE_ADB=0`。
- **图片识别**：输入框旁点「图片」可选最多 4 张图（单张建议 ≤5MB），与文字一起发送；需选用**支持视觉（VLM）**的模型 ID（硅基流动请到控制台复制**完整模型名**）。**仅在本轮请求仍携带图片像素时**不向 API 附带 `tools`（避免硅基等 20037）；助手每轮回复后会把**已结束的用户发图**从内存里改成纯文字摘要，便于接着用 **`write_file` / `local_shell`** 等工具（例如先发图再让模型把说明写入 `D:\\YSQ\\lk\\note.txt`）。
- **硅基 + VL + 工具**：硅基上部分 Qwen-VL 在**任意**带 `tools` 的请求里会报 **20037**。框架在检测到硅基网关且当前对话模型为 VL 时，**仅在发起含 tools 的补全**时自动改用 `KUNCLAW_TOOL_MODEL`（默认 `Qwen/Qwen2.5-72B-Instruct`）；看图、纯聊天仍用你在界面选的 VL 模型。若默认工具模型在你账号不可用，请在 `.env` 设置可用的文本模型 ID，例如：`KUNCLAW_TOOL_MODEL=Qwen/Qwen3-14B`。
- **本机命令**：默认已启用 `local_shell`（可在设置中关闭并保存到 `.env`）。模型可在用户要求下执行 `cmd` 命令（如 `mkdir D:\\YSQ`）；具有较高安全风险，生产环境若不需要请设为 `KUNCLAW_ENABLE_HOST_SHELL=0`。
- `OPENAI_API_KEY` 支持「显示/隐藏」切换，避免误输；并可点击「测试连接」即时验证 key + base_url + model 是否可用。
- 如果缺少 API Key，窗口不会退出；补全后点「重载配置」即可继续使用。
- 终端偶尔出现 `libpng warning: tRNS: invalid with alpha channel`，通常是 Tk 图形库输出的图片警告，不影响聊天与打包 exe。

## 打包 EXE（Windows）

在项目根执行：

```powershell
# 快速模式（默认，日常使用，速度更快）
.\scripts\build_exe.ps1

# 发布模式（慢一些：clean + 升级 pip）
.\scripts\build_exe.ps1 -Release

# 单文件 exe（无 _internal 文件夹；只发一个 KunClaw.exe，但文件体积与「目录模式」相近，冷启动会慢一些）
.\scripts\build_exe.ps1 -OneFile
.\scripts\build_exe.ps1 -Release -OneFile
```

说明：

- 快速模式会跳过重复安装，并排除常见重依赖（如 jupyter/pandas/scipy 等）以缩短打包时间。
- 发布模式会执行 clean 并使用更完整的依赖收集策略（兼容性优先，速度更慢）。
- **目录模式（默认）**：产物为 `dist\KunClaw\KunClaw.exe` + `dist\KunClaw\_internal\`，需整夹复制给别人。
- **单文件模式（`-OneFile`）**：产物为 `dist\KunClaw.exe` 一个文件；依赖仍全部打在里面，**总体积不会明显变小**，只是分发时不用带 `_internal` 文件夹。

产物位置：`dist\KunClaw\`（默认）或 `dist\KunClaw.exe`（`-OneFile`）

使用注意：

- 把 `.env` 放在 `KunClaw.exe` 同目录（最简单）
- 或提前在系统环境变量里设置 `OPENAI_API_KEY`
- 若使用兼容网关（如硅基流动），还要设置 `OPENAI_BASE_URL` 与 `OPENAI_MODEL`
- **ADB / 本机 shell**：默认**开启**（无需写 .env）。若需关闭，在设置中取消勾选并保存，或设置 `KUNCLAW_ENABLE_ADB=0`、`KUNCLAW_ENABLE_HOST_SHELL=0`
- 若模型回答经常被截断，可在 `.env` 调高 `KUNCLAW_MAX_OUTPUT_TOKENS`（默认 `1400`）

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
        model=os.environ.get("OPENAI_MODEL", "Qwen/Qwen2.5-72B-Instruct"),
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
