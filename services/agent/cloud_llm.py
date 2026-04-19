"""
调用硅基流动（OpenAI 兼容 Chat Completions + tools）。
数据流：user_text → messages + tools JSON → HTTPS → 解析 assistant.tool_calls → 内部 tools 列表。
"""

from __future__ import annotations

import json
import os
from typing import Any

import httpx

from voiceagent.schemas import AgentResponse


def openai_tools() -> list[dict[str, Any]]:
    """供 Chat Completions 的 tools 参数；与 voiceagent.schemas 字段语义对齐。"""
    return [
        {
            "type": "function",
            "function": {
                "name": "open_url",
                "description": "在默认浏览器中打开 https 链接",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "url": {"type": "string", "description": "必须以 https:// 开头"},
                    },
                    "required": ["url"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "launch_app",
                "description": "启动白名单应用（仅允许别名）",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "app": {"type": "string", "enum": ["edge", "notepad"]},
                    },
                    "required": ["app"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "media_volume",
                "description": "系统音量步进",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "direction": {"type": "string", "enum": ["up", "down"]},
                        "steps": {"type": "integer", "minimum": 1, "maximum": 20},
                    },
                    "required": ["direction"],
                },
            },
        },
    ]


async def run_cloud_agent(user_text: str) -> AgentResponse:
    """一次 completion；若模型返回 tool_calls，则填入 tools。"""
    if os.environ.get("MOCK_AGENT", "").strip() == "1":
        return AgentResponse(
            reply="[mock-agent] 未调用云 API",
            tools=[
                {
                    "name": "launch_app",
                    "arguments": {"app": "notepad"},
                }
            ],
        )

    api_key = os.environ.get("SILICONFLOW_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("SILICONFLOW_API_KEY 未设置；联调可设 MOCK_AGENT=1")

    base = os.environ.get("SILICONFLOW_BASE_URL", "https://api.siliconflow.cn/v1").rstrip("/")
    model = os.environ.get("SILICONFLOW_MODEL", "Qwen/Qwen2.5-7B-Instruct").strip()
    timeout = float(os.environ.get("SILICONFLOW_TIMEOUT_SEC", "60"))

    url = f"{base}/chat/completions"
    body: dict[str, Any] = {
        "model": model,
        "messages": [
            {
                "role": "system",
                "content": (
                    "你是语音助手编排器。用户通过语音控制电脑。"
                    "需要打开网页或启动程序时，必须调用提供的 function。"
                    "不要输出自然语言里的可执行路径；仅用工具。"
                    "若只是闲聊，不要调用工具，用简短中文回复。"
                ),
            },
            {"role": "user", "content": user_text},
        ],
        "tools": openai_tools(),
        "tool_choice": "auto",
        "temperature": 0.2,
    }

    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}

    async with httpx.AsyncClient(timeout=timeout) as client:
        r = await client.post(url, headers=headers, json=body)
        r.raise_for_status()
        data = r.json()

    choice = (data.get("choices") or [{}])[0]
    msg = choice.get("message") or {}
    reply_text = (msg.get("content") or "").strip()
    raw_tools = msg.get("tool_calls") or []

    out_tools: list[dict[str, Any]] = []
    for tc in raw_tools:
        fn = tc.get("function") or {}
        name = fn.get("name")
        arg_raw = fn.get("arguments") or "{}"
        try:
            args = json.loads(arg_raw) if isinstance(arg_raw, str) else arg_raw
        except json.JSONDecodeError:
            continue
        if isinstance(name, str) and name:
            out_tools.append({"name": name, "arguments": args})

    return AgentResponse(reply=reply_text, tools=out_tools)
