from __future__ import annotations

import os
from typing import List, Optional, Tuple

from agent_framework.harness.config import LLMConfig


def _dedupe(names: List[str]) -> List[str]:
    out: List[str] = []
    for n in names:
        if n and n not in out:
            out.append(n)
    return out


def api_key_env_chain(llm: LLMConfig) -> List[str]:
    """Try primary env from config, then common aliases (硅基 / 任意 OpenAI-compatible 网关)."""
    return _dedupe(
        [
            llm.api_key_env,
            "SILICONFLOW_API_KEY",
            "OPENAI_COMPAT_API_KEY",
        ]
    )


def base_url_env_chain(llm: LLMConfig) -> List[str]:
    return _dedupe(
        [
            llm.base_url_env,
            "SILICONFLOW_BASE_URL",
        ]
    )


def resolve_api_key(llm: LLMConfig) -> Tuple[Optional[str], str]:
    """Return (value, env_name_that_was_set). If missing, (None, primary env name)."""
    for name in api_key_env_chain(llm):
        v = os.environ.get(name)
        if v:
            return v, name
    return None, llm.api_key_env


def resolve_base_url(llm: LLMConfig) -> Tuple[Optional[str], str]:
    for name in base_url_env_chain(llm):
        v = os.environ.get(name)
        if v and str(v).strip():
            return str(v).strip(), name
    return None, llm.base_url_env
