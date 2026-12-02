from __future__ import annotations

import json
import os
import threading
import time
import unittest
from unittest.mock import patch

import httpx

from backend.app.services.ai_llm_daily_quota import (
    DailyLLMQuotaExceeded,
    DailyLLMQuotaReservation,
    DailyLLMQuotaUnavailable,
    daily_llm_quota_question_scope,
)
from backend.app.services.ai_llm_provider import (
    MAX_LLM_RESPONSE_BYTES,
    LLMProviderError,
    OpenAICompatibleLLMProvider,
)
from backend.app.settings import (
    AIAskLLMConfig,
    get_ai_ask_max_concurrency,
    get_ai_ask_max_queue,
    get_ai_ask_queue_wait_ms,
    get_ai_llm_config,
)


def llm_config(*, enabled=True, max_concurrency=2, timeout_ms=1000, disable_thinking=False):
    return AIAskLLMConfig(
        enabled=enabled,
        base_url="https://llm.example.invalid/v1",
        model="deepseek-flash-test",
        api_key="test-provider-key",
        timeout_ms=timeout_ms,
        max_tokens=256,
        max_concurrency=max_concurrency,
        disable_thinking=disable_thinking,
    )


def success_response(content='{"answer":"ok","citations":[{"assetId":1}]}'):
    return httpx.Response(200, json={
        "choices": [{"message": {"content": content}, "finish_reason": "stop"}],
    })


class SlowDripBody(httpx.SyncByteStream):
    def __init__(self, *, interval=0.09):
        self.interval = interval
        self.closed = threading.Event()
        self.started = threading.Event()

    def __iter__(self):
        self.started.set()
        for chunk in (b'{"choices":', b'{"message":'):
            if self.closed.wait(self.interval):
                return
            yield chunk

    def close(self):
        self.closed.set()


class _FakeQuotaService:
    def __init__(self, *, exceeded=False, unavailable=False, on_reserve=None):
        self.exceeded = exceeded
        self.unavailable = unavailable
        self.on_reserve = on_reserve
        self.reservations = 0
        self.refunds = []

    def reserve(self):
        self.reservations += 1
        if self.on_reserve is not None:
            self.on_reserve()
        if self.unavailable:
            raise DailyLLMQuotaUnavailable()
        if self.exceeded:
            raise DailyLLMQuotaExceeded()
        return DailyLLMQuotaReservation("2026-11-07")

    def refund(self, reservation):
        self.refunds.append(reservation)
        return True


