"""Authenticated, non-persisting probes of administrator-supplied AI settings."""

from __future__ import annotations

import json
import re
import threading
import time
from collections.abc import Callable
from urllib.parse import urlsplit

import httpx

from ..contracts.ai_llm_quota import AiAskLlmStoredConfig
from ..contracts.rag_search import RagSearchConfig
from ..settings import ai_llm_force_disabled
from .ai_credentials import exposed_in, valid_credential
from .ai_llm_daily_quota import (
    DailyLLMQuotaExceeded, DailyLLMQuotaUnavailable, daily_llm_quota_question_scope,
    daily_llm_quota_service,
)
from .rag_search_http_client import RagSearchHttpClient

_CAPACITY = threading.BoundedSemaphore(2)
_TIMEOUT = 10.0
_MAX_BYTES = 1_000_000
_MESSAGES = {
    "INVALID_REQUEST": "测试参数有误，请检查输入。",
    "INVALID_ENDPOINT": "服务地址无效。请使用 HTTPS，仅本机地址可用 HTTP。",
    "CREDENTIAL_REQUIRED": "该地址没有可用的凭据，请先输入凭据。",
    "INVALID_CREDENTIAL": "凭据格式无效，请检查是否包含空格或换行。",
    "AUTH_FAILED": "服务拒绝了身份验证，请检查凭据及访问权限。",
    "MODEL_REQUIRED": "请输入有效的模型名称。",
    "MODEL_UNAVAILABLE": "模型不可用，请检查模型名称或访问权限。",
    "MODELS_UNAVAILABLE": "服务未提供可用的模型列表，请手动填写模型名称。",
    "QUOTA_EXCEEDED": "服务商余额或可用额度不足。",
    "DAILY_QUOTA_EXCEEDED": "今日 AI 问答额度已用完。",
    "DAILY_QUOTA_UNAVAILABLE": "暂时无法核验每日 AI 问答额度。",
    "RATE_LIMITED": "服务商请求过于频繁，请稍后再试。",
    "CONNECTION_TIMEOUT": "连接超时，请稍后再试。",
    "CONNECTION_FAILED": "连接失败，请检查服务地址、网络和证书。",
    "INVALID_RESPONSE": "服务响应不符合接口要求。",
    "REMOTE_UNAVAILABLE": "远端服务暂时不可用。",
    "FORCED_OFF": "部署已紧急停用模型调用。",
    "BUSY": "正在测试其他连接，请稍后再试。",
    "RAG_NOT_READY": "RAG 服务尚未就绪，请检查服务与索引状态。",
}


class ConnectionTestError(Exception):
    """Never forward provider status codes, URLs, response text or transport errors."""

    status_code = 422

    def __init__(self, code: str) -> None:
        self.code = code
        self.message = _MESSAGES[code]
        super().__init__(self.message)


def _address(kind: str, payload: dict) -> str:
    value = payload.get("baseUrl" if kind == "llm" else "serviceUrl")
    try:
        if not isinstance(value, str) or any(c in value for c in ("\\", "?", "#")):
            raise ValueError()
        if any(c.isspace() or ord(c) < 32 for c in value.strip()) or "%" in urlsplit(value).netloc:
            raise ValueError()
        if kind == "rag":
            # Local retrieval intentionally permits arbitrary inactive legacy
            # addresses. A probe always uses the stricter External rules.
            return RagSearchConfig(enabled=True, retrievalMode="external", serviceUrl=value).service_url
        endpoint = AiAskLlmStoredConfig(baseUrl=value).base_url
        if not endpoint:
            raise ValueError()
        return endpoint
    except ValueError:
        raise ConnectionTestError("INVALID_ENDPOINT") from None


def _provider_error(status: int, content: dict, listing: bool) -> None:
    error = content.get("error")
    identifier = (error.get("code") or error.get("type")) if isinstance(error, dict) else None
    code = identifier.lower() if isinstance(identifier, str) else ""
    if status in (401, 403) or code in ("invalid_api_key", "authentication_error", "permission_denied"):
        raise ConnectionTestError("AUTH_FAILED")
    if status == 402 or code in ("insufficient_quota", "insufficient_balance", "billing_hard_limit_reached"):
        raise ConnectionTestError("QUOTA_EXCEEDED")
    if status == 429:
        raise ConnectionTestError("RATE_LIMITED")
    if status in (408, 504):
        raise ConnectionTestError("CONNECTION_TIMEOUT")
    if status >= 500:
        raise ConnectionTestError("REMOTE_UNAVAILABLE")
    if status in (404, 405) or code in ("model_not_found", "invalid_model", "model_not_exist"):
        raise ConnectionTestError("MODELS_UNAVAILABLE" if listing else "MODEL_UNAVAILABLE")
    raise ConnectionTestError("INVALID_RESPONSE")


def _llm_request(client: httpx.Client, endpoint: str, key: str, body: dict | None) -> dict:
    listing = body is None
    path = "/models" if listing else "/chat/completions"
    deadline = time.monotonic() + _TIMEOUT
    with client.stream(
        "GET" if listing else "POST", endpoint + path, json=body, follow_redirects=False,
        headers={"Authorization": f"Bearer {key}", "Accept": "application/json", "Accept-Encoding": "identity"},
    ) as response:
        # Bound both the decoded data and time spent on a slow response.
        if response.headers.get("Content-Encoding", "identity").lower() != "identity":
            raise ConnectionTestError("INVALID_RESPONSE")
        data = bytearray()
        for chunk in response.iter_bytes():
            if time.monotonic() >= deadline:
                raise ConnectionTestError("CONNECTION_TIMEOUT")
            if len(data) + len(chunk) > _MAX_BYTES:
                raise ConnectionTestError("INVALID_RESPONSE")
            data.extend(chunk)
        try:
            parsed = json.loads(data)
        except (ValueError, RecursionError):
            parsed = None
        result = parsed if isinstance(parsed, dict) else {}
        if not response.is_success or result.get("error"):
            _provider_error(response.status_code, result, listing)
        return result


