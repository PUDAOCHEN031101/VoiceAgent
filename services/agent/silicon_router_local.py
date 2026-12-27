"""Use an explicitly configured local model router, or return the fallback."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path


def _env_truthy(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in ("1", "true", "yes", "on")


def resolve_routed_model_id(user_text: str, fallback: str) -> str:
    """同步函数；在 cloud_llm 里用 asyncio.to_thread 调用。未启用或失败时返回 fallback。"""
    if not _env_truthy("SILICONFLOW_USE_ROUTER"):
        return fallback

    text = (user_text or "").strip()
    if not text:
        return fallback

    max_q = int(os.environ.get("SILICONFLOW_ROUTER_MAX_QUERY_CHARS", "4000") or "4000")
    if len(text) > max_q:
        text = text[:max_q]

    py_s = os.environ.get("SILICON_ROUTER_PYTHON", "").strip()
    cli_s = os.environ.get("SILICON_ROUTER_CLI", "").strip()
    if not py_s or not cli_s:
        return fallback
    py, cli = Path(py_s), Path(cli_s)

    profile = (os.environ.get("SILICONFLOW_ROUTER_PROFILE") or "siliconflow").strip() or "siliconflow"
    timeout = float(os.environ.get("SILICONFLOW_ROUTER_TIMEOUT_SEC", "8") or "8")

    cmd = [str(py), "-B", str(cli), "route", text, "--profile", profile]
    cwd = str(cli.parent)
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            cwd=cwd,
            env={k: os.environ[k] for k in ("PATH", "HOME", "LANG") if k in os.environ},
        )
    except (FileNotFoundError, subprocess.TimeoutExpired, OSError):
        return fallback

    if proc.returncode != 0:
        return fallback

    out = (proc.stdout or "").strip()
    i = out.find("{")
    if i < 0:
        return fallback
    try:
        data = json.loads(out[i:])
    except json.JSONDecodeError:
        return fallback

    model = data.get("推荐模型")
    if isinstance(model, str) and model.strip():
        return model.strip()
    return fallback
