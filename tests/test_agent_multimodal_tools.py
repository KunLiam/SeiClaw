import time

import pytest

from agent_framework.core.agent import BaseAgent
from agent_framework.core.types import Message


def test_infer_local_shell_colloquial_disk_folder() -> None:
    assert BaseAgent._infer_tool_from_query("在D盘创建文件夹YSQ") == "local_shell"
    assert BaseAgent._infer_tool_from_query("在D盘建文件夹YSQ") == "local_shell"


def test_infer_write_file_txt_path() -> None:
    assert (
        BaseAgent._infer_tool_from_query(r"把介绍做成txt文件放到 D:\YSQ\lk\a.txt") == "write_file"
    )


def test_tool_routing_model_siliconflow_vl(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENAI_BASE_URL", "https://api.siliconflow.cn/v1")
    monkeypatch.delenv("SEICLAW_TOOL_MODEL", raising=False)
    assert BaseAgent._tool_routing_model("Qwen/Qwen2.5-VL-32B-Instruct") == "Qwen/Qwen2.5-72B-Instruct"
    monkeypatch.setenv("SEICLAW_TOOL_MODEL", "Qwen/Qwen3-8B")
    assert BaseAgent._tool_routing_model("Qwen/Qwen2.5-VL-32B-Instruct") == "Qwen/Qwen3-8B"


def test_tool_routing_non_vl_unchanged(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENAI_BASE_URL", "https://api.siliconflow.cn/v1")
    assert BaseAgent._tool_routing_model("Qwen/Qwen2.5-72B-Instruct") == "Qwen/Qwen2.5-72B-Instruct"


def test_strip_vision_pixels_clears_content_parts() -> None:
    agent = BaseAgent(None, tool_registry=None)
    agent.conversation_history = [
        Message(
            role="user",
            content="看图",
            content_parts=[
                {"type": "text", "text": "看图"},
                {"type": "image_url", "image_url": {"url": "data:image/png;base64,xx"}},
            ],
            timestamp=time.time(),
        ),
        Message(role="assistant", content="是猫。", timestamp=time.time()),
    ]
    agent._strip_vision_pixels_from_history()
    u0 = agent.conversation_history[0]
    assert u0.content_parts is None
    assert "省略" in u0.content


def test_history_strips_past_user_images_for_api() -> None:
    agent = BaseAgent(None, tool_registry=None)
    agent.conversation_history = [
        Message(
            role="user",
            content="看图",
            content_parts=[
                {"type": "text", "text": "看图"},
                {"type": "image_url", "image_url": {"url": "data:image/png;base64,xx"}},
            ],
            timestamp=time.time(),
        ),
        Message(role="assistant", content="这是一只猫。", timestamp=time.time()),
        Message(role="user", content="在D盘建目录LK", timestamp=time.time()),
    ]
    msgs = agent._history_to_openai("system here")
    assert msgs[0] == {"role": "system", "content": "system here"}
    assert msgs[1]["role"] == "user"
    assert isinstance(msgs[1]["content"], str)
    assert "看图" in msgs[1]["content"]
    assert "省略" in msgs[1]["content"]
    assert msgs[2]["role"] == "assistant"
    assert msgs[3] == {"role": "user", "content": "在D盘建目录LK"}
    assert not agent._messages_include_live_user_images(msgs)


def test_live_images_only_on_latest_multimodal_turn() -> None:
    agent = BaseAgent(None, tool_registry=None)
    agent.conversation_history = [
        Message(
            role="user",
            content="x",
            content_parts=[
                {"type": "text", "text": "x"},
                {"type": "image_url", "image_url": {"url": "data:image/png;base64,yy"}},
            ],
            timestamp=time.time(),
        ),
    ]
    msgs = agent._history_to_openai("sys")
    assert isinstance(msgs[1]["content"], list)
    assert agent._messages_include_live_user_images(msgs)