def _models(result: dict, key: str) -> list[str]:
    # A provider can echo arbitrary data in a list. Only return unique bounded
    # identifiers, never entire entries, authorization values or raw errors.
    items = result.get("data")
    if not isinstance(items, list):
        raise ConnectionTestError("MODELS_UNAVAILABLE")
    names = {}
    for item in items:
        name = item.get("id") if isinstance(item, dict) else None
        if (isinstance(name, str) and re.fullmatch(r"[\w./:+@-]{1,128}", name)
                and key.casefold() not in name.casefold()):
            names[name] = None
            if len(names) >= 1000:
                break
    if not names:
        raise ConnectionTestError("MODELS_UNAVAILABLE")
    return list(names)


def _chat(client: httpx.Client, endpoint: str, key: str, payload: dict) -> None:
    try:
        model = AiAskLlmStoredConfig(model=payload.get("model", "")).model
    except ValueError:
        raise ConnectionTestError("MODEL_REQUIRED") from None
    if not model:
        raise ConnectionTestError("MODEL_REQUIRED")
    body = {"model": model, "messages": [{"role": "user", "content": "Reply OK."}], "max_tokens": 64}
    if payload.get("disableThinking"):
        body["thinking"] = {"type": "disabled"}
    with daily_llm_quota_question_scope() as question:
        attempt = question.begin_provider_attempt(daily_llm_quota_service)
        try:
            if ai_llm_force_disabled():
                raise ConnectionTestError("FORCED_OFF")
            attempt.mark_dispatched()
            result = _llm_request(client, endpoint, key, body)
        finally:
            attempt.finish()
    choices = result.get("choices")
    first = choices[0] if isinstance(choices, list) and choices else None
    message = first.get("message") if isinstance(first, dict) else None
    content = message.get("content") if isinstance(message, dict) else None
    if not isinstance(content, str) or not content.strip():
        raise ConnectionTestError("INVALID_RESPONSE")


def _rag(client: httpx.Client, endpoint: str, key: str) -> None:
    config = RagSearchConfig(enabled=True, retrievalMode="external", serviceUrl=endpoint)
    result = RagSearchHttpClient(client=client).diagnostics(config, token=key)
    if not result["ready"]:
        code = {
            "service_unauthorized": "AUTH_FAILED", "timeout": "CONNECTION_TIMEOUT",
            "busy": "BUSY", "index_not_ready": "RAG_NOT_READY", "invalid_response": "INVALID_RESPONSE",
        }.get(result["reasonCode"], "RAG_NOT_READY" if result["health"] == "ok" else "CONNECTION_FAILED")
        raise ConnectionTestError(code)


def test_connection(kind: str, payload: dict, lookup: Callable[[str, str], str]) -> dict:
    """Probe a draft without changing stored credentials, endpoint or activation state."""
    if kind not in ("llm", "rag") or not isinstance(payload, dict):
        raise ConnectionTestError("INVALID_REQUEST")
    allowed = {"baseUrl", "model", "credential", "action", "disableThinking"} if kind == "llm" else {
        "serviceUrl", "credential",
    }
    action = payload.get("action", "test")
    if (set(payload) - allowed or action not in ("test", "models")
            or not isinstance(payload.get("disableThinking", False), bool)):
        raise ConnectionTestError("INVALID_REQUEST")
    if kind == "llm" and ai_llm_force_disabled():
        raise ConnectionTestError("FORCED_OFF")
    endpoint = _address(kind, payload)
    if not _CAPACITY.acquire(blocking=False):
        raise ConnectionTestError("BUSY")
    try:
        key = payload["credential"] if "credential" in payload else lookup(kind, endpoint)
        if not key:
            raise ConnectionTestError("CREDENTIAL_REQUIRED")
        if isinstance(key, str) and exposed_in(key, endpoint, payload.get("model")):
            raise ConnectionTestError("INVALID_REQUEST")
        if not valid_credential(key):
            raise ConnectionTestError("INVALID_CREDENTIAL")
        start = time.monotonic()
        data = {}
        with httpx.Client(trust_env=False, follow_redirects=False, timeout=_TIMEOUT) as client:
            if kind == "rag":
                _rag(client, endpoint, key)
            elif action == "models":
                data["models"] = _models(_llm_request(client, endpoint, key, None), key)
            else:
                _chat(client, endpoint, key, payload)
        return dict(ok=True, latencyMs=round((time.monotonic() - start) * 1000), **data)
    except DailyLLMQuotaExceeded:
        raise ConnectionTestError("DAILY_QUOTA_EXCEEDED") from None
    except DailyLLMQuotaUnavailable:
        raise ConnectionTestError("DAILY_QUOTA_UNAVAILABLE") from None
    except httpx.TimeoutException:
        raise ConnectionTestError("CONNECTION_TIMEOUT") from None
    except RecursionError:
        # A hostile or malformed RAG error body may exceed JSON's nesting limit.
        raise ConnectionTestError("INVALID_RESPONSE") from None
    except (httpx.HTTPError, httpx.InvalidURL, OSError, UnicodeError):
        raise ConnectionTestError("CONNECTION_FAILED") from None
    finally:
        _CAPACITY.release()
