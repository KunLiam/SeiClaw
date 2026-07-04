# KunClaw 整体框架总览

这份文档用最直白的方式解释 `KunClaw` 的分层结构、每层主要方法（函数/类）、以及层与层之间如何连接。

---

## 1) 一句话理解这个项目

KunClaw 是一个“可配置的智能体框架”：

- 接收用户输入（CLI / GUI / 脚本）
- 由 `BaseAgent` 驱动多轮推理
- 按需调用工具（Function Calling）
- 同时结合短期/长期记忆
- 最后返回答案并保存会话

---

## 2) 总体分层（从外到内）

### A. 入口层（Interface Layer）

负责“用户怎么把问题送进来”。

- `src/agent_framework/cli.py`
  - `main()`：CLI 总入口（`doctor` / `prompt` / `chat`）
  - `_cmd_prompt()`：单轮问答入口
  - `_cmd_chat()`：多轮会话入口（可持久化）
  - `_cmd_doctor()`：健康检查与网络连通检查
- `src/agent_framework/gui/app.py`
  - `DesktopChatApp`：桌面聊天窗口
  - `_on_send()` / `_run_turn()`：收集输入并异步调用 `agent.run()`
- `examples/customer_service.py`
  - 示例入口，展示如何构造 Agent 并进入单轮或多轮对话

这层只负责“接入与交互”，不负责核心推理逻辑。

---

### B. 编排层（Orchestration Layer / Core）

负责“智能体如何一步步思考并行动”。

- `src/agent_framework/core/agent.py`
  - `BaseAgent.run()`：主循环（最核心）
    1. 追加用户消息到历史
    2. 调 `_retrieve_context()` 取记忆上下文
    3. 调 `_build_system_prompt()` 组装系统提示词
    4. 调 `_llm_inference()` 请求模型
    5. 若模型返回 `tool_calls`，则 `_execute_tools()` 执行工具并继续下一轮
    6. 若没有工具调用，输出最终答案并写回记忆
  - `_history_to_openai()`：把内部 `Message` 转 OpenAI 消息格式
  - `_serialize_tool_calls()`：工具调用结构标准化
- `src/agent_framework/core/react.py`
  - `ReActAgent.run_react()`：可选 ReAct 文本链路（不依赖原生 tool calling 时可用）
- `src/agent_framework/core/planner.py`
  - `TaskPlanner.plan()`：把大目标拆成任务列表
  - `TaskPlanner.execute_plan()`：按顺序调用 `agent.run()` 执行子任务
- `src/agent_framework/core/types.py`
  - `AgentState`：`IDLE/THINKING/ACTING/...`
  - `Message`：统一消息结构（支持 tool 消息）

这层是“控制中枢”。

---

### C. 能力层（Capabilities Layer）

负责“智能体可用的能力：记忆 + 工具”。

#### C1. 记忆子层（Memory）

- `src/agent_framework/memory/base.py`
  - `MemoryBackend` 抽象接口：`add()` / `search()`
- `src/agent_framework/memory/short_term.py`
  - `InMemoryShortTermMemory`：进程内短期记忆（FIFO）
  - `ShortTermMemory`：Redis 短期记忆（带 TTL）
- `src/agent_framework/memory/long_term.py`
  - `InMemoryLongTermMemory`：向量相似度检索（基于 embedding）
  - `LongTermMemory`：外部向量库适配器
- `src/agent_framework/memory/hybrid.py`
  - `HybridMemory.remember()`：先写短期，高重要性再写长期
  - `HybridMemory.search()`：合并短期+长期检索结果
- `src/agent_framework/memory/embeddings.py`
  - `hash_embed()`：演示用伪 embedding
  - `make_openai_embedder()`：OpenAI embedding 适配

#### C2. 工具子层（Tools）

- `src/agent_framework/tools/base.py`
  - `Tool.execute()`：统一执行同步/异步工具
  - `Tool.to_openai_schema()`：导出 Function Calling schema
- `src/agent_framework/tools/decorators.py`
  - `@tool`：把普通函数包装为 `Tool`，自动推断参数 schema
- `src/agent_framework/tools/registry.py`
  - `ToolRegistry.register()/get_tool()/get_tool_schemas()`
- `src/agent_framework/tools/builtin/web_tools.py`
  - 内置工具：`get_weather` / `wikipedia_search` / `exchange_rate` / `random_fact`
  - `builtin_web_tools()`：一键拿到内置工具列表

