"""Resolve saved preferences and deployment controls for both management and execution."""
from __future__ import annotations

from dataclasses import dataclass, replace

from ..contracts.ai_llm_quota import AiAskLlmStoredConfig
from ..settings import (
    AIAskLLMConfig,
    ai_llm_force_disabled,
    get_ai_llm_max_concurrency,
)
from .ai_credentials import lookup
from .ai_llm_daily_quota import DailyLLMQuotaUnavailable, daily_llm_quota_service


@dataclass(frozen=True)
class ResolvedLLMSettings:
    source: str
    preferences: AiAskLlmStoredConfig
    runtime: AIAskLLMConfig | None
    availability: str


def resolve_llm_settings() -> ResolvedLLMSettings:
    source, stored = daily_llm_quota_service.read_stored_llm_config()
    preferences = stored if stored is not None else AiAskLlmStoredConfig()
    key = lookup("llm", preferences.base_url)
    concurrency = get_ai_llm_max_concurrency()
    runtime = None
    if preferences.base_url and preferences.model and key and concurrency is not None:
        runtime = AIAskLLMConfig(
            enabled=preferences.enabled,
            indicator_development_enabled=preferences.indicator_development_enabled,
            base_url=preferences.base_url,
            model=preferences.model,
            api_key=key,
            timeout_ms=preferences.timeout_ms,
            max_tokens=preferences.max_tokens,
            max_concurrency=concurrency,
            disable_thinking=preferences.disable_thinking,
        )
    if ai_llm_force_disabled():
        availability = "forced_off"
        if runtime is not None:
            runtime = replace(runtime, enabled=False, indicator_development_enabled=False)
    elif not preferences.enabled:
        availability = "disabled"
    elif runtime is None:
        availability = "invalid_deployment"
    else:
        availability = "enabled"
    return ResolvedLLMSettings(source, preferences, runtime, availability)


def get_effective_ai_llm_config() -> AIAskLLMConfig | None:
    try:
        return resolve_llm_settings().runtime
    except DailyLLMQuotaUnavailable:
        return None
