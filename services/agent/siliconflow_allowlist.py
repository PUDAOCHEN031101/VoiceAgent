"""Select tool-capable models without bundling account-specific provider data.

SILICONFLOW_MODEL names the default chat model. SILICONFLOW_TOOL_CHAT_MODELS
lists additional tool-capable IDs. SILICONFLOW_ALLOWED_MODELS lists other
permitted IDs such as embedding models. Separate each list with commas.
"""

from __future__ import annotations

import os


def _configured_ids(name: str) -> frozenset[str]:
    return frozenset(part.strip() for part in os.environ.get(name, "").split(",") if part.strip())


DEFAULT_VOICEAGENT_MODEL = os.environ.get("SILICONFLOW_MODEL", "").strip() or "Qwen/Qwen2.5-7B-Instruct"
TOOL_CHAT_MODEL_IDS = _configured_ids("SILICONFLOW_TOOL_CHAT_MODELS") | frozenset({DEFAULT_VOICEAGENT_MODEL})
ALLOWED_SILICONFLOW_MODEL_IDS = _configured_ids("SILICONFLOW_ALLOWED_MODELS") | TOOL_CHAT_MODEL_IDS


def _select_model(model: str, fallback: str | None, allowed: frozenset[str]) -> str:
    for candidate in (model, fallback):
        model_id = (candidate or "").strip()
        if model_id in allowed:
            return model_id
    return DEFAULT_VOICEAGENT_MODEL


def coerce_allowed_model(model: str, *, fallback: str | None = None) -> str:
    """Select a model visible to the account, including non-chat models."""
    return _select_model(model, fallback, ALLOWED_SILICONFLOW_MODEL_IDS)


def coerce_agent_model(model: str, *, fallback: str | None = None) -> str:
    """Choose only a tool-capable model, falling back to the configured default."""
    return _select_model(model, fallback, TOOL_CHAT_MODEL_IDS)