这层回答“智能体有什么能力可调用”。

---

### D. 工程与装配层（Harness Layer）

负责“配置读取、对象装配、会话落盘、安全取密钥”。

- `src/agent_framework/harness/config.py`
  - `HarnessConfig` / `LLMConfig` / `MemoryConfig`
  - `load_harness_config()`：加载 `.agent.json`（没有就用默认）
- `src/agent_framework/harness/secrets.py`
  - `resolve_api_key()` / `resolve_base_url()`：从环境变量链路解析密钥和网关地址
- `src/agent_framework/harness/factory.py`
  - `build_llm_client()`：创建 `AsyncOpenAI`
  - `build_memory()`：按配置构建记忆后端
  - `build_base_agent_from_config()`：装配 `BaseAgent`
- `src/agent_framework/harness/session.py`
  - `SessionStore.load()/save()`：会话文件持久化到 `.agent/sessions`
- `src/agent_framework/harness/coordinator.py`
  - `InProcessEventBus`：轻量事件总线（扩展点）

这层是“工厂 + 配置中心 + 持久化桥梁”。

---

### E. 评估与基础工具层（Support Layer）

- `src/agent_framework/evaluators/cost.py`
  - `CostTracker.record_usage()` / `estimate_usd()`
- `src/agent_framework/evaluators/performance.py`
  - `LatencyTracker.span()`：异步耗时埋点
- `src/agent_framework/utils/logger.py`
  - `get_logger()`：统一日志输出

这层是可观测性与工程辅助，不直接参与主业务决策。

---

## 3) 层与层之间如何连接（关键调用链）

下面是最常见的 CLI 多轮对话链路（`agentfw chat`）：

1. 用户在 CLI 输入问题  
2. `cli.py` 的 `_cmd_chat()` 调用 `build_base_agent_from_config()` 组装 Agent  
3. `factory.py` 创建：
   - LLM 客户端（`AsyncOpenAI`）
   - 记忆模块（如 `HybridMemory`）
   - `BaseAgent`
4. `_cmd_chat()` 每轮调用 `agent.run(user_text)`  
5. `BaseAgent.run()` 内部：
   - 从 `memory.search()` 拉上下文
   - 生成系统提示词
   - 调 LLM（可携带 `tools schema`）
   - 若有 `tool_calls`，通过 `ToolRegistry.get_tool()` 找到工具并 `Tool.execute()`
   - 把工具返回结果作为 `tool` 消息回灌给 LLM
   - 直到生成最终答案
6. `BaseAgent` 将问答写入记忆（`remember/add`）  
7. CLI 侧 `SessionStore.save()` 把 `conversation_history` 落盘  
8. 下次同 session 继续读取 `SessionStore.load()` 续聊

核心连接关系可以记成一句话：

`入口层(接入) -> Harness(装配) -> Core(编排) <-> Memory/Tools(能力) -> Evaluator/Logger(观测) -> Session(持久化)`

---

## 4) 每层职责边界（避免混乱）

- 入口层：只负责“收发消息、展示结果”
- Core 层：只负责“思考流程和状态机”
- Memory/Tools：只负责“能力实现”
- Harness：只负责“把配置变成可运行对象”
- Evaluators/Utils：只负责“统计、日志、辅助”

这种拆分让你后续扩展时更稳：

- 想换模型：改 `HarnessConfig + factory`
- 想加工具：写函数 + `@tool` + 注册到 `ToolRegistry`
- 想换记忆后端：实现 `MemoryBackend`
- 想改推理流程：改 `BaseAgent` 或切到 `ReActAgent`

---

## 5) 你后续最常改的 3 个点（实用建议）

1. **新增业务工具**
   - 在 `tools/builtin/` 或业务目录加 `@tool` 函数
   - 注册到 `ToolRegistry`
2. **调整“什么时候调用工具”**
   - 修改 `BaseAgent._build_system_prompt()` 或子类覆盖
3. **提升记忆质量**
   - 把长期记忆从 `InMemoryLongTermMemory` 换成真实向量库实现（`LongTermMemory` 适配）

---

如果你愿意，我下一步可以再给你补一版“面向初中生可读”的超简版架构图（5-8 行）放到 `README.md`，这样你每次打开项目就能秒懂整体流程。
