from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field

from agent_framework.defaults import DEFAULT_LLM_MODEL


class LLMConfig(BaseModel):
    model: str = Field(default_factory=lambda: os.environ.get("OPENAI_MODEL", DEFAULT_LLM_MODEL))
    api_key_env: str = "OPENAI_API_KEY"
    base_url_env: str = "OPENAI_BASE_URL"


class MemoryConfig(BaseModel):
    mode: Literal["none", "hybrid_inmemory"] = "hybrid_inmemory"


class HarnessConfig(BaseModel):
    """Project-level agent harness (claw-style: declarative surface for CLI / services)."""

    version: int = 1
    name: str = "default-agent"
    llm: LLMConfig = Field(default_factory=LLMConfig)
    memory: MemoryConfig = Field(default_factory=MemoryConfig)
    max_iterations: int = 12
    verbose: bool = True


def load_harness_config(config_file: Optional[Path] = None) -> HarnessConfig:
    """Load JSON from *config_file*; if missing, return defaults (env still applies at runtime)."""
    p = config_file if config_file is not None else (Path.cwd() / ".agent.json")
    if not p.is_file():
        return HarnessConfig()
    data: Any = json.loads(p.read_text(encoding="utf-8"))
    return HarnessConfig.model_validate(data)
