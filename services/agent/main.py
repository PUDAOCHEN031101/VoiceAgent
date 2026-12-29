"""
Agent 编排服务：POST /agent 接收 user_text → 调硅基流动 → {reply, tools}。
数据流：JSON body → cloud_llm → 规范化 tools；错误时返回可播报文案。

运行示例（仓库根目录）：
  export PYTHONPATH=.
  export MOCK_AGENT=1
  export ALLOW_INSECURE_NO_TOKEN=1
  uvicorn services.agent.main:app --host 127.0.0.1 --port 8702
"""

from __future__ import annotations

import os

import httpx
from fastapi import Depends, FastAPI, HTTPException
from fastapi.responses import JSONResponse

from voiceagent.auth import bearer_dependency
from voiceagent.schemas import AgentRequest, HealthResponse

from services.agent.cloud_llm import run_cloud_agent

app = FastAPI(title="VoiceAgent Agent", version="0.1.0")

_MAX_TOOLS_PER_ROUND = int(os.environ.get("MAX_TOOLS_PER_ROUND", "8"))


@app.get("/health", response_model=HealthResponse)
def health() -> HealthResponse:
    return HealthResponse(service="agent")


@app.post("/agent", dependencies=[Depends(bearer_dependency)])
async def agent(req: AgentRequest) -> JSONResponse:
    try:
        out = await run_cloud_agent(req.user_text)
    except RuntimeError as e:
        raise HTTPException(status_code=503, detail=str(e)) from e
    except httpx.HTTPStatusError:
        raise HTTPException(status_code=502, detail="upstream_llm_http_error") from None
    except httpx.RequestError:
        raise HTTPException(status_code=502, detail="upstream_llm_network_error") from None
    except Exception:
        # 不向上游泄露堆栈与 HTTP 原文
        raise HTTPException(status_code=502, detail="upstream_llm_failed") from None

    if len(out.tools) > _MAX_TOOLS_PER_ROUND:
        raise HTTPException(status_code=400, detail="too many tools in one round")

    return JSONResponse(out.model_dump())
