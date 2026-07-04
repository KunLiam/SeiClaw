"""KunClaw 功能开关（环境变量）。未设置时默认开启，显式写 0/false/off 可关闭。"""

from __future__ import annotations

import os


def kunclaw_feature_enabled(name: str, *, default: bool = True) -> bool:
    """读取 ``name``：未设置或空串时用 ``default``；仅当明确为关闭语义时返回 False。"""
    raw = os.environ.get(name)
    if raw is None:
        return default
    s = str(raw).strip().lower()
    if s == "":
        return default
    if s in {"0", "false", "no", "off", "disabled"}:
        return False
    if s in {"1", "true", "yes", "on", "enabled"}:
        return True
    return default