class OpenAICompatibleLLMProviderTests(unittest.TestCase):
    def _provider(self, handler, *, config=None, quota_service=None):
        transport = httpx.MockTransport(handler)
        client = httpx.Client(transport=transport, follow_redirects=False, trust_env=False)
        return OpenAICompatibleLLMProvider(
            client=client,
            config_getter=lambda: config or llm_config(),
            quota_service=quota_service or _FakeQuotaService(),
        )

    def test_openai_compatible_contract_uses_server_key_and_json_mode(self):
        requests = []

        def handler(request):
            requests.append(request)
            self.assertEqual("https://llm.example.invalid/v1/chat/completions", str(request.url))
            self.assertEqual("Bearer test-provider-key", request.headers["Authorization"])
            payload = json.loads(request.content)
            self.assertEqual("deepseek-flash-test", payload["model"])
            self.assertEqual(0, payload["temperature"])
            self.assertEqual({"type": "json_object"}, payload["response_format"])
            self.assertEqual("贷款余额在哪个表？", json.loads(payload["messages"][1]["content"])["query"])
            return success_response()

        provider = self._provider(handler)
        output = provider.complete_json(
            system_prompt="strict test prompt",
            user_payload={"query": "贷款余额在哪个表？", "candidates": []},
        )

        self.assertEqual('{"answer":"ok","citations":[{"assetId":1}]}', output)
        self.assertEqual(1, len(requests))
        self.assertNotIn("test-provider-key", output)

    def test_thinking_is_disabled_only_when_configured(self):
        """DeepSeek 默认开启 Thinking；仅在显式配置时发送关闭指令。"""
        captured = []

        def handler(request):
            captured.append(json.loads(request.content))
            return success_response()

        # 默认不发送 thinking，保持与其它 OpenAI 兼容端点兼容。
        provider = self._provider(handler)
        provider.complete_json(system_prompt="strict test prompt", user_payload={"query": "q"})
        self.assertNotIn("thinking", captured[-1])

        # 显式开启后发送 DeepSeek 的非思考模式指令。
        provider = self._provider(handler, config=llm_config(disable_thinking=True))
        provider.complete_json(system_prompt="strict test prompt", user_payload={"query": "q"})
        self.assertEqual({"type": "disabled"}, captured[-1]["thinking"])

    def test_provider_can_load_runtime_configuration_after_app_import(self):
        current_config = [None]
        transport = httpx.MockTransport(lambda _request: success_response())
        provider = OpenAICompatibleLLMProvider(
            client=httpx.Client(transport=transport, follow_redirects=False, trust_env=False),
            config_getter=lambda: current_config[0],
            quota_service=_FakeQuotaService(),
        )

        self.assertFalse(provider.is_enabled())
        self.assertIsNone(provider._capacity)
        current_config[0] = llm_config(max_concurrency=1)
        self.assertTrue(provider.is_enabled())
        self.assertEqual(
            '{"answer":"ok","citations":[{"assetId":1}]}',
            provider.complete_json(system_prompt="x", user_payload={}),
        )
        self.assertIsNotNone(provider._capacity)

    def test_disabled_or_unconfigured_provider_fails_closed_and_status_has_no_secret(self):
        disabled = self._provider(lambda _request: self.fail("must not send"), config=llm_config(enabled=False))
        self.assertFalse(disabled.is_enabled())
        with self.assertRaises(LLMProviderError) as raised:
            disabled.complete_json(system_prompt="x", user_payload={})
        self.assertEqual("ai_disabled", raised.exception.reason_code)

        unconfigured = OpenAICompatibleLLMProvider(config_getter=lambda: None)
        self.assertFalse(unconfigured.is_enabled())
        with self.assertRaises(LLMProviderError) as raised:
            unconfigured.complete_json(system_prompt="x", user_payload={})
        self.assertEqual("llm_not_configured", raised.exception.reason_code)

    def test_each_standalone_provider_call_is_a_separate_question(self):
        quota = _FakeQuotaService()
        provider = self._provider(lambda _request: success_response(), quota_service=quota)

        provider.complete_json(system_prompt="first", user_payload={})
        provider.complete_json(system_prompt="second", user_payload={})

        self.assertEqual(2, quota.reservations)
        self.assertEqual([], quota.refunds)

    def test_multiple_provider_attempts_and_dispatched_failure_share_one_question_slot(self):
        quota = _FakeQuotaService()
        request_count = 0

        def handler(_request):
            nonlocal request_count
            request_count += 1
            if request_count == 1:
                return httpx.Response(503, text="provider unavailable")
            return success_response()

        provider = self._provider(handler, quota_service=quota)
        with daily_llm_quota_question_scope():
            with self.assertRaises(LLMProviderError):
                provider.complete_json(system_prompt="planning", user_payload={})
            provider.complete_json(system_prompt="answer", user_payload={})

        self.assertEqual(2, request_count)
        self.assertEqual(1, quota.reservations)
        self.assertEqual([], quota.refunds)

    def test_quota_denial_is_not_retried_within_the_same_question(self):
        quota = _FakeQuotaService(exceeded=True)
        provider = self._provider(
            lambda _request: self.fail("quota-denied request must not leave DAP"),
            quota_service=quota,
        )
        with daily_llm_quota_question_scope():
            for prompt in ("planning", "answer"):
                with self.assertRaises(LLMProviderError) as raised:
                    provider.complete_json(system_prompt=prompt, user_payload={})
                self.assertEqual("llm_daily_quota_exceeded", raised.exception.reason_code)

        self.assertEqual(1, quota.reservations)
        self.assertEqual([], quota.refunds)

    def test_daily_limit_denies_before_provider_http_request(self):
        quota = _FakeQuotaService(exceeded=True)
        provider = self._provider(
            lambda _request: self.fail("quota-denied request must not leave DAP"),
            quota_service=quota,
        )
        with self.assertRaises(LLMProviderError) as raised:
            provider.complete_json(system_prompt="x", user_payload={})
        self.assertEqual("llm_daily_quota_exceeded", raised.exception.reason_code)
        self.assertEqual(1, quota.reservations)
        self.assertEqual([], quota.refunds)

    def test_unavailable_quota_store_denies_before_provider_http_request(self):
        quota = _FakeQuotaService(unavailable=True)
        provider = self._provider(
            lambda _request: self.fail("unavailable quota storage must fail closed"),
            quota_service=quota,
        )
        with self.assertRaises(LLMProviderError) as raised:
            provider.complete_json(system_prompt="x", user_payload={})
        self.assertEqual("llm_quota_unavailable", raised.exception.reason_code)
        self.assertEqual(1, quota.reservations)
        self.assertEqual([], quota.refunds)

    def test_pre_dispatch_deadline_refunds_reservation_without_http_request(self):
        quota = _FakeQuotaService(on_reserve=lambda: time.sleep(0.05))
        provider = self._provider(
            lambda _request: self.fail("expired pre-dispatch request must not leave DAP"),
            config=llm_config(timeout_ms=20),
            quota_service=quota,
        )
        with self.assertRaises(LLMProviderError) as raised:
            provider.complete_json(system_prompt="x", user_payload={})
        self.assertEqual("llm_timeout", raised.exception.reason_code)
        self.assertEqual(1, quota.reservations)
        self.assertEqual(1, len(quota.refunds))

    def test_emergency_stop_during_reservation_refunds_without_http(self):
        with patch.dict(os.environ, {"AI_LLM_FORCE_DISABLED": "false"}):
            def stop():
                os.environ["AI_LLM_FORCE_DISABLED"] = "true"
            quota = _FakeQuotaService(on_reserve=stop)
            provider = self._provider(lambda _: self.fail("stopped call reached HTTP"), quota_service=quota)
            with self.assertRaises(LLMProviderError) as raised:
                provider.complete_json(system_prompt="fixture", user_payload={})
            self.assertEqual("ai_disabled", raised.exception.reason_code)
            self.assertEqual((1, 1), (quota.reservations, len(quota.refunds)))

    def test_sent_call_finishes_and_next_attempt_observes_stop(self):
        with patch.dict(os.environ, {"AI_LLM_FORCE_DISABLED": "false"}):
            def on_dispatch(_request):
                os.environ["AI_LLM_FORCE_DISABLED"] = "true"
                return success_response()
            quota = _FakeQuotaService()
            provider = self._provider(on_dispatch, quota_service=quota)
            self.assertTrue(provider.complete_json(system_prompt="fixture", user_payload={}))
            with self.assertRaises(LLMProviderError) as raised:
                provider.complete_json(system_prompt="fixture", user_payload={})
            self.assertEqual("ai_disabled", raised.exception.reason_code)
            self.assertEqual((1, 0), (quota.reservations, len(quota.refunds)))

    def test_pre_dispatch_cancellation_refunds_but_dispatched_failure_counts(self):
        cancellation = threading.Event()
        quota = _FakeQuotaService(on_reserve=cancellation.set)
        provider = self._provider(
            lambda _request: self.fail("cancelled pre-dispatch request must not leave DAP"),
            quota_service=quota,
        )
        with self.assertRaises(LLMProviderError) as raised:
            provider.complete_json(system_prompt="x", user_payload={}, cancel_event=cancellation)
        self.assertEqual("cancelled", raised.exception.reason_code)
        self.assertEqual(1, len(quota.refunds))

        dispatched_quota = _FakeQuotaService()
        failed = self._provider(
            lambda _request: httpx.Response(503, text="provider unavailable"),
            quota_service=dispatched_quota,
        )
        with self.assertRaises(LLMProviderError):
            failed.complete_json(system_prompt="x", user_payload={})
        self.assertEqual(1, dispatched_quota.reservations)
        self.assertEqual([], dispatched_quota.refunds)

    def test_timeout_status_redirect_and_invalid_json_are_sanitized(self):
        cases = [
            (lambda _request: (_ for _ in ()).throw(httpx.ReadTimeout("private endpoint/key")), "llm_timeout"),
            (lambda _request: httpx.Response(504, text="private response"), "llm_timeout"),
            (lambda _request: httpx.Response(429), "llm_busy"),
            (lambda _request: httpx.Response(503, text="private response"), "llm_unavailable"),
            (lambda _request: httpx.Response(302, headers={"Location": "https://elsewhere.invalid"}), "llm_unavailable"),
            (lambda _request: httpx.Response(200, content=b"not json"), "invalid_model_output"),
            (lambda _request: httpx.Response(200, json={"choices": []}), "invalid_model_output"),
        ]
        for handler, reason in cases:
            with self.subTest(reason=reason):
                provider = self._provider(handler)
                with self.assertRaises(LLMProviderError) as raised:
                    provider.complete_json(system_prompt="x", user_payload={})
                self.assertEqual(reason, raised.exception.reason_code)
                self.assertNotIn("private endpoint/key", str(raised.exception))
                self.assertNotIn("test-provider-key", str(raised.exception))

    def test_response_body_is_bounded(self):
        provider = self._provider(lambda _request: httpx.Response(200, content=b"x" * (MAX_LLM_RESPONSE_BYTES + 1)))
        with self.assertRaises(LLMProviderError) as raised:
            provider.complete_json(system_prompt="x", user_payload={})
        self.assertEqual("invalid_model_output", raised.exception.reason_code)

    def test_overall_deadline_stops_slow_drip_and_releases_concurrency_slot(self):
        calls = []

        def handler(_request):
            calls.append(None)
            if len(calls) == 1:
                return httpx.Response(200, stream=SlowDripBody())
            return success_response()

        provider = self._provider(
            handler,
            config=llm_config(max_concurrency=1, timeout_ms=150),
        )
        started = time.monotonic()
        with self.assertRaises(LLMProviderError) as raised:
            provider.complete_json(system_prompt="x", user_payload={})
        elapsed = time.monotonic() - started

        self.assertEqual("llm_timeout", raised.exception.reason_code)
        self.assertGreaterEqual(elapsed, 0.15)
        self.assertLess(elapsed, 0.35)
        self.assertEqual(
            '{"answer":"ok","citations":[{"assetId":1}]}',
            provider.complete_json(system_prompt="x", user_payload={}),
            "timed-out requests must release their provider concurrency slot",
        )

    def test_deadline_closes_a_stalled_response_at_the_overall_limit(self):
        body = SlowDripBody(interval=0.5)
        provider = self._provider(
            lambda _request: httpx.Response(200, stream=body),
            config=llm_config(timeout_ms=150),
        )
        started = time.monotonic()

        with self.assertRaises(LLMProviderError) as raised:
            provider.complete_json(system_prompt="x", user_payload={})

        self.assertEqual("llm_timeout", raised.exception.reason_code)
        self.assertTrue(body.closed.is_set())
        self.assertLess(time.monotonic() - started, 0.35)

    def test_cancellation_closes_active_response_and_releases_concurrency_slot(self):
        body = SlowDripBody(interval=0.5)
        calls = []

        def handler(_request):
            calls.append(None)
            return httpx.Response(200, stream=body) if len(calls) == 1 else success_response()

        quota = _FakeQuotaService()
        provider = self._provider(
            handler,
            config=llm_config(max_concurrency=1, timeout_ms=1000),
            quota_service=quota,
        )
        cancel_event = threading.Event()
        errors = []

        def ask():
            try:
                provider.complete_json(
                    system_prompt="x", user_payload={}, cancel_event=cancel_event
                )
            except LLMProviderError as error:
                errors.append(error.reason_code)

        thread = threading.Thread(target=ask)
        thread.start()
        self.assertTrue(body.started.wait(1), "the provider should be reading the active response")
        cancel_event.set()
        thread.join(1)

        self.assertFalse(thread.is_alive())
        self.assertEqual(["cancelled"], errors)
        self.assertTrue(body.closed.is_set())
        self.assertEqual(1, quota.reservations)
        self.assertEqual([], quota.refunds, "a dispatched cancellation counts as one question")
        self.assertEqual(
            '{"answer":"ok","citations":[{"assetId":1}]}',
            provider.complete_json(system_prompt="x", user_payload={}),
            "a cancelled request must release its provider capacity slot",
        )

    def test_concurrency_limit_rejects_excess_requests_without_waiting(self):
        entered = threading.Event()
        release = threading.Event()
        first_errors = []

        def handler(_request):
            entered.set()
            release.wait(2)
            return success_response()

        provider = self._provider(handler, config=llm_config(max_concurrency=1))

        def first_call():
            try:
                provider.complete_json(system_prompt="x", user_payload={})
            except Exception as error:  # pragma: no cover - assertion reports thread exception
                first_errors.append(error)

        thread = threading.Thread(target=first_call)
        thread.start()
        self.assertTrue(entered.wait(1), "first request should hold the provider slot")
        with self.assertRaises(LLMProviderError) as raised:
            provider.complete_json(system_prompt="x", user_payload={})
        self.assertEqual("llm_busy", raised.exception.reason_code)
        release.set()
        thread.join(2)
        self.assertFalse(thread.is_alive())
        self.assertEqual([], first_errors)

    def test_production_defaults_are_bounded_and_explicit_environment_values_win(self):
        base_env = {
            "AI_ASK_ENABLED": "true",
            "AI_LLM_BASE_URL": "https://llm.example.invalid/v1",
            "AI_LLM_MODEL": "deepseek-flash",
            "AI_LLM_API_KEY": "deployment-secret-value",
        }
        with patch.dict("os.environ", base_env, clear=True):
            defaults = get_ai_llm_config()
            self.assertIsNotNone(defaults)
            self.assertEqual(30000, defaults.timeout_ms)
            self.assertEqual(3072, defaults.max_tokens)
            self.assertEqual(2, defaults.max_concurrency)
            self.assertFalse(defaults.disable_thinking)
            self.assertEqual(2, get_ai_ask_max_concurrency())
            self.assertEqual(4, get_ai_ask_max_queue())
            self.assertEqual(5000, get_ai_ask_queue_wait_ms())

        with patch.dict("os.environ", {
            **base_env,
            "AI_LLM_TIMEOUT_MS": "12000",
            "AI_LLM_MAX_TOKENS": "1024",
            "AI_LLM_MAX_CONCURRENCY": "3",
            "AI_LLM_DISABLE_THINKING": "true",
            "AI_ASK_MAX_CONCURRENCY": "4",
            "AI_ASK_MAX_QUEUE": "8",
            "AI_ASK_QUEUE_WAIT_MS": "2500",
        }, clear=True):
            configured = get_ai_llm_config()
            self.assertIsNotNone(configured)
            self.assertEqual(12000, configured.timeout_ms)
            self.assertEqual(1024, configured.max_tokens)
            self.assertEqual(3, configured.max_concurrency)
            self.assertTrue(configured.disable_thinking)
            self.assertEqual(4, get_ai_ask_max_concurrency())
            self.assertEqual(8, get_ai_ask_max_queue())
            self.assertEqual(2500, get_ai_ask_queue_wait_ms())

    def test_environment_configuration_is_server_only_bounded_and_https_except_loopback(self):
        base_env = {
            "AI_ASK_ENABLED": "true",
            "AI_LLM_BASE_URL": "https://llm.example.invalid/v1/",
            "AI_LLM_MODEL": "deepseek-flash",
            "AI_LLM_API_KEY": "deployment-secret-value",
        }
        with patch.dict("os.environ", base_env, clear=True):
            config = get_ai_llm_config()
        self.assertIsNotNone(config)
        self.assertTrue(config.enabled)
        self.assertTrue(config.configured)
        self.assertEqual("https://llm.example.invalid/v1", config.base_url)
        self.assertEqual(30000, config.timeout_ms)
        self.assertEqual(3072, config.max_tokens)
        self.assertEqual(2, config.max_concurrency)
        self.assertFalse(config.disable_thinking)

        for invalid in (
            "http://remote.example.invalid",
            "https://user:pass" + "@" + "llm.example.invalid",
            "https://llm.example.invalid/v1?token=secret",
            "https://llm.example.invalid/../other",
        ):
            with self.subTest(invalid=invalid), patch.dict("os.environ", {**base_env, "AI_LLM_BASE_URL": invalid}, clear=True):
                self.assertIsNone(get_ai_llm_config())

        with patch.dict("os.environ", {**base_env, "AI_LLM_BASE_URL": "http://127.0.0.1:8080/v1"}, clear=True):
            self.assertEqual("http://127.0.0.1:8080/v1", get_ai_llm_config().base_url)
        with patch.dict("os.environ", {**base_env, "AI_LLM_TIMEOUT_MS": "60001"}, clear=True):
            self.assertIsNone(get_ai_llm_config())
        with patch.dict("os.environ", {**base_env, "AI_ASK_ENABLED": "false"}, clear=True):
            self.assertFalse(get_ai_llm_config().enabled)


if __name__ == "__main__":
    unittest.main()
