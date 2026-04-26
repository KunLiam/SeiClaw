"""本机 shell 命令工具（高风险；默认开启，可用 SEICLAW_ENABLE_HOST_SHELL=0 关闭）。"""

from __future__ import annotations

import os
import subprocess
from typing import Any, Dict, List

from agent_framework.harness.env_flags import seiclaw_feature_enabled
from agent_framework.tools.base import Tool
from agent_framework.tools.decorators import tool


def _is_host_shell_enabled() -> bool:
    return seiclaw_feature_enabled("SEICLAW_ENABLE_HOST_SHELL", default=True)


def _truncate(s: str, limit: int) -> str:
    if len(s) <= limit:
        return s
    return s[: limit - 20] + "\n... (输出已截断) ..."


_WRITE_FILE_MAX_BYTES = 256 * 1024


@tool(
    name="write_file",
    description=(
        "将 UTF-8 文本写入本机路径（适合 .txt / .md / .json 等）。父目录不存在时会自动创建。"
        "用户要求把上一段说明、摘要、代码保存到指定文件时优先使用本工具，避免用 cmd 的 echo 处理中文与转义。"
        "参数 path 为完整路径；content 为文件正文；append 为 true 时在文件末尾追加而非覆盖。"
    ),
)
def write_file(path: str, content: str, append: bool = False) -> Dict[str, Any]:
    if not _is_host_shell_enabled():
        return {
            "ok": False,
            "error": "本机文件工具已关闭（SEICLAW_ENABLE_HOST_SHELL=0）。在设置中勾选并保存可重新开启。",
        }
    p = (path or "").strip().strip('"').strip("'")
    if not p:
        return {"ok": False, "error": "path 为空。"}
    raw = content if content is not None else ""
    b = raw.encode("utf-8")
    if len(b) > _WRITE_FILE_MAX_BYTES:
        return {"ok": False, "error": f"content 超过 {_WRITE_FILE_MAX_BYTES} 字节，请缩短或分多次写入。"}
    try:
        abs_path = os.path.abspath(p)
        parent = os.path.dirname(abs_path)
        if parent and not os.path.isdir(parent):
            os.makedirs(parent, exist_ok=True)
        mode = "a" if append else "w"
        with open(abs_path, mode, encoding="utf-8", newline="") as f:
            f.write(raw)
    except OSError as exc:
        return {"ok": False, "error": str(exc)}
    return {"ok": True, "path": abs_path, "bytes_written": len(b)}


@tool(
    name="local_shell",
    description=(
        "在当前电脑上执行一条 shell 命令并返回标准输出与错误输出。"
        "Windows 下为 cmd.exe 语法，例如：`mkdir D:\\\\YSQ`、`dir D:\\\\`、`echo %USERNAME%`。"
        "仅当用户明确提出本机文件、目录或环境相关操作时使用；不要执行与用户意图无关或具有破坏性的命令。"
        "若已通过环境变量关闭本机命令工具，本调用会失败。"
    ),
)
def local_shell(command: str, working_directory: str = "") -> Dict[str, Any]:
    if not _is_host_shell_enabled():
        return {
            "ok": False,
            "error": "本机命令工具已被关闭（SEICLAW_ENABLE_HOST_SHELL=0）。在设置中勾选并保存可重新开启。",
        }
    cmd = (command or "").strip()
    if not cmd:
        return {"ok": False, "error": "command 为空。"}
    cwd = (working_directory or "").strip() or None
    if cwd and not os.path.isdir(cwd):
        return {"ok": False, "error": f"工作目录不存在或不是文件夹：{cwd}"}

    try:
        proc = subprocess.run(
            cmd,
            shell=True,
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=120,
            encoding="utf-8",
            errors="replace",
        )
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": "命令执行超过 120 秒，已中止。"}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}

    out = _truncate((proc.stdout or "").strip(), 24000)
    err = _truncate((proc.stderr or "").strip(), 8000)
    return {
        "ok": proc.returncode == 0,
        "returncode": proc.returncode,
        "stdout": out or "(无标准输出)",
        "stderr": err or "(无标准错误)",
    }


def builtin_host_shell_tools() -> List[Tool]:
    return [write_file, local_shell]
