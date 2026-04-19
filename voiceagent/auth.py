"""本机服务 Bearer token 校验（与 plan.md 一致：127.0.0.1 + token）。"""

from __future__ import annotations

import os

from fastapi import Header, HTTPException


def require_service_token(authorization: str | None) -> None:
    """
    若环境变量 SERVICE_TOKEN 已设置，则要求 Header:
    Authorization: Bearer <SERVICE_TOKEN>
    若未设置 SERVICE_TOKEN 且 ALLOW_INSECURE_NO_TOKEN=1，则跳过（仅本地开发）。
    """
    expected = os.environ.get("SERVICE_TOKEN", "").strip()
    if not expected:
        if os.environ.get("ALLOW_INSECURE_NO_TOKEN", "").strip() == "1":
            return
        raise HTTPException(
            status_code=503,
            detail="SERVICE_TOKEN 未配置；本地开发请设 ALLOW_INSECURE_NO_TOKEN=1 或写入 SERVICE_TOKEN",
        )
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="missing bearer token")
    got = authorization.removeprefix("Bearer ").strip()
    if got != expected:
        raise HTTPException(status_code=403, detail="invalid token")


def bearer_dependency(authorization: str | None = Header(default=None)) -> None:
    require_service_token(authorization)
