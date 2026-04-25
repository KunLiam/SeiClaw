import pytest

from agent_framework.tools.decorators import tool
from agent_framework.tools.registry import ToolRegistry


@pytest.mark.asyncio
async def test_tool_execute_async() -> None:
    @tool(name="add", description="add")
    async def add(a: int, b: int) -> int:
        return a + b

    assert add.name == "add"
    assert await add.execute(a=2, b=3) == 5


@pytest.mark.asyncio
async def test_tool_execute_sync() -> None:
    @tool(name="mul", description="mul")
    def mul(a: int, b: int) -> int:
        return a * b

    assert await mul.execute(a=2, b=3) == 6


def test_registry_schemas() -> None:
    reg = ToolRegistry()

    @tool(name="x", description="xd")
    async def x(q: str) -> str:
        return q

    reg.register(x)
    assert "x" in reg.get_tool_names()
    assert reg.get_tool("x") is x
    schemas = reg.get_tool_schemas()
    assert schemas[0]["function"]["name"] == "x"
