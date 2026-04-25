from __future__ import annotations

import argparse
import asyncio
import json
import os
import shutil
import sys
import sysconfig
from pathlib import Path
from typing import Optional

from agent_framework.harness.config import HarnessConfig, load_harness_config
from agent_framework.harness.factory import build_base_agent_from_config, build_llm_client
from agent_framework.harness.secrets import api_key_env_chain, base_url_env_chain, resolve_api_key, resolve_base_url
from agent_framework.harness.session import SessionStore


def _load_dotenv_from_cwd() -> None:
    """IDE 终端通常不会自动读 `.env`；CLI 启动时从 cwd 加载一次（不覆盖已存在的环境变量）。"""
    env_path = Path.cwd() / ".env"
    if not env_path.is_file():
        return
    try:
        from dotenv import load_dotenv
    except ImportError:
        print(
            "提示: 发现 .env 但未安装 python-dotenv，已跳过自动加载。请运行: pip install python-dotenv",
            file=sys.stderr,
        )
        return
    load_dotenv(env_path, override=False)


def _entry_script_name() -> str:
    return "agentfw.exe" if sys.platform == "win32" else "agentfw"


def _candidate_script_dirs() -> list[Path]:
    """Where setuptools/pip usually place console_scripts for *this* interpreter."""
    seen: set[Path] = set()
    out: list[Path] = []

    def add(p: Path) -> None:
        try:
            rp = p.resolve()
        except OSError:
            rp = p
        if rp not in seen:
            seen.add(rp)
            out.append(rp)

    try:
        add(Path(sysconfig.get_path("scripts")))
    except Exception:
        pass
    add(Path(sys.executable).resolve().parent / "Scripts")
    try:
        import site

        usp = site.getusersitepackages()
        paths = [usp] if isinstance(usp, str) else list(usp)
        for s in paths:
            sp = Path(s)
            if sp.name == "site-packages":
                add(sp.parent / "Scripts")
    except Exception:
        pass
    return out


def _cli_invocation_hint() -> str:
    """Explain why `agentfw` may fail while `python -m agent_framework` works."""
    if shutil.which("agentfw"):
        return ""

    name = _entry_script_name()
    checked: list[str] = []
    hits: list[Path] = []
    for d in _candidate_script_dirs():
        cand = d / name
        try:
            ok = cand.is_file()
        except OSError:
            ok = False
        checked.append(f"  - {cand}  ({'found' if ok else 'not found'})")
        if ok:
            hits.append(cand)

    if hits:
        parents: list[Path] = []
        for h in hits:
            if h.parent not in parents:
                parents.append(h.parent)
        return (
            "\n注意: 当前终端 PATH 里没有 `agentfw`，但本解释器已安装入口脚本:\n"
            + "\n".join(f"  - {p}" for p in parents)
            + f"\n  可执行文件: {hits[0]}\n\n"
            "解决办法（任选其一）:\n"
            "  1) 把上述目录加入「用户 PATH」，关闭并重新打开 PowerShell，再运行 agentfw …\n"
            "  2) 不改 PATH，继续用: python -m agent_framework …\n"
            "  3) 在项目根目录: .\\agentfw.cmd doctor  （仓库提供的 Windows 转发脚本）\n"
        )

    checked_txt = "\n".join(checked) if checked else "  (no candidates)"
    return (
        "\n注意: 未在 PATH 中发现 `agentfw`，且在常见目录也找不到入口脚本。\n"
        f"{checked_txt}\n"
        f"当前 Python: {sys.executable}\n\n"
        "请用**同一个** Python 安装一次可编辑包（会生成 Scripts 里的 agentfw）:\n"
        f"  \"{sys.executable}\" -m pip install -e .\n\n"
        "在此之前可直接使用:\n"
        "  python -m agent_framework …\n"
    )


def load_config_path(path: Optional[str]) -> HarnessConfig:
    if not path:
        return load_harness_config()
    raw = Path(path).expanduser().resolve()
    if raw.is_file():
        return HarnessConfig.model_validate(json.loads(raw.read_text(encoding="utf-8")))
    if raw.is_dir():
        return load_harness_config(raw / ".agent.json")
    raise SystemExit(f"Config path not found: {path}")


