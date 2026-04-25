import pytest

from agent_framework.harness.config import LLMConfig
from agent_framework.harness.secrets import resolve_api_key, resolve_base_url


@pytest.fixture(autouse=True)
def _clear_key_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for k in ("OPENAI_API_KEY", "SILICONFLOW_API_KEY", "OPENAI_COMPAT_API_KEY", "OPENAI_BASE_URL", "SILICONFLOW_BASE_URL"):
        monkeypatch.delenv(k, raising=False)


def test_resolve_siliconflow_alias(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SILICONFLOW_API_KEY", "sk-sf")
    monkeypatch.setenv("SILICONFLOW_BASE_URL", "https://api.siliconflow.cn/v1")
    llm = LLMConfig()
    k, src = resolve_api_key(llm)
    assert k == "sk-sf"
    assert src == "SILICONFLOW_API_KEY"
    b, bsrc = resolve_base_url(llm)
    assert b == "https://api.siliconflow.cn/v1"
    assert bsrc == "SILICONFLOW_BASE_URL"


def test_openai_primary(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "sk-openai")
    monkeypatch.setenv("SILICONFLOW_API_KEY", "sk-sf")
    llm = LLMConfig()
    k, src = resolve_api_key(llm)
    assert k == "sk-openai"
    assert src == "OPENAI_API_KEY"
