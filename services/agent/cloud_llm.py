"""
调用硅基流动（OpenAI 兼容 Chat Completions + tools）。
数据流：user_text → messages + tools JSON → HTTPS → 解析 assistant.tool_calls → 内部 tools 列表。
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
from functools import cache
from typing import Any

import httpx
from pydantic import BaseModel

from voiceagent.schemas import AgentResponse, LaunchAppArgs, MediaVolumeArgs, OpenUrlArgs

from .silicon_router_local import resolve_routed_model_id
from .siliconflow_allowlist import DEFAULT_VOICEAGENT_MODEL, coerce_agent_model

log = logging.getLogger(__name__)

_SYSTEM_PROMPT = '你是语音助手编排器。用户通过语音控制电脑。需要打开网页或启动程序时，必须调用提供的 function。不要输出自然语言里的可执行路径；仅用工具。若只是闲聊，不要调用工具，用简短中文回复。'


def _tool_repair_on_empty() -> bool:
    """默认开启一轮补请求；设 SILICONFLOW_TOOL_REPAIR_ON_EMPTY=0 关闭。"""
    v = os.environ.get("SILICONFLOW_TOOL_REPAIR_ON_EMPTY", "1").strip().lower()
    if v in ("0", "false", "no", "off"):
        return False
    return True


def _likely_wants_tool(user_text: str) -> bool:
    """启发式：是否像「本机操控」指令（用于可选补打一轮）。"""
    t = user_text.strip()
    if not t:
        return False
    low = t.lower()
    if "https://" in low or "http://" in low:
        return True
    if any(k in t for k in ("用工具打开", "打开网址", "打开网站", "launch_app", "open_url", "media_volume")):
        return True
    if re.search(r"打开\s*https?://", low):
        return True
    if ("记事本" in t or "notepad" in low) and ("打开" in t or "启动" in t):
        return True
    if ("edge" in low or "浏览器" in t) and ("打开" in t or "启动" in t):
        return True
    if "音量" in t and any(p in t for p in ("调", "大", "小", "加", "减", "升高", "降低")):
        return True
    return False


def _repair_user_suffix() -> str:
    return "\n\nUse the available tools for supported actions."


def _parse_assistant(data: dict[str, Any]) -> tuple[str, list[dict[str, Any]]]:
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
    return reply_text, out_tools


async def _post_chat_completion(
    *,
    client: httpx.AsyncClient,
    url: str,
    headers: dict[str, str],
    model: str,
    user_text: str,
    max_retries: int,
) -> dict[str, Any]:
    temp = float(os.environ.get("SILICONFLOW_TEMPERATURE", "0.1"))
    body: dict[str, Any] = {
        "model": model,
        "messages": [
            {"role": "system", "content": _SYSTEM_PROMPT},
            {"role": "user", "content": user_text},
        ],
        "tools": openai_tools(),
        "tool_choice": "auto",
        "temperature": max(0.0, min(2.0, temp)),
    }
    data: dict[str, Any] | None = None
    for attempt in range(max_retries + 1):
        try:
            r = await client.post(url, headers=headers, json=body)
            r.raise_for_status()
            data = r.json()
            break
        except httpx.HTTPStatusError as e:
            st = e.response.status_code
            retryable = st in (408, 429, 500, 502, 503, 504)
            if retryable and attempt < max_retries:
                await asyncio.sleep(min(2.0, 0.4 * (2**attempt)))
                continue
            raise
        except httpx.RequestError:
            if attempt < max_retries:
                await asyncio.sleep(min(2.0, 0.4 * (2**attempt)))
                continue
            raise
    if data is None:
        raise RuntimeError("upstream_llm_no_response")
    return data


@cache
def _argument_schema(arguments: type[BaseModel]) -> dict[str, Any]:
    """The executor models are fixed for the lifetime of the service process."""
    return arguments.model_json_schema()


def _function_tool(
    name: str, description: str, arguments: type[BaseModel], **field_descriptions: str
) -> dict[str, Any]:
    """Project executor constraints onto the supported provider fields."""
    schema = _argument_schema(arguments)
    properties = {}
    for key, field in schema["properties"].items():
        properties[key] = {
            prop: field[prop] for prop in ("type", "minimum", "maximum") if prop in field
        }
        if "enum" in field:
            properties[key]["enum"] = list(field["enum"])
        if key in field_descriptions:
            properties[key]["description"] = field_descriptions[key]
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {
                "type": "object",
                "properties": properties,
                "required": list(schema["required"]),
            },
        },
    }


def openai_tools() -> list[dict[str, Any]]:
    return [
        _function_tool(
            "open_url", "在默认浏览器中打开 https 链接", OpenUrlArgs, url="必须以 https:// 开头"
        ),
        _function_tool("launch_app", "启动白名单应用（仅允许别名）", LaunchAppArgs),
        _function_tool("media_volume", "系统音量步进", MediaVolumeArgs),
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
    raw_model_env = os.environ.get("SILICONFLOW_MODEL", DEFAULT_VOICEAGENT_MODEL).strip()
    fallback_model = coerce_agent_model(raw_model_env)
    model = await asyncio.to_thread(resolve_routed_model_id, user_text, fallback_model)
    model = coerce_agent_model(model, fallback=fallback_model)
    timeout = float(os.environ.get("SILICONFLOW_TIMEOUT_SEC", "60"))

    url = f"{base}/chat/completions"
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    max_retries = max(0, int(os.environ.get("SILICONFLOW_MAX_RETRIES", "2")))

    async with httpx.AsyncClient(timeout=timeout) as client:
        data = await _post_chat_completion(
            client=client,
            url=url,
            headers=headers,
            model=model,
            user_text=user_text,
            max_retries=max_retries,
        )
        reply_text, out_tools = _parse_assistant(data)

        if not out_tools and _tool_repair_on_empty() and _likely_wants_tool(user_text):
            log.info("tool_repair_round: heuristic intent, retrying completion")
            data2 = await _post_chat_completion(
                client=client,
                url=url,
                headers=headers,
                model=model,
                user_text=user_text + _repair_user_suffix(),
                max_retries=max_retries,
            )
            reply2, tools2 = _parse_assistant(data2)
            if tools2:
                return AgentResponse(reply=reply2 or reply_text, tools=tools2)
            if not reply_text and reply2:
                reply_text = reply2

    return AgentResponse(reply=reply_text, tools=out_tools)
