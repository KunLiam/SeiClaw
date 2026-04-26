from __future__ import annotations

import os
import shlex
import subprocess
from typing import List

from agent_framework.harness.env_flags import seiclaw_feature_enabled
from agent_framework.tools.base import Tool
from agent_framework.tools.decorators import tool


def _is_adb_enabled() -> bool:
    return seiclaw_feature_enabled("SEICLAW_ENABLE_ADB", default=True)


def _guard_adb_enabled() -> str | None:
    if _is_adb_enabled():
        return None
    return "ADB 工具已关闭（SEICLAW_ENABLE_ADB=0）。在设置中勾选并保存可重新开启。"


def _run_adb(args: list[str], timeout_s: int = 20) -> str:
    try:
        proc = subprocess.run(
            ["adb", *args],
            capture_output=True,
            text=True,
            timeout=timeout_s,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
    except FileNotFoundError:
        return "未找到 adb 命令。请先安装 Android Platform Tools，并确保 `adb` 在 PATH 中。"
    except subprocess.TimeoutExpired:
        return f"adb 命令超时（>{timeout_s}s）。请检查设备连接状态。"
    out = (proc.stdout or "").strip()
    err = (proc.stderr or "").strip()
    if proc.returncode != 0:
        return f"adb 执行失败（code={proc.returncode}）：{err or out or '无输出'}"
    return out or "(无输出)"


@tool(name="adb_list_devices", description="列出当前通过 adb 连接的 Android 设备。")
def adb_list_devices() -> str:
    guard = _guard_adb_enabled()
    if guard:
        return guard
    return _run_adb(["devices", "-l"])


def _is_safe_shell_command(command: str) -> bool:
    c = (command or "").strip().lower()
    if not c:
        return False
    blocked_prefixes = (
        "reboot",
        "root",
        "remount",
        "install",
        "uninstall",
        "push ",
        "pull ",
        "rm ",
        "setprop ",
        "svc ",
    )
    return not any(c.startswith(p) for p in blocked_prefixes)


@tool(
    name="adb_shell",
    description=(
        "在 Android 设备上执行 adb shell 命令（受安全限制，只允许只读/诊断类命令）。"
        "可选 device_id 指定设备。"
    ),
)
def adb_shell(command: str, device_id: str = "") -> str:
    guard = _guard_adb_enabled()
    if guard:
        return guard
    if not _is_safe_shell_command(command):
        return "该命令属于高风险操作，已被拒绝。请使用只读诊断类命令（如 getprop、pm list、dumpsys）。"
    base: list[str] = []
    if device_id.strip():
        base += ["-s", device_id.strip()]
    # Use shlex split to avoid accidental shell metachar parsing.
    split_cmd = shlex.split(command)
    return _run_adb([*base, "shell", *split_cmd], timeout_s=30)


@tool(name="adb_getprop", description="读取设备属性（adb shell getprop），可选 device_id。")
def adb_getprop(prop_name: str = "", device_id: str = "") -> str:
    guard = _guard_adb_enabled()
    if guard:
        return guard
    base: list[str] = []
    if device_id.strip():
        base += ["-s", device_id.strip()]
    if prop_name.strip():
        return _run_adb([*base, "shell", "getprop", prop_name.strip()], timeout_s=20)
    return _run_adb([*base, "shell", "getprop"], timeout_s=20)


def builtin_adb_tools() -> List[Tool]:
    return [adb_list_devices, adb_shell, adb_getprop]

