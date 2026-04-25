from __future__ import annotations

from typing import Optional

from openai import AsyncOpenAI

from agent_framework.core.agent import BaseAgent
from agent_framework.harness.config import HarnessConfig
from agent_framework.harness.secrets import api_key_env_chain, resolve_api_key, resolve_base_url
from agent_framework.memory.hybrid import HybridMemory
from agent_framework.memory.long_term import InMemoryLongTermMemory
from agent_framework.memory.short_term import InMemoryShortTermMemory
from agent_framework.tools.registry import ToolRegistry


def build_llm_client(cfg: HarnessConfig) -> AsyncOpenAI:
    key, key_src = resolve_api_key(cfg.llm)
    if not key:
        names = ", ".join(api_key_env_chain(cfg.llm))
        raise RuntimeError(f"Missing API key: tried env vars: {names}")
    base, _base_src = resolve_base_url(cfg.llm)
    return AsyncOpenAI(api_key=key, base_url=base)


def build_memory(cfg: HarnessConfig):
    if cfg.memory.mode == "none":
        return None
    if cfg.memory.mode == "hybrid_inmemory":
        return HybridMemory(short_term=InMemoryShortTermMemory(), long_term=InMemoryLongTermMemory())
    raise ValueError(f"Unknown memory mode: {cfg.memory.mode}")


def build_base_agent_from_config(
    cfg: HarnessConfig,
    *,
    tools: Optional[ToolRegistry] = None,
) -> BaseAgent:
    client = build_llm_client(cfg)
    return BaseAgent(
        client,
        model=cfg.llm.model,
        memory_manager=build_memory(cfg),
        tool_registry=tools,
        max_iterations=cfg.max_iterations,
        verbose=cfg.verbose,
    )
