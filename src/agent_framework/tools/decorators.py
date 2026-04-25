from __future__ import annotations

import inspect
from typing import Any, Callable, Optional, Type

from agent_framework.tools.base import Tool


def _json_schema_type(py_type: Any) -> str:
    if py_type is int:
        return "integer"
    if py_type is float:
        return "number"
    if py_type is bool:
        return "boolean"
    if py_type is list or getattr(py_type, "__origin__", None) is list:
        return "array"
    if py_type is dict or getattr(py_type, "__origin__", None) is dict:
        return "object"
    return "string"


def tool(*, name: Optional[str] = None, description: Optional[str] = None) -> Callable[[Callable[..., Any]], Tool]:
    def decorator(func: Callable[..., Any]) -> Tool:
        sig = inspect.signature(func)
        properties: Dict[str, Any] = {}
        required: list[str] = []

        for param_name, param in sig.parameters.items():
            if param_name in ("self", "cls"):
                continue
            ann = param.annotation if param.annotation is not inspect.Parameter.empty else str
            prop_type = _json_schema_type(ann) if isinstance(ann, type) else "string"
            properties[param_name] = {"type": prop_type, "description": f"Parameter `{param_name}`"}
            if param.default is inspect.Parameter.empty:
                required.append(param_name)

        parameters: Dict[str, Any] = {
            "type": "object",
            "properties": properties,
            "required": required,
        }

        return Tool(
            name=name or func.__name__,
            description=description or (inspect.getdoc(func) or "").strip() or func.__name__,
            parameters=parameters,
            function=func,
        )

    return decorator
