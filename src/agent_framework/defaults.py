"""与 harness / core 解耦的默认值，避免循环 import。"""

# 未配置 OPENAI_MODEL 时的默认（硅基等常见；OpenAI 请在 .env 设 gpt-*）
DEFAULT_LLM_MODEL = "Qwen/Qwen2.5-72B-Instruct"
