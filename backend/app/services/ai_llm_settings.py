"""Resolve saved preferences and deployment controls for both management and execution."""
from __future__ import annotations

from dataclasses import dataclass, replace

from ..contracts.ai_llm_quota import AiAskLlmStoredConfig
from ..settings import (
    AIAskLLMConfig,
    ai_llm_force_disabled,
    get_ai_llm_api_key,
    get_ai_llm_config,
    get_ai_llm_max_concurrency,
    get_string_env,
    parse_bool,
)
from .ai_llm_daily_quota import DailyLLMQuotaUnavailable, daily_llm_quota_service


@dataclass(frozen=True)
class ResolvedLLMSettings:
    source: str
    preferences: AiAskLlmStoredConfig
    runtime: AIAskLLMConfig | None
    availability: str


def resolve_llm_settings() -> ResolvedLLMSettings:
    source, stored = daily_llm_quota_service.read_stored_llm_config()
    if stored is None:
        runtime = get_ai_llm_config()
        requested = parse_bool(get_string_env("AI_ASK_ENABLED"))
        preferences = AiAskLlmStoredConfig()
        if runtime is not None:
            preferences = AiAskLlmStoredConfig(
                enabled=runtime.enabled,
                baseUrl=runtime.base_url,
                model=runtime.model,
                timeoutMs=runtime.timeout_ms,
                maxTokens=runtime.max_tokens,
                disableThinking=runtime.disable_thinking,
            )
            runtime = replace(runtime, indicator_development_enabled=preferences.indicator_development_enabled)
    else:
        preferences = stored
        requested = stored.enabled
        key = get_ai_llm_api_key()
        concurrency = get_ai_llm_max_concurrency()
        runtime = None
        if stored.base_url and stored.model and key and concurrency is not None:
            runtime = AIAskLLMConfig(
                enabled=stored.enabled,
                indicator_development_enabled=stored.indicator_development_enabled,
                base_url=stored.base_url,
                model=stored.model,
                api_key=key,
                timeout_ms=stored.timeout_ms,
                max_tokens=stored.max_tokens,
                max_concurrency=concurrency,
                disable_thinking=stored.disable_thinking,
            )
    if ai_llm_force_disabled():
        availability = "forced_off"
        if runtime is not None:
            runtime = replace(runtime, enabled=False, indicator_development_enabled=False)
    elif not requested:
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