async def _cmd_doctor(cfg: HarnessConfig, *, network: bool) -> int:
    print("agentfw doctor — harness health (see claw-code `doctor` pattern)\n")
    hint = _cli_invocation_hint()
    if hint:
        print(hint)
    dot_agent = Path.cwd() / ".agent.json"
    print(f".agent.json (cwd): {dot_agent.resolve()} — exists: {dot_agent.is_file()}")
    print(f"agent name: {cfg.name}")
    print(f"model: {cfg.llm.model}")
    key, key_src = resolve_api_key(cfg.llm)
    for name in api_key_env_chain(cfg.llm):
        mark = "set" if os.environ.get(name) else "MISSING"
        tag = "  (in use)" if name == key_src and key else ""
        print(f"{name}: {mark}{tag}")
    if not key:
        print(
            "\n说明: 变量名沿用 OpenAI SDK 习惯叫 OPENAI_API_KEY，"
            "但值可以是 **硅基流动 / 其它兼容网关** 的 sk-Key；也可改用 SILICONFLOW_API_KEY。"
        )
    base, base_src = resolve_base_url(cfg.llm)
    for name in base_url_env_chain(cfg.llm):
        v = os.environ.get(name)
        if isinstance(v, str) and v.strip():
            mark = v.strip()
        else:
            mark = "(unset → OpenAI default)"
        tag = "  (in use)" if name == base_src and base else ""
        print(f"{name}: {mark}{tag}")

    redis_url = os.environ.get("REDIS_URL")
    if redis_url:
        try:
            import redis

            r = redis.from_url(redis_url)
            r.ping()
            print("REDIS_URL: ping ok")
        except Exception as e:
            print(f"REDIS_URL: ping failed: {e}")
    else:
        print("REDIS_URL: (unset, optional)")

    if not network:
        print("\nTip: `agentfw doctor --network` runs one minimal completion (may cost tokens).")
        return 0 if key else 2

    if not key:
        tried = ", ".join(api_key_env_chain(cfg.llm))
        print(
            f"\n`--network` 跳过：未找到 API Key（已尝试环境变量: {tried}）。\n"
            "硅基流动可把 Key 写在 OPENAI_API_KEY，或写在 SILICONFLOW_API_KEY；并设置 OPENAI_BASE_URL 或 SILICONFLOW_BASE_URL。\n"
            "在本窗口例如：\n"
            f'  $env:OPENAI_API_KEY="sk-..."\n'
            f'  $env:OPENAI_BASE_URL="https://api.siliconflow.cn/v1"\n'
            "或在「系统 → 环境变量」里设置用户变量后重新打开 PowerShell。\n"
            "项目根若有 `.env`，本 CLI 启动时会自动加载（需已安装 python-dotenv）。\n"
        )
        return 2

    client = build_llm_client(cfg)
    try:
        await client.chat.completions.create(
            model=cfg.llm.model,
            messages=[{"role": "user", "content": "ping"}],
            max_tokens=1,
        )
        print("\nLLM round-trip: ok")
        return 0
    except Exception as e:
        print(f"\nLLM round-trip: FAILED: {e}")
        return 3


async def _cmd_prompt(text: str, cfg: HarnessConfig, session_id: Optional[str]) -> int:
    agent = build_base_agent_from_config(cfg)
    store = SessionStore()
    if session_id:
        agent.replace_history(store.load(session_id))
    reply = await agent.run(text)
    if session_id:
        store.save(session_id, agent.conversation_history)
    print(reply)
    return 0


async def _cmd_chat(cfg: HarnessConfig, session_id: str) -> int:
    agent = build_base_agent_from_config(cfg)
    store = SessionStore()
    agent.replace_history(store.load(session_id))
    print(f"Chat mode (session={session_id}). quit / exit / empty line to stop.\n")
    while True:
        try:
            line = input("用户> ").strip()
        except EOFError:
            break
        if not line or line.lower() in ("quit", "exit", "q"):
            break
        reply = await agent.run(line)
        print("助手:", reply, end="\n\n")
    store.save(session_id, agent.conversation_history)
    return 0


def main(argv: Optional[list[str]] = None) -> None:
    _load_dotenv_from_cwd()
    parser = argparse.ArgumentParser(
        prog="agentfw",
        description="Agent harness CLI (layout inspired by ultraworkers/claw-code: doctor, prompt, chat, sessions).",
    )
    parser.add_argument(
        "--config",
        type=str,
        default=None,
        help="Path to .agent.json file, or directory containing it",
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_doc = sub.add_parser("doctor", help="Env + optional LLM ping")
    p_doc.add_argument("--network", action="store_true", help="One minimal chat completion to verify API")

    p_pr = sub.add_parser("prompt", help="Single user message")
    p_pr.add_argument("text")
    p_pr.add_argument("--session", type=str, default=None)

    p_ch = sub.add_parser("chat", help="REPL with session persistence")
    p_ch.add_argument("--session", type=str, default="default")

    args = parser.parse_args(argv)
    cfg = load_config_path(args.config)

    if args.cmd == "doctor":
        code = asyncio.run(_cmd_doctor(cfg, network=bool(getattr(args, "network", False))))
    elif args.cmd == "prompt":
        code = asyncio.run(_cmd_prompt(args.text, cfg, args.session))
    elif args.cmd == "chat":
        code = asyncio.run(_cmd_chat(cfg, args.session))
    else:
        code = 2

    raise SystemExit(code)


if __name__ == "__main__":
    main()
