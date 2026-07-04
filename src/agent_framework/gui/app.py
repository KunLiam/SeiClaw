from __future__ import annotations

import asyncio
import base64
import itertools
import mimetypes
import os
import queue
import sys
import threading
import tkinter as tk
import unicodedata
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk
from typing import Any, Coroutine, Optional

from openai import AsyncOpenAI
from openai import APIConnectionError, APITimeoutError

from agent_framework.core.agent import BaseAgent
from agent_framework.defaults import DEFAULT_LLM_MODEL
from agent_framework.harness.config import LLMConfig
from agent_framework.harness.env_flags import kunclaw_feature_enabled
from agent_framework.harness.secrets import resolve_api_key, resolve_base_url
from agent_framework.memory.hybrid import HybridMemory
from agent_framework.memory.long_term import InMemoryLongTermMemory
from agent_framework.memory.short_term import InMemoryShortTermMemory
from agent_framework.tools.builtin import builtin_adb_tools, builtin_host_shell_tools, builtin_web_tools
from agent_framework.tools.registry import ToolRegistry

DEFAULT_MODELS = [
    # 硅基流动等：请与控制台「模型列表」一致；VL-7B 部分账号/时段会 20012，可优先试 32B。
    "Qwen/Qwen2.5-VL-32B-Instruct",
    "Qwen/Qwen2.5-VL-72B-Instruct",
    "Qwen/Qwen2.5-VL-7B-Instruct",
    # Fast / low-latency text (不支持发图，网关会报非 VLM)
    "Qwen/Qwen3-8B",
    "Qwen/Qwen3-14B",
    "Qwen/Qwen3-32B",
    "Pro/deepseek-ai/DeepSeek-V3.1-Terminus",
    # Balanced text
    "Qwen/Qwen2.5-72B-Instruct",
    "Pro/deepseek-ai/DeepSeek-V3.2",
    # High capability options (may be slower)
    "Pro/zai-org/GLM-5",
    "Pro/zai-org/GLM-5.1",
    "Pro/moonshotai/Kimi-K2.5",
    "Pro/moonshotai/Kimi-K2.6",
]


def _model_likely_supports_vision(model: str) -> bool:
    """Heuristic: SiliconFlow 等网关对非 VLM 发图会返回 20041。"""
    m = (model or "").strip().lower()
    if not m:
        return False
    if any(
        tok in m
        for tok in (
            "-vl",
            "/vl",
            "vl-",
            "vl/",
            "qwen-vl",
            "vision",
            "pixtral",
            "llava",
            "internvl",
            "glm-4v",
            "4o-mini",
            "gpt-4o",
            "gpt-4-turbo",
        )
    ):
        return True
    if m.startswith("gpt-4o"):
        return True
    return False


def _text_suggests_local_shell(text: str) -> bool:
    """用户是否在要求本机建目录 / 执行 shell（用于发送前提示开启开关）。"""
    q = (text or "").strip().lower()
    if not q:
        return False
    if "mkdir" in q or q.strip().startswith("cmd ") or "powershell" in q:
        return True
    if "盘" in q and ("文件夹" in q or "目录" in q):
        return any(k in q for k in ("创建", "新建", "建立", "建", "删", "删除"))
    if any(k in q for k in ("创建文件夹", "新建文件夹", "创建目录", "建立文件夹")):
        return True
    if "本机" in q or "本地" in q:
        return "盘" in q or "文件夹" in q or "目录" in q or "cmd" in q
    return False


def _load_dotenv_files() -> None:
    try:
        from dotenv import load_dotenv
    except ImportError:
        return

    candidates = [Path.cwd() / ".env"]
    if getattr(sys, "frozen", False):
        candidates.append(Path(sys.executable).resolve().parent / ".env")
    candidates.append(Path(__file__).resolve().parents[3] / ".env")

    seen: set[Path] = set()
    for p in candidates:
        try:
            key = p.resolve()
        except OSError:
            continue
        if key in seen or not p.is_file():
            continue
        seen.add(key)
        load_dotenv(p, override=False)


class UniversalAssistantAgent(BaseAgent):
    def _build_system_prompt(self, context: str) -> str:
        base = super()._build_system_prompt(context)
        return (
            base
            + "\n\n# Assistant 行为\n"
            + "- 你是通用智能体助手，可进行多轮对话、解释、写作、代码协助与通识问答。\n"
            + "- 用户需要实时天气时调用 get_weather；需要百科摘要/链接时调用 wikipedia_search；"
            + "需要汇率时调用 exchange_rate；要随机冷知识时调用 random_fact。\n"
            + "- 当用户消息中包含图片时，请结合图像内容与文字问题作答（需当前所选模型支持视觉/多模态）。\n"
            + "- **若工具列表中出现 write_file**：用户要把上一段文字/摘要保存为 .txt（或 .md 等）到指定路径时，"
            + "应调用 write_file(path, content)，不要用 echo 拼长中文。\n"
            + "- **若工具列表中出现 local_shell**：用户要求在本机创建/删除目录、列出磁盘路径、执行可验证命令时，"
            + "**必须调用 local_shell** 并据工具返回的 stdout/stderr/returncode 回答；"
            + "**禁止**只粘贴 `mkdir`/`cmd` 教程或声称「已创建」却未实际调用工具。\n"
            + "- 若工具列表中**没有**上述工具，应明确说明「当前环境未启用本机命令」，不要假装已执行。\n"
            + "- 未明确需要外部信息或本机命令时，优先直接回答，不强行调用工具。\n"
        )


class ChatSession:
    def __init__(self, session_id: int, title: str, agent: Optional[UniversalAssistantAgent] = None) -> None:
        self.session_id = session_id
        self.title = title
        self.agent = agent
        self.messages: list[tuple[str, str]] = []
        self.is_titled_from_user = False


class DesktopChatApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("KunClaw")
        self.root.geometry("1180x760")
        self.root.configure(bg="#f6f7fb")

        self._configure_style()
        self._result_queue: queue.Queue[tuple[str, int, str]] = queue.Queue()
        self._running = False
        self._session_id_counter = itertools.count(1)
        self.sessions: list[ChatSession] = []
        self.current_session: Optional[ChatSession] = None

        self.api_key_var = tk.StringVar()
        self.base_url_var = tk.StringVar()
        self.model_var = tk.StringVar()
        self.show_key_var = tk.BooleanVar(value=False)
        self.dark_mode_var = tk.BooleanVar(value=False)
        self.enable_adb_var = tk.BooleanVar(value=True)
        self.enable_host_shell_var = tk.BooleanVar(value=True)
        self.status_var = tk.StringVar(value="就绪")
        self.health_var = tk.StringVar(value="连接健康")
        self.palette: dict[str, str] = {}
        self.turn_timeout_s = float(os.environ.get("KUNCLAW_TURN_TIMEOUT_S", "90"))
        self.llm_timeout_s = float(os.environ.get("KUNCLAW_LLM_TIMEOUT_S", "45"))
        self.max_output_tokens = int(os.environ.get("KUNCLAW_MAX_OUTPUT_TOKENS", "1400"))
        self.max_auto_retry = int(os.environ.get("KUNCLAW_RETRY_COUNT", "1"))
        self._health_state = "yellow"
        self._styled_buttons: list[tuple[tk.Button, str]] = []

        self._async_loop = asyncio.new_event_loop()
        self._async_thread = threading.Thread(target=self._run_async_loop, daemon=True)
        self._async_thread.start()
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

        self._load_form_from_env()
        self._build_layout()
        self._apply_theme(self.dark_mode_var.get())
        self.root.bind_all("<Control-c>", self._copy_selected_shortcut)
        self.root.bind_all("<MouseWheel>", self._on_global_mousewheel, add="+")
        self.root.bind_all("<Button-4>", self._on_global_mousewheel, add="+")
        self.root.bind_all("<Button-5>", self._on_global_mousewheel, add="+")
        self._pending_image_dataurls: list[str] = []
        self._new_chat()
        self._append("助手", "欢迎使用 KunClaw。你可以在左侧创建/切换对话。", persist=False)
        if not self._has_config():
            self._append("助手", "尚未配置 API Key，点击左侧「设置」完成配置。", persist=False)
        self._sync_controls_state()
        self._set_health("yellow", "待验证")

    def _run_async_loop(self) -> None:
        asyncio.set_event_loop(self._async_loop)
        self._async_loop.run_forever()

    def _submit_async(self, coro: Coroutine[Any, Any, Any]):
        return asyncio.run_coroutine_threadsafe(coro, self._async_loop)

    def _on_close(self) -> None:
        try:
            self._async_loop.call_soon_threadsafe(self._async_loop.stop)
        except Exception:
            pass
        self.root.destroy()

    def _make_smooth_button(
        self,
        parent: tk.Widget,
        *,
        text: str,
        command: Any,
        role: str = "secondary",
        width: int = 10,
    ) -> tk.Button:
        btn = tk.Button(
            parent,
            text=text,
            command=command,
            width=width,
            relief=tk.FLAT,
            bd=0,
            padx=10,
            pady=7,
            font=("Microsoft YaHei UI", 9),
            cursor="hand2",
        )
        self._styled_buttons.append((btn, role))
        btn.bind("<Enter>", lambda _e, b=btn, r=role: self._apply_button_state(b, r, hovered=True))
        btn.bind("<Leave>", lambda _e, b=btn, r=role: self._apply_button_state(b, r, hovered=False))
        self._apply_button_state(btn, role, hovered=False)
        return btn

    def _apply_button_state(self, btn: tk.Button, role: str, *, hovered: bool) -> None:
        p = self.palette or self._theme_values(False)
        if role == "primary":
            bg = "#3b82f6" if not hovered else "#2563eb"
            fg = "#ffffff"
        elif role == "danger":
            bg = "#ef4444" if not hovered else "#dc2626"
            fg = "#ffffff"
        else:
            base = "#e6ebf5" if not self.dark_mode_var.get() else "#263247"
            hover = "#d6deed" if not self.dark_mode_var.get() else "#32415e"
            bg = base if not hovered else hover
            fg = p["text_primary"]
        btn.configure(bg=bg, fg=fg, activebackground=bg, activeforeground=fg)

    def _bind_entry_context_menu(self, widget: tk.Widget) -> None:
        widget.bind("<Button-3>", lambda e, w=widget: self._show_entry_context_menu(e, w))

    def _show_entry_context_menu(self, event: tk.Event, widget: tk.Widget) -> None:
        menu = tk.Menu(self.root, tearoff=0)
        menu.add_command(label="复制", command=lambda: widget.event_generate("<<Copy>>"))
        menu.add_command(label="粘贴", command=lambda: widget.event_generate("<<Paste>>"))
        menu.add_command(label="剪切", command=lambda: widget.event_generate("<<Cut>>"))
        menu.add_separator()
        menu.add_command(label="全选", command=lambda: widget.event_generate("<<SelectAll>>"))
        menu.tk_popup(event.x_root, event.y_root)

    def _show_message_context_menu(self, event: tk.Event, text: str) -> None:
        menu = tk.Menu(self.root, tearoff=0)
        menu.add_command(label="复制这条消息", command=lambda: self._copy_to_clipboard(text))
        if self.current_session is not None:
            menu.add_command(label="复制整段对话", command=self._copy_current_chat)
        menu.tk_popup(event.x_root, event.y_root)

    def _copy_to_clipboard(self, text: str) -> None:
        self.root.clipboard_clear()
        self.root.clipboard_append(text)

    def _copy_current_chat(self) -> None:
        if not self.current_session:
            return
        text = "\n\n".join(f"{role}: {msg}" for role, msg in self.current_session.messages)
        self._copy_to_clipboard(text)

    def _copy_selected_shortcut(self, _event: tk.Event) -> str | None:
        widget = self.root.focus_get()
        if widget is None:
            return None
        try:
            if isinstance(widget, tk.Text):
                if widget.tag_ranges("sel"):
                    text = widget.get("sel.first", "sel.last")
                    self._copy_to_clipboard(text)
                    return "break"
            elif isinstance(widget, tk.Entry):
                if widget.selection_present():
                    text = widget.selection_get()
                    self._copy_to_clipboard(text)
                    return "break"
            elif isinstance(widget, tk.Listbox):
                sel = widget.curselection()
                if sel:
                    text = widget.get(sel[0])
                    self._copy_to_clipboard(text)
                    return "break"
        except Exception:
            return None
        return None

    def _configure_style(self) -> None:
        style = ttk.Style()
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure("Sidebar.TFrame", background="#eef1f7")
        style.configure("Main.TFrame", background="#f6f7fb")
        style.configure("Card.TFrame", background="#ffffff")
        style.configure("SidebarHeader.TLabel", background="#eef1f7", foreground="#2a2f45", font=("Microsoft YaHei UI", 11, "bold"))
        style.configure("Muted.TLabel", background="#f6f7fb", foreground="#6b738f", font=("Microsoft YaHei UI", 9))
        style.configure("ChatRow.TFrame", background="#ffffff")
        style.configure("Primary.TButton", font=("Microsoft YaHei UI", 9, "bold"))

    def _build_layout(self) -> None:
        shell = ttk.Frame(self.root, style="Main.TFrame")
        shell.pack(fill=tk.BOTH, expand=True, padx=10, pady=10)
        shell.columnconfigure(1, weight=1)
        shell.rowconfigure(0, weight=1)

        # Sidebar
        sidebar = ttk.Frame(shell, style="Sidebar.TFrame", width=260)
        sidebar.grid(row=0, column=0, sticky="nsw", padx=(0, 10))
        sidebar.grid_propagate(False)
        sidebar.rowconfigure(2, weight=1)

        ttk.Label(sidebar, text="KunClaw", style="SidebarHeader.TLabel").grid(row=0, column=0, sticky="w", padx=14, pady=(14, 6))

        side_actions = ttk.Frame(sidebar, style="Sidebar.TFrame")
        side_actions.grid(row=1, column=0, sticky="ew", padx=10, pady=(0, 8))
        side_actions.columnconfigure((0, 1), weight=1)
        self.new_chat_btn = self._make_smooth_button(side_actions, text="+ 新建对话", command=self._new_chat, role="secondary")
        self.new_chat_btn.grid(row=0, column=0, sticky="ew", padx=(0, 4))
        self.settings_btn = self._make_smooth_button(side_actions, text="设置", command=self._open_settings, role="secondary")
        self.settings_btn.grid(row=0, column=1, sticky="ew", padx=(4, 0))
        ttk.Checkbutton(side_actions, text="深色模式", variable=self.dark_mode_var, command=self._toggle_theme).grid(
            row=1, column=0, columnspan=2, sticky="w", pady=(8, 0)
        )

        self.session_list = tk.Listbox(
            sidebar,
            activestyle="none",
            font=("Microsoft YaHei UI", 10),
            bg="#ffffff",
            fg="#1f2744",
            selectbackground="#dbe7ff",
            selectforeground="#1f2744",
            relief=tk.FLAT,
            highlightthickness=0,
            borderwidth=0,
        )
        self.session_list.grid(row=2, column=0, sticky="nsew", padx=10, pady=(0, 8))
        self.session_list.bind("<<ListboxSelect>>", self._on_select_session)
        self.session_list.bind("<Double-Button-1>", self._on_rename_session)
        self.session_list.bind("<Button-3>", self._on_session_context_menu)

        # Keep bottom spacing after removing dedicated delete button.
        ttk.Frame(sidebar, style="Sidebar.TFrame").grid(row=3, column=0, sticky="ew", padx=10, pady=(0, 10))

        # Main chat area
        main = ttk.Frame(shell, style="Main.TFrame")
        main.grid(row=0, column=1, sticky="nsew")
        main.rowconfigure(1, weight=1)
        main.columnconfigure(0, weight=1)

        topbar = ttk.Frame(main, style="Main.TFrame")
        topbar.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        ttk.Label(topbar, text="对话", style="SidebarHeader.TLabel").grid(row=0, column=0, sticky="w")
        status_panel = ttk.Frame(topbar, style="Main.TFrame")
        status_panel.grid(row=0, column=1, sticky="e")
        self.health_dot = tk.Label(status_panel, text="●", font=("Microsoft YaHei UI", 10, "bold"))
        self.health_dot.grid(row=0, column=0, padx=(0, 4))
        ttk.Label(status_panel, textvariable=self.health_var, style="Muted.TLabel").grid(row=0, column=1, padx=(0, 12))
        ttk.Label(status_panel, textvariable=self.status_var, style="Muted.TLabel").grid(row=0, column=2, sticky="e")
        topbar.columnconfigure(0, weight=1)

        chat_card = ttk.Frame(main, style="Card.TFrame")
        chat_card.grid(row=1, column=0, sticky="nsew")
        chat_card.rowconfigure(0, weight=1)
        chat_card.columnconfigure(0, weight=1)

        self.chat_canvas = tk.Canvas(chat_card, highlightthickness=0, borderwidth=0, relief=tk.FLAT)
        self.chat_canvas.grid(row=0, column=0, sticky="nsew")
        chat_scroll = ttk.Scrollbar(chat_card, orient="vertical", command=self.chat_canvas.yview)
        chat_scroll.grid(row=0, column=1, sticky="ns")
        self.chat_canvas.configure(yscrollcommand=chat_scroll.set)

        self.message_container = ttk.Frame(self.chat_canvas, style="Card.TFrame")
        self._chat_window_id = self.chat_canvas.create_window((0, 0), window=self.message_container, anchor="nw")
        self.message_container.bind("<Configure>", self._on_message_container_configure)
        self.chat_canvas.bind("<Configure>", self._on_chat_canvas_configure)
        self.chat_canvas.bind("<MouseWheel>", self._on_mousewheel)
        self.chat_canvas.bind("<Button-4>", self._on_mousewheel)
        self.chat_canvas.bind("<Button-5>", self._on_mousewheel)

        composer = ttk.Frame(main, style="Main.TFrame")
        composer.grid(row=2, column=0, sticky="ew", pady=(10, 0))
        composer.columnconfigure(0, weight=1)

        input_row = ttk.Frame(composer, style="Main.TFrame")
        input_row.grid(row=0, column=0, sticky="ew")
        input_row.columnconfigure(0, weight=1)
        self.input_box = ttk.Entry(input_row, font=("Microsoft YaHei UI", 10))
        self.input_box.grid(row=0, column=0, sticky="ew")
        self.input_box.bind("<Return>", self._on_send)
        self._bind_entry_context_menu(self.input_box)
        self.attach_image_btn = self._make_smooth_button(
            input_row, text="图片", command=self._attach_images, role="secondary", width=6
        )
        self.attach_image_btn.grid(row=0, column=1, padx=(8, 0))
        self.send_btn = self._make_smooth_button(input_row, text="发送", command=self._on_send, role="primary")
        self.send_btn.grid(row=0, column=2, padx=(8, 0))

        self.attach_hint_var = tk.StringVar(value="")
        ttk.Label(composer, textvariable=self.attach_hint_var, style="Muted.TLabel").grid(
            row=1, column=0, sticky="w", pady=(4, 0)
        )

        model_row = ttk.Frame(composer, style="Main.TFrame")
        model_row.grid(row=2, column=0, sticky="ew", pady=(8, 0))
        ttk.Label(model_row, text="模型", style="Muted.TLabel").grid(row=0, column=0, padx=(0, 8))
        self.model_combo = ttk.Combobox(
            model_row,
            textvariable=self.model_var,
            width=36,
            state="normal",
            values=DEFAULT_MODELS,
        )
        self.model_combo.grid(row=0, column=1, sticky="w")
        self._bind_entry_context_menu(self.model_combo)
        self.apply_model_btn = self._make_smooth_button(
            model_row, text="应用模型", command=self._apply_model_to_current, role="secondary", width=10
        )
        self.apply_model_btn.grid(row=0, column=2, padx=(8, 0))

    @staticmethod
    def _theme_values(dark: bool) -> dict[str, str]:
        if dark:
            return {
                "root_bg": "#11131b",
                "sidebar_bg": "#171b26",
                "main_bg": "#11131b",
                "card_bg": "#1b2230",
                "text_primary": "#e8edf8",
                "text_muted": "#9eabc8",
                "list_bg": "#1e2636",
                "list_select": "#2f3d5c",
                "user_bubble": "#2f7dff",
                "assistant_bubble": "#263247",
                "system_bubble": "#2a3448",
                "error_bubble": "#5c2a2a",
                "entry_bg": "#141a26",
                "entry_fg": "#e8edf8",
            }
        return {
            "root_bg": "#f6f7fb",
            "sidebar_bg": "#eef1f7",
            "main_bg": "#f6f7fb",
            "card_bg": "#ffffff",
            "text_primary": "#1f2744",
            "text_muted": "#6b738f",
            "list_bg": "#ffffff",
            "list_select": "#dbe7ff",
            "user_bubble": "#2f7dff",
            "assistant_bubble": "#eaf0ff",
            "system_bubble": "#f2f4f8",
            "error_bubble": "#ffe9e9",
            "entry_bg": "#ffffff",
            "entry_fg": "#1f2744",
        }

    def _toggle_theme(self) -> None:
        self._apply_theme(self.dark_mode_var.get())
        self._render_session()

    @staticmethod
    def _health_color(state: str) -> str:
        if state == "green":
            return "#22c55e"
        if state == "red":
            return "#ef4444"
        return "#f59e0b"

    def _refresh_health_color(self) -> None:
        if hasattr(self, "health_dot"):
            self.health_dot.configure(fg=self._health_color(self._health_state), bg=self.palette.get("main_bg", "#f6f7fb"))

    def _set_health(self, state: str, text: str) -> None:
        self._health_state = state
        self.health_var.set(text)
        self._refresh_health_color()

    def _apply_theme(self, dark: bool) -> None:
        self.palette = self._theme_values(dark)
        p = self.palette
        self.root.configure(bg=p["root_bg"])
        style = ttk.Style()
        style.configure("Sidebar.TFrame", background=p["sidebar_bg"])
        style.configure("Main.TFrame", background=p["main_bg"])
        style.configure("Card.TFrame", background=p["card_bg"])
        style.configure("ChatRow.TFrame", background=p["card_bg"])
        style.configure("SidebarHeader.TLabel", background=p["sidebar_bg"], foreground=p["text_primary"])
        style.configure("Muted.TLabel", background=p["main_bg"], foreground=p["text_muted"])
        style.configure("TCheckbutton", background=p["sidebar_bg"], foreground=p["text_primary"])
        style.map("TCheckbutton", background=[("active", p["sidebar_bg"])])
        style.configure("TEntry", fieldbackground=p["entry_bg"], foreground=p["entry_fg"])
        style.configure("TCombobox", fieldbackground=p["entry_bg"], foreground=p["entry_fg"])
        self.session_list.configure(
            bg=p["list_bg"],
            fg=p["text_primary"],
            selectbackground=p["list_select"],
            selectforeground=p["text_primary"],
        )
        self.chat_canvas.configure(bg=p["card_bg"])
        self.message_container.configure(style="Card.TFrame")
        self._refresh_health_color()
        for btn, role in self._styled_buttons:
            self._apply_button_state(btn, role, hovered=False)

    def _has_config(self) -> bool:
        return bool((self.api_key_var.get() or "").strip())

    def _env_target_path(self) -> Path:
        if getattr(sys, "frozen", False):
            return Path(sys.executable).resolve().parent / ".env"
        return Path.cwd() / ".env"

    def _load_form_from_env(self) -> None:
        _load_dotenv_files()
        self.api_key_var.set(os.environ.get("OPENAI_API_KEY") or os.environ.get("SILICONFLOW_API_KEY") or "")
        self.base_url_var.set(os.environ.get("OPENAI_BASE_URL") or os.environ.get("SILICONFLOW_BASE_URL") or "")
        self.model_var.set(os.environ.get("OPENAI_MODEL", DEFAULT_LLM_MODEL))
        adb_on = kunclaw_feature_enabled("KUNCLAW_ENABLE_ADB", default=True)
        shell_on = kunclaw_feature_enabled("KUNCLAW_ENABLE_HOST_SHELL", default=True)
        self.enable_adb_var.set(adb_on)
        self.enable_host_shell_var.set(shell_on)
        for key, on in (("KUNCLAW_ENABLE_ADB", adb_on), ("KUNCLAW_ENABLE_HOST_SHELL", shell_on)):
            cur = os.environ.get(key)
            if cur is None or str(cur).strip() == "":
                os.environ[key] = "1" if on else "0"

    def _toggle_key_visibility(self) -> None:
        if hasattr(self, "api_key_entry"):
            self.api_key_entry.configure(show="" if self.show_key_var.get() else "*")

    def _save_config(self) -> None:
        api_key = self.api_key_var.get().strip()
        base_url = self.base_url_var.get().strip()
        model = self.model_var.get().strip()
        if not api_key:
            messagebox.showwarning("缺少 API Key", "请先填写 OPENAI_API_KEY，再保存。")
            return

        env_path = self._env_target_path()
        lines = [
            "OPENAI_API_KEY=" + api_key,
            "OPENAI_BASE_URL=" + base_url,
            "OPENAI_MODEL=" + (model or DEFAULT_LLM_MODEL),
            "KUNCLAW_ENABLE_ADB=" + ("1" if self.enable_adb_var.get() else "0"),
            "KUNCLAW_ENABLE_HOST_SHELL=" + ("1" if self.enable_host_shell_var.get() else "0"),
        ]
        env_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

        os.environ["OPENAI_API_KEY"] = api_key
        os.environ["OPENAI_BASE_URL"] = base_url
        os.environ["OPENAI_MODEL"] = model or DEFAULT_LLM_MODEL
        os.environ["KUNCLAW_ENABLE_ADB"] = "1" if self.enable_adb_var.get() else "0"
        os.environ["KUNCLAW_ENABLE_HOST_SHELL"] = "1" if self.enable_host_shell_var.get() else "0"

        self._append("助手", f"配置已保存到：{env_path}", persist=False)
        messagebox.showinfo("保存成功", f"已保存到：{env_path}\n请点击设置里的「重载配置」生效。")
        self._sync_controls_state()

    def _build_agent(self, *, model_override: Optional[str] = None, session_id: int = 0) -> UniversalAssistantAgent:
        _load_dotenv_files()
        llm_cfg = LLMConfig()
        api_key, _ = resolve_api_key(llm_cfg)
        if not api_key:
            raise RuntimeError(
                "未找到 API Key。\n"
                "请在程序同目录或项目根目录创建 .env，并填写 OPENAI_API_KEY=你的key。\n"
                "若用硅基流动，请再填写 OPENAI_BASE_URL=https://api.siliconflow.cn/v1 和 OPENAI_MODEL。"
            )
        base_url, _ = resolve_base_url(llm_cfg)

        llm = AsyncOpenAI(api_key=api_key, base_url=base_url)
        memory = HybridMemory(short_term=InMemoryShortTermMemory(), long_term=InMemoryLongTermMemory())
        reg = ToolRegistry()
        tools = [*builtin_web_tools()]
        if self.enable_adb_var.get():
            tools.extend(builtin_adb_tools())
        if self.enable_host_shell_var.get():
            tools.extend(builtin_host_shell_tools())
        reg.register_many(tools)

        def event_cb(event: str, payload: dict[str, Any]) -> None:
            if event == "tool_start":
                name = payload.get("name", "unknown")
                self._result_queue.put(("tool_log", session_id, f"正在调用工具：{name} ..."))
            elif event == "tool_end":
                name = payload.get("name", "unknown")
                ok = bool(payload.get("ok"))
                elapsed_s = float(payload.get("elapsed_s", 0.0))
                if ok:
                    self._result_queue.put(("tool_log", session_id, f"工具已完成：{name}（耗时 {elapsed_s:.2f}s）"))
                else:
                    err = str(payload.get("error", "unknown error"))
                    self._result_queue.put(
                        ("tool_log", session_id, f"工具失败：{name}（耗时 {elapsed_s:.2f}s，{err}）")
                    )

        return UniversalAssistantAgent(
            llm_client=llm,
            model=model_override or self.model_var.get().strip() or llm_cfg.model,
            memory_manager=memory,
            tool_registry=reg,
            max_iterations=12,
            verbose=False,
            llm_timeout_s=self.llm_timeout_s,
            max_output_tokens=self.max_output_tokens,
            event_callback=event_cb,
        )

    def _reload_agent(self, initial: bool = False) -> None:
        try:
            # 仅校验配置，不强行重置所有会话
            _ = self._build_agent(model_override=self.model_var.get().strip() or None)
        except RuntimeError as exc:
            self.status_var.set("未就绪：缺少配置")
            self._set_health("red", "配置异常")
            if not initial:
                messagebox.showwarning("配置未完成", str(exc))
            self._sync_controls_state()
            return

        self.status_var.set("就绪")
        self._set_health("yellow", "待验证")
        self._sync_controls_state()
        if not initial:
            self._append("助手", "配置已重载成功，可以开始聊天。", persist=False)
            messagebox.showinfo("重载成功", "已读取到配置，KunClaw 可以使用了。")

    def _sync_controls_state(self) -> None:
        enabled = self._has_config()
        state = tk.NORMAL if enabled and not self._running else tk.DISABLED
        self.send_btn.configure(state=state)
        self.input_box.configure(state=state)
        self.attach_image_btn.configure(state=state)
        if not enabled:
            self.status_var.set("未就绪：请先在设置中填写 API Key")
            self._set_health("red", "未配置")

    def _append(self, role: str, text: str, *, persist: bool = True) -> None:
        if persist and self.current_session is not None:
            self.current_session.messages.append((role, text))
        self._add_message_bubble(role, text)

    def _set_busy(self, busy: bool) -> None:
        self._running = busy
        if busy:
            self.status_var.set("思考中...")
            self._set_health("yellow", "请求中")
            self.send_btn.configure(state=tk.DISABLED)
            self.input_box.configure(state=tk.DISABLED)
            self.attach_image_btn.configure(state=tk.DISABLED)
        else:
            self.status_var.set("就绪")
            self._sync_controls_state()

    def _render_session(self) -> None:
        for child in self.message_container.winfo_children():
            child.destroy()
        if not self.current_session:
            return
        for role, text in self.current_session.messages:
            self._append(role, text, persist=False)
        self._scroll_chat_to_bottom()

    def _add_message_bubble(self, role: str, text: str) -> None:
        p = self.palette
        row = ttk.Frame(self.message_container, style="ChatRow.TFrame")
        row.pack(fill=tk.X, padx=10, pady=6)

        if role == "用户":
            avatar_text = "你"
            bubble_bg = p["user_bubble"]
            bubble_fg = "#ffffff"
            side = "right"
            justify = tk.RIGHT
        elif role == "系统":
            avatar_text = "AI"
            bubble_bg = p["assistant_bubble"]
            bubble_fg = p["text_primary"]
            side = "left"
            justify = tk.LEFT
        elif role == "错误":
            avatar_text = "!"
            bubble_bg = p["error_bubble"]
            bubble_fg = p["text_primary"]
            side = "left"
            justify = tk.LEFT
        else:
            avatar_text = "AI"
            bubble_bg = p["assistant_bubble"]
            bubble_fg = p["text_primary"]
            side = "left"
            justify = tk.LEFT

        content = tk.Frame(row, bg=p["card_bg"])
        content.pack(anchor="e" if side == "right" else "w", padx=4)

        avatar = tk.Label(
            content,
            text=avatar_text,
            bg=bubble_bg if side == "right" else p["assistant_bubble"],
            fg="#ffffff" if side == "right" else p["text_primary"],
            width=3,
            pady=6,
            font=("Microsoft YaHei UI", 9, "bold"),
        )
        display_text = (text or "").rstrip("\n")
        lines = display_text.splitlines() or [""]
        longest_cells = max((sum(self._char_width(ch) for ch in x) for x in lines), default=0)
        # Compute a width cap from current canvas size so long replies can use most of the row.
        # Roughly 1 Chinese char ~= 8 px in this font at size 10.
        canvas_px = max(600, int(self.chat_canvas.winfo_width() or 900))
        px_per_char = 8
        if role == "用户":
            max_chars = max(16, int((canvas_px * 0.45) / px_per_char))
        else:
            max_chars = max(28, int((canvas_px * 0.85) / px_per_char))
        is_single_line_text = "\n" not in display_text
        if role == "用户":
            bubble_width = min(max(longest_cells + 1, 4), max_chars)
        else:
            # Prefer one-line rendering for short single-line assistant/tool logs.
            # Use compact long-text width strategy only when content is truly long.
            if is_single_line_text and longest_cells <= max_chars:
                bubble_width = min(max(longest_cells + 1, 12), max_chars)
            else:
                bubble_width = min(max(int(longest_cells * 0.65) + 2, 12), max_chars)
        est_lines = self._estimate_wrapped_lines(display_text, max(4, bubble_width))
        bubble = tk.Text(
            content,
            height=max(1, est_lines),
            width=bubble_width,
            wrap=tk.WORD,
            bg=bubble_bg,
            fg=bubble_fg,
            relief=tk.FLAT,
            borderwidth=0,
            font=("Microsoft YaHei UI", 10),
            padx=12,
            pady=9,
            cursor="xterm",
            insertbackground=bubble_fg,
        )
        bubble.insert("1.0", display_text)
        bubble.configure(takefocus=False)
        bubble.bind("<Key>", lambda _e: "break")
        bubble.bind("<<Paste>>", lambda _e: "break")
        bubble.bind("<<Cut>>", lambda _e: "break")
        bubble.bind("<MouseWheel>", self._on_mousewheel)
        bubble.bind("<Button-4>", self._on_mousewheel)
        bubble.bind("<Button-5>", self._on_mousewheel)
        if side == "right":
            bubble.pack(side=tk.RIGHT, padx=(8, 0))
            avatar.pack(side=tk.RIGHT)
        else:
            avatar.pack(side=tk.LEFT)
            bubble.pack(side=tk.LEFT, padx=(8, 0))

        # Measure rendered lines after layout; fixes AI bubble trailing whitespace.
        self.root.update_idletasks()
        try:
            rendered_lines = int(bubble.count("1.0", "end-1c", "displaylines")[0]) if display_text else 1
        except Exception:
            rendered_lines = max(1, est_lines)

        # User message: single-line first; only wrap when content is actually long.
        if role == "用户":
            single_line = ("\n" not in display_text) and (longest_cells <= max(1, bubble_width - 2))
            target_lines = 1 if single_line else max(1, rendered_lines)
        else:
            # Avoid clipping: choose the larger one between estimated and rendered lines.
            target_lines = max(1, rendered_lines, est_lines)

        bubble.configure(height=target_lines, state=tk.DISABLED)

        for w in (bubble, avatar, content, row):
            w.bind("<Button-3>", lambda e, t=text: self._show_message_context_menu(e, t))

        self._scroll_chat_to_bottom()

    def _on_message_container_configure(self, _event: Optional[tk.Event] = None) -> None:
        self.chat_canvas.configure(scrollregion=self.chat_canvas.bbox("all"))

    def _on_chat_canvas_configure(self, event: tk.Event) -> None:
        self.chat_canvas.itemconfigure(self._chat_window_id, width=event.width)

    def _on_mousewheel(self, event: tk.Event) -> str:
        # Windows / macOS
        if hasattr(event, "delta") and event.delta:
            delta = int(-event.delta / 120)
            self.chat_canvas.yview_scroll(delta, "units")
            return "break"
        # Linux
        num = getattr(event, "num", None)
        if num == 4:
            self.chat_canvas.yview_scroll(-1, "units")
            return "break"
        if num == 5:
            self.chat_canvas.yview_scroll(1, "units")
            return "break"
        return "break"

    def _on_global_mousewheel(self, event: tk.Event) -> str | None:
        # Make wheel scrolling work anywhere inside the whole chat area, including blank space.
        try:
            x_root = self.root.winfo_pointerx()
            y_root = self.root.winfo_pointery()
            left = self.chat_canvas.winfo_rootx()
            top = self.chat_canvas.winfo_rooty()
            right = left + self.chat_canvas.winfo_width()
            bottom = top + self.chat_canvas.winfo_height()
        except Exception:
            return None
        if left <= x_root <= right and top <= y_root <= bottom:
            return self._on_mousewheel(event)
        return None

    def _scroll_chat_to_bottom(self) -> None:
        self.root.update_idletasks()
        self.chat_canvas.yview_moveto(1.0)

    @staticmethod
    def _char_width(ch: str) -> int:
        # Treat CJK/full-width glyphs as 2 cells for better wrap estimation.
        return 2 if unicodedata.east_asian_width(ch) in {"W", "F"} else 1

    def _estimate_wrapped_lines(self, text: str, width_chars: int) -> int:
        if not text:
            return 1
        total = 0
        for para in text.splitlines() or [""]:
            cells = sum(self._char_width(ch) for ch in para)
            total += max(1, (cells + max(1, width_chars) - 1) // max(1, width_chars))
        return max(1, total)

    def _refresh_attach_hint(self) -> None:
        n = len(self._pending_image_dataurls)
        if n <= 0:
            self.attach_hint_var.set("")
        else:
            self.attach_hint_var.set(f"已选择 {n} 张图片，将随下一条消息发送（最多 4 张）。")

    def _attach_images(self) -> None:
        if self._running:
            return
        if not self._has_config():
            messagebox.showwarning("尚未就绪", "请先在设置中配置 API Key。")
            return
        paths = filedialog.askopenfilenames(
            parent=self.root,
            title="选择图片（可多选）",
            filetypes=[
                ("图片", "*.png *.jpg *.jpeg *.gif *.webp *.bmp"),
                ("全部", "*.*"),
            ],
        )
        if not paths:
            return
        max_images = 4
        max_bytes = 5 * 1024 * 1024
        for raw in paths:
            if len(self._pending_image_dataurls) >= max_images:
                messagebox.showwarning("数量上限", f"最多同时附加 {max_images} 张图片。")
                break
            p = Path(raw)
            try:
                data = p.read_bytes()
            except OSError as exc:
                messagebox.showerror("读取失败", f"无法读取文件：{p}\n{exc}")
                continue
            if len(data) > max_bytes:
                messagebox.showwarning("文件过大", f"单张图片请不超过 {max_bytes // (1024 * 1024)} MB：{p.name}")
                continue
            mime = mimetypes.guess_type(p.name)[0] or "image/png"
            b64 = base64.standard_b64encode(data).decode("ascii")
            self._pending_image_dataurls.append(f"data:{mime};base64,{b64}")
        self._refresh_attach_hint()

    @staticmethod
    def _build_user_content_parts(text: str, image_data_urls: list[str]) -> list[dict[str, Any]]:
        parts: list[dict[str, Any]] = []
        body = (text or "").strip() or ("请根据图片内容回答。" if image_data_urls else "")
        if body:
            parts.append({"type": "text", "text": body})
        for url in image_data_urls:
            parts.append({"type": "image_url", "image_url": {"url": url}})
        return parts

    def _new_chat(self) -> None:
        self._pending_image_dataurls.clear()
        self._refresh_attach_hint()
        sid = next(self._session_id_counter)
        title = "未命名对话"
        session = ChatSession(session_id=sid, title=title)
        self.sessions.append(session)
        self.session_list.insert(tk.END, title)
        self.session_list.selection_clear(0, tk.END)
        idx = len(self.sessions) - 1
        self.session_list.selection_set(idx)
        self.session_list.activate(idx)
        self.current_session = session
        self._render_session()

    def _delete_current_chat(self) -> None:
        if self.current_session is None:
            return
        idx = self._session_index(self.current_session.session_id)
        if idx is None:
            return
        del self.sessions[idx]
        self.session_list.delete(idx)
        if not self.sessions:
            self.current_session = None
            self._new_chat()
            return
        new_idx = min(idx, len(self.sessions) - 1)
        self.session_list.selection_set(new_idx)
        self.current_session = self.sessions[new_idx]
        self._render_session()

    def _session_index(self, session_id: int) -> Optional[int]:
        for i, s in enumerate(self.sessions):
            if s.session_id == session_id:
                return i
        return None

    def _on_select_session(self, _event: Optional[tk.Event] = None) -> None:
        sel = self.session_list.curselection()
        if not sel:
            return
        idx = sel[0]
        if idx < 0 or idx >= len(self.sessions):
            return
        self.current_session = self.sessions[idx]
        self._render_session()

    def _on_rename_session(self, _event: Optional[tk.Event] = None) -> None:
        sel = self.session_list.curselection()
        if not sel:
            return
        idx = sel[0]
        if idx < 0 or idx >= len(self.sessions):
            return
        session = self.sessions[idx]
        new_title = simpledialog.askstring("重命名会话", "请输入新的会话标题：", initialvalue=session.title, parent=self.root)
        if not new_title:
            return
        clean = " ".join(new_title.strip().split())
        if not clean:
            return
        session.title = clean[:32]
        session.is_titled_from_user = True
        self.session_list.delete(idx)
        self.session_list.insert(idx, session.title)
        self.session_list.selection_clear(0, tk.END)
        self.session_list.selection_set(idx)
        self.session_list.activate(idx)

    def _on_session_context_menu(self, event: tk.Event) -> None:
        idx = self.session_list.nearest(event.y)
        if idx >= 0 and idx < len(self.sessions):
            self.session_list.selection_clear(0, tk.END)
            self.session_list.selection_set(idx)
            self.session_list.activate(idx)
            self.current_session = self.sessions[idx]

        menu = tk.Menu(self.root, tearoff=0)
        menu.add_command(label="新建对话", command=self._new_chat)
        menu.add_command(label="重命名", command=self._on_rename_session)
        menu.add_separator()
        menu.add_command(label="删除对话", command=self._delete_current_chat)
        menu.tk_popup(event.x_root, event.y_root)

    def _update_session_title_from_user_text(self, session: ChatSession, text: str) -> None:
        if session.is_titled_from_user:
            return
        clean = " ".join((text or "").strip().split())
        if not clean:
            return
        title = clean[:16] + ("..." if len(clean) > 16 else "")
        session.title = title
        session.is_titled_from_user = True
        idx = self._session_index(session.session_id)
        if idx is None:
            return
        self.session_list.delete(idx)
        self.session_list.insert(idx, title)
        self.session_list.selection_clear(0, tk.END)
        self.session_list.selection_set(idx)
        self.session_list.activate(idx)

    def _apply_model_to_current(self) -> None:
        if self.current_session and self.current_session.agent:
            self.current_session.agent.model = self.model_var.get().strip() or self.current_session.agent.model
        self._append("助手", f"当前会话模型已设置为：{self.model_var.get().strip() or '默认'}", persist=False)

    def _on_send(self, _event: Optional[tk.Event] = None) -> None:
        if self._running:
            return
        if not self._has_config():
            messagebox.showwarning("尚未就绪", "请先在设置中配置 API Key。")
            return
        text = self.input_box.get().strip()
        image_urls = list(self._pending_image_dataurls)
        if not text and not image_urls:
            return
        session = self.current_session
        if session is None:
            messagebox.showwarning("无会话", "请先新建一个对话。")
            return
        if text and _text_suggests_local_shell(text) and not self.enable_host_shell_var.get():
            messagebox.showwarning(
                "请先开启「本机 shell」",
                "你这句话像是在本机创建目录或执行命令。\n\n"
                "请点左侧「设置」→ 勾选「允许本机 shell 命令」→「保存到 .env」。\n"
                "保存后在本对话继续发送即可（程序会自动重新加载工具）；若仍无工具可再点「新建对话」。\n\n"
                "未开启时模型只能给出手动步骤，无法在磁盘上真正建文件夹。",
            )
            return
        model = self.model_var.get().strip() or DEFAULT_LLM_MODEL
        if image_urls and not _model_likely_supports_vision(model):
            ok = messagebox.askyesno(
                "当前模型可能不支持图片",
                f"当前模型：{model}\n\n"
                "硅基流动等网关会对非视觉模型返回错误（例如 20041：The model is not a VLM）。\n"
                "发图请在下方模型列表中改用名称含 VL 的模型，或在模型框中粘贴你网关支持的多模态模型 ID。\n\n"
                "仍要尝试发送？",
                icon=messagebox.WARNING,
            )
            if not ok:
                return
        self._update_session_title_from_user_text(session, text or "图片消息")
        self.input_box.delete(0, tk.END)
        self._pending_image_dataurls.clear()
        self._refresh_attach_hint()
        display = text
        if image_urls:
            display = (text or "（请根据图片回答）") + f"\n（已附加 {len(image_urls)} 张图片）"
        self._append("用户", display)
        self._set_busy(True)
        user_for_agent = (text or "请根据图片内容回答。").strip()
        parts = self._build_user_content_parts(text, image_urls) if image_urls else None
        future = self._submit_async(self._run_turn_async(session, user_for_agent, model, user_content_parts=parts))
        future.add_done_callback(lambda f, sid=session.session_id: self._on_turn_done(f, sid))

    @staticmethod
    def _is_retryable_error(exc: Exception) -> bool:
        if isinstance(exc, (TimeoutError, asyncio.TimeoutError, APITimeoutError, APIConnectionError)):
            return True
        name = exc.__class__.__name__.lower()
        txt = str(exc).lower()
        if "timeout" in name or "connection" in name or "timed out" in txt or "temporarily unavailable" in txt:
            return True
        # 网关偶发 502/503/504，自动重试一次常能恢复（多为链路或节点抖动，非你填错 key）。
        for frag in ("502", "503", "504", "connection reset", "eof occurred", "ssl", "broken pipe"):
            if frag in txt:
                return True
        return False

    def _session_agent_missing_optional_tools(self, session: ChatSession) -> bool:
        """设置里已开 ADB/本机 shell，但当前会话的 Agent 仍是旧注册表时，需要重建。"""
        agent = session.agent
        if agent is None or agent.tools is None:
            return False
        names = set(agent.tools.get_tool_names())
        if self.enable_host_shell_var.get() and not {"local_shell", "write_file"} <= names:
            return True
        if self.enable_adb_var.get() and not any(n.startswith("adb_") for n in names):
            return True
        return False

    async def _run_turn_async(
        self,
        session: ChatSession,
        user_text: str,
        model: str,
        *,
        user_content_parts: Optional[list[dict[str, Any]]] = None,
    ) -> tuple[str, bool]:
        if session.agent is not None and self._session_agent_missing_optional_tools(session):
            session.agent = None
        if session.agent is None:
            session.agent = self._build_agent(model_override=model, session_id=session.session_id)
        else:
            session.agent.model = model or session.agent.model
        attempts = max(1, self.max_auto_retry + 1)
        retried = False
        last_err: Optional[Exception] = None
        for idx in range(attempts):
            try:
                if user_content_parts:
                    reply = await asyncio.wait_for(
                        session.agent.run(user_text, user_content_parts=user_content_parts),
                        timeout=self.turn_timeout_s,
                    )
                else:
                    reply = await asyncio.wait_for(session.agent.run(user_text), timeout=self.turn_timeout_s)
                return reply, retried
            except Exception as exc:
                last_err = exc
                if idx < attempts - 1 and self._is_retryable_error(exc):
                    retried = True
                    await asyncio.sleep(0.8)
                    continue
                raise exc
        raise RuntimeError(str(last_err) if last_err else "unknown error")

    def _on_turn_done(self, future: object, sid: int) -> None:
        try:
            reply, retried = future.result()  # type: ignore[attr-defined]
            kind = "chat_ok_retry" if retried else "chat_ok"
            self._result_queue.put((kind, sid, str(reply)))
        except TimeoutError:
            self._result_queue.put(
                (
                    "chat_err",
                    sid,
                    f"本轮等待超过 {int(self.turn_timeout_s)} 秒，已自动超时。"
                    "建议切换更快模型，或对实时查询问题稍后重试。",
                )
            )
        except Exception as exc:
            err_s = str(exc).strip()
            if not err_s:
                err_s = (
                    f"{exc.__class__.__name__}（无详细文本；常见于到模型网关的网络中断、代理或防火墙拦截。"
                    "若工具已显示「已完成」仍失败，多半是**下一轮**连大模型 API 失败，可换网络或稍后重试。）"
                )
            low = err_s.lower()
            if any(
                x in low
                for x in (
                    "connection",
                    "timeout",
                    "timed out",
                    "502",
                    "503",
                    "504",
                    "network",
                    "ssl",
                    "reset",
                    "refused",
                )
            ) and "【提示】" not in err_s:
                err_s += (
                    "\n\n【说明】工具若已成功，说明访问天气等公开接口正常；"
                    "此处多为访问你配置的模型服务（如硅基）不稳定或路由慢，与「是否选对节点」类似，本质是链路问题，可重试或换时段/网络。"
                )
            if "not a vlm" in low or "20041" in err_s:
                err_s += (
                    "\n\n【提示】当前模型不支持图片；请在模型下拉框选择名称含 VL 的 Qwen，"
                    "或网关文档中列出的多模态模型 ID，再重新附加图片发送。"
                )
            elif "20037" in err_s or "function call is not supported" in low:
                err_s += (
                    "\n\n【提示】硅基上部分 VL 模型不支持 function calling。"
                    "请更新到最新 KunClaw：含 tools 的请求会自动改用 `KUNCLAW_TOOL_MODEL`（默认 Qwen2.5-72B-Instruct）。"
                    "若仍报错，请在 .env 将 `KUNCLAW_TOOL_MODEL` 设为你账号下可用的**纯文本**模型 ID。"
                )
            elif "20012" in err_s or "model does not exist" in low:
                err_s += (
                    "\n\n【提示】模型 ID 与当前 BASE_URL / 账号权限不一致。"
                    "硅基流动请到控制台「模型列表」复制你账号下**仍可用**的完整名称；"
                    "VL 可先换 `Qwen/Qwen2.5-VL-32B-Instruct` 再试（7B VL 可能已下架或限档）。"
                    "确认 `OPENAI_BASE_URL` 为 `https://api.siliconflow.cn/v1`（或你实际使用的硅基地址）。"
                    "勿在硅基上使用控制台模型列表里不存在的模型 ID。"
                )
            self._result_queue.put(("chat_err", sid, err_s))

    def poll(self) -> None:
        try:
            kind, sid, payload = self._result_queue.get_nowait()
        except queue.Empty:
            self.root.after(120, self.poll)
            return

        if kind == "chat_ok":
            self._set_busy(False)
            self._set_health("green", "连接健康")
            target = self._get_session_by_id(sid)
            if target is not None:
                target.messages.append(("助手", payload))
                if self.current_session and self.current_session.session_id == sid:
                    self._add_message_bubble("助手", payload)
        elif kind == "chat_ok_retry":
            self._set_busy(False)
            self._set_health("yellow", "网络抖动（已重试）")
            target = self._get_session_by_id(sid)
            if target is not None:
                target.messages.append(("助手", "网络抖动，已自动重试 1 次并成功。"))
                target.messages.append(("助手", payload))
                if self.current_session and self.current_session.session_id == sid:
                    self._add_message_bubble("助手", "网络抖动，已自动重试 1 次并成功。")
                    self._add_message_bubble("助手", payload)
        elif kind == "chat_err":
            self._set_busy(False)
            self._set_health("red", "连接不稳定")
            target = self._get_session_by_id(sid)
            if target is not None:
                target.messages.append(("错误", payload))
                if self.current_session and self.current_session.session_id == sid:
                    self._add_message_bubble("错误", payload)
            messagebox.showerror("请求失败", payload)
        elif kind == "tool_log":
            target = self._get_session_by_id(sid)
            if target is not None:
                target.messages.append(("助手", payload))
                if self.current_session and self.current_session.session_id == sid:
                    self._add_message_bubble("助手", payload)
        elif kind == "test_ok":
            self.status_var.set("就绪")
            self._set_health("green", "连接健康")
            self._append("助手", payload, persist=False)
            messagebox.showinfo("连接成功", payload)
        elif kind == "test_err":
            self.status_var.set("就绪")
            self._set_health("red", "连接异常")
            self._append("助手", f"连接失败：{payload}", persist=False)
            messagebox.showerror("连接失败", payload)
        self.root.after(120, self.poll)

    def _get_session_by_id(self, session_id: int) -> Optional[ChatSession]:
        for session in self.sessions:
            if session.session_id == session_id:
                return session
        return None

    def _open_settings(self) -> None:
        dlg = tk.Toplevel(self.root)
        dlg.title("连接设置")
        dlg.geometry("760x420")
        dlg.transient(self.root)
        dlg.grab_set()

        frame = ttk.Frame(dlg, padding=12)
        frame.pack(fill=tk.BOTH, expand=True)
        frame.columnconfigure(1, weight=1)

        ttk.Label(frame, text="OPENAI_API_KEY").grid(row=0, column=0, sticky="w", pady=6)
        self.api_key_entry = ttk.Entry(frame, textvariable=self.api_key_var, show="*")
        self.api_key_entry.grid(row=0, column=1, sticky="ew", pady=6)
        self._bind_entry_context_menu(self.api_key_entry)
        ttk.Checkbutton(frame, text="显示", variable=self.show_key_var, command=self._toggle_key_visibility).grid(
            row=0, column=2, sticky="w", padx=(8, 0)
        )

        ttk.Label(frame, text="OPENAI_BASE_URL").grid(row=1, column=0, sticky="w", pady=6)
        base_url_entry = ttk.Entry(frame, textvariable=self.base_url_var)
        base_url_entry.grid(row=1, column=1, columnspan=2, sticky="ew", pady=6)
        self._bind_entry_context_menu(base_url_entry)

        ttk.Label(frame, text="OPENAI_MODEL").grid(row=2, column=0, sticky="w", pady=6)
        model_entry = ttk.Combobox(frame, textvariable=self.model_var, state="normal", values=DEFAULT_MODELS)
        model_entry.grid(
            row=2, column=1, columnspan=2, sticky="ew", pady=6
        )
        self._bind_entry_context_menu(model_entry)

        ttk.Checkbutton(
            frame,
            text="启用 ADB 本地工具（高风险，允许模型调用本机 adb 进行只读诊断）",
            variable=self.enable_adb_var,
        ).grid(row=3, column=0, columnspan=3, sticky="w", pady=(8, 2))
        ttk.Label(
            frame,
            text="提示：需本机已安装 adb 并在 PATH；默认开启，可在 .env 写 KUNCLAW_ENABLE_ADB=0 关闭。",
            style="Muted.TLabel",
        ).grid(row=4, column=0, columnspan=3, sticky="w")

        ttk.Checkbutton(
            frame,
            text="允许本机 shell 命令（高风险：模型可调用 local_shell 执行 cmd 命令，如 mkdir）",
            variable=self.enable_host_shell_var,
        ).grid(row=5, column=0, columnspan=3, sticky="w", pady=(10, 2))
        ttk.Label(
            frame,
            text="提示：默认开启本机 shell；保存到 .env 写 KUNCLAW_ENABLE_HOST_SHELL=0 可关闭。保存后本会话会自动重载工具。",
            style="Muted.TLabel",
        ).grid(row=6, column=0, columnspan=3, sticky="w")

        actions = ttk.Frame(frame)
        actions.grid(row=7, column=0, columnspan=3, sticky="e", pady=(12, 0))
        self._make_smooth_button(actions, text="保存到 .env", command=self._save_config, role="secondary", width=10).grid(
            row=0, column=0, padx=(0, 8)
        )
        self._make_smooth_button(actions, text="测试连接", command=self._test_connection, role="secondary", width=10).grid(
            row=0, column=1, padx=(0, 8)
        )
        self._make_smooth_button(actions, text="重载配置", command=self._reload_agent, role="secondary", width=10).grid(
            row=0, column=2, padx=(0, 8)
        )
        self._make_smooth_button(actions, text="关闭", command=dlg.destroy, role="secondary", width=8).grid(row=0, column=3)

    def _test_connection(self) -> None:
        api_key = self.api_key_var.get().strip()
        base_url = self.base_url_var.get().strip()
        model = self.model_var.get().strip() or DEFAULT_LLM_MODEL
        if not api_key:
            messagebox.showwarning("缺少 API Key", "请先填写 OPENAI_API_KEY，再测试连接。")
            return

        self.status_var.set("测试连接中...")
        self._set_health("yellow", "测试中")
        future = self._submit_async(self._async_connection_test(api_key, base_url, model))
        future.add_done_callback(lambda f, m=model: self._on_test_future_done(f, m))

    @staticmethod
    async def _async_connection_test(api_key: str, base_url: str, model: str) -> None:
        client = AsyncOpenAI(api_key=api_key, base_url=base_url or None)
        await client.chat.completions.create(
            model=model,
            messages=[{"role": "user", "content": "ping"}],
            temperature=0.0,
            max_tokens=1,
        )

    def _on_test_future_done(self, future: object, model: str) -> None:
        try:
            future.result()  # type: ignore[attr-defined]
            self._result_queue.put(("test_ok", 0, f"连接成功：模型 `{model}` 可用。"))
        except Exception as exc:
            self._result_queue.put(("test_err", 0, str(exc)))


def main() -> None:
    root = tk.Tk()
    app = DesktopChatApp(root)
    app.poll()
    root.mainloop()


if __name__ == "__main__":
    main()

