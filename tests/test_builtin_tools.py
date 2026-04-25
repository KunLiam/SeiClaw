from agent_framework.tools.builtin import builtin_web_tools


def test_builtin_web_tool_names() -> None:
    tools = builtin_web_tools()
    names = sorted(t.name for t in tools)
    assert names == ["exchange_rate", "get_weather", "random_fact", "wikipedia_search"]
