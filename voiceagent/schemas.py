"""
工具调用的 Pydantic 模型（边界数据强校验）。
与 plan.md 第一版白名单工具对齐；执行器仅接受此处声明的 shape。
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, Field, HttpUrl, TypeAdapter


# ---------- 各工具参数（enum / 限定字段）----------


class OpenUrlArgs(BaseModel):
    """仅允许 https，防 file:// 等危险 scheme。"""

    url: HttpUrl


# 首版别名：随 Windows 执行器 config 同步扩充
LaunchAppAlias = Literal["edge", "notepad"]


class LaunchAppArgs(BaseModel):
    app: LaunchAppAlias = Field(description="预置别名，由执行器映射到绝对路径")


class MediaVolumeArgs(BaseModel):
    direction: Literal["up", "down"] = Field(description="音量步进方向")
    steps: Annotated[int, Field(ge=1, le=20)] = 1


# ---------- 单条工具调用（判别联合）----------


class ToolOpenUrl(BaseModel):
    name: Literal["open_url"] = "open_url"
    arguments: OpenUrlArgs


class ToolLaunchApp(BaseModel):
    name: Literal["launch_app"] = "launch_app"
    arguments: LaunchAppArgs


class ToolMediaVolume(BaseModel):
    name: Literal["media_volume"] = "media_volume"
    arguments: MediaVolumeArgs


ToolCallUnion = Annotated[
    ToolOpenUrl | ToolLaunchApp | ToolMediaVolume,
    Field(discriminator="name"),
]

tool_call_adapter: TypeAdapter[ToolCallUnion] = TypeAdapter(ToolCallUnion)


class ExecuteRequest(BaseModel):
    """POST /execute 请求体：一批工具调用。"""

    tools: list[ToolCallUnion] = Field(default_factory=list, max_length=16)


class SttResponse(BaseModel):
    text: str


class AgentRequest(BaseModel):
    user_text: str = Field(min_length=1, max_length=8000)


class AgentResponse(BaseModel):
    """编排服务返回：闲聊走 reply；要动手则 tools 非空。"""

    reply: str = ""
    tools: list[dict] = Field(
        default_factory=list,
        description="已解析为 dict 的工具列表，供执行器二次校验",
    )


class HealthResponse(BaseModel):
    ok: bool = True
    service: str
