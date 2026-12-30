"""No traffic or real credentials: probes run against a local HTTPX mock."""

from __future__ import annotations

import json
import os
import unittest
from unittest.mock import Mock, patch

import httpx

from backend.app.services import ai_connection_test as probe
from backend.tests import test_ai_llm_daily_quota_api as quota_api


class ProbeTests(unittest.TestCase):
    def setUp(self):
        self.secret = "fixture-only"
        self.base = "https://models.example.invalid/v1"
        self.lookup = Mock(return_value=self.secret)
        self.chat = {"baseUrl": self.base, "model": "demo", "action": "test"}
        self.models = {"baseUrl": self.base, "action": "models"}
        self.rag = {"serviceUrl": "https://rag.example.invalid"}
        self.calls = []
        self.reply = Mock(side_effect=lambda _: httpx.Response(
            200, json={"choices": [{"message": {"content": self.secret}}]},
        ))
        self.quota = self.enterContext(patch.object(probe, "daily_llm_quota_service"))
        self.stop = self.enterContext(patch.object(probe, "ai_llm_force_disabled", return_value=False))
        client_type = httpx.Client

        def handle(request):
            self.calls.append(request)
            return self.reply(request)

        def connect(**kwargs):
            self.assertFalse(kwargs["trust_env"])
            self.assertFalse(kwargs["follow_redirects"])
            self.assertLessEqual(kwargs["timeout"], 10)
            return client_type(transport=httpx.MockTransport(handle), **kwargs)

        self.enterContext(patch.object(probe.httpx, "Client", side_effect=connect))

    def check_error(self, kind, payload, expected):
        with self.assertRaises(probe.ConnectionTestError) as failure:
            probe.test_connection(kind, payload, self.lookup)
        self.assertEqual(expected, failure.exception.code)
        self.assertEqual(422, failure.exception.status_code)
        self.assertNotIn(self.secret, str(failure.exception))
        self.assertNotIn(self.base, str(failure.exception))

    def test_chat_sends_no_catalog_or_user_input_and_returns_no_model_text(self):
        payload = dict(self.chat, disableThinking=True, credential=self.secret)
        result = probe.test_connection("llm", payload, self.lookup)
        self.lookup.assert_not_called()
        self.assertEqual({"ok", "latencyMs"}, set(result))
        self.assertIs(result["ok"], True)
        self.assertGreaterEqual(result["latencyMs"], 0)
        self.quota.reserve.assert_called_once()
        self.quota.refund.assert_not_called()
        request, = self.calls
        self.assertEqual("POST", request.method)
        self.assertEqual(self.base + "/chat/completions", str(request.url))
        self.assertEqual("Bearer " + self.secret, request.headers["Authorization"])
        self.assertEqual({
            "model": "demo", "messages": [{"role": "user", "content": "Reply OK."}],
            "max_tokens": 64, "thinking": {"type": "disabled"},
        }, json.loads(request.content))

    def test_models_use_only_bound_secret_and_drop_sensitive_or_invalid_entries(self):
        self.reply.side_effect = lambda _: httpx.Response(200, json={"data": [
            {"id": "a/b:small", "owned_by": self.secret}, {"id": "a/b:small"},
            {"id": "echo-" + self.secret}, {"id": "Bearer " + self.secret},
            {"id": "a" * 129}, {"id": "<markup>"}, None, 1, {"id": "other-1.0"},
        ]})
        result = probe.test_connection("llm", dict(self.models, baseUrl=self.base + "/"), self.lookup)
        self.assertEqual(["a/b:small", "other-1.0"], result["models"])
        self.assertNotIn(self.secret, json.dumps(result))
        self.lookup.assert_called_once_with("llm", self.base)
        request, = self.calls
        self.assertEqual("GET", request.method)
        self.assertEqual(self.base + "/models", str(request.url))
        self.assertEqual(b"", request.content)
        self.assertEqual("Bearer " + self.secret, request.headers["Authorization"])
        self.quota.reserve.assert_not_called()

    def test_absent_credentials_must_match_address_and_explicit_values_never_fall_back(self):
        self.lookup.return_value = ""
        self.check_error("llm", self.models, "CREDENTIAL_REQUIRED")
        self.lookup.assert_called_once_with("llm", self.base)
        self.lookup.reset_mock()
        self.lookup.return_value = self.secret
        for invalid in (None, "", "with space", "first\nsecond", 123, [], "a" * 4097):
            with self.subTest(value_type=type(invalid)):
                self.check_error("llm", dict(self.chat, credential=invalid),
                                 "INVALID_CREDENTIAL" if invalid else "CREDENTIAL_REQUIRED")
        self.lookup.assert_not_called()
        self.assertEqual([], self.calls)
        self.quota.reserve.assert_not_called()

    def test_invalid_drafts_stop_before_dispatch(self):
        for url in ("", "https://foo@bar", "http://outside.invalid", "https://host.invalid?x",
                    "https://example.invalid/#part", "https://bad:wrong", "https://x.invalid\\host",
                    "https://host.invalid/../v1", "https://x.invalid\nhidden", "https://host.invalid?"):
            with self.subTest(url=url):
                self.check_error("llm", dict(self.chat, baseUrl=url), "INVALID_ENDPOINT")
                self.check_error("rag", dict(serviceUrl=url), "INVALID_ENDPOINT")
        self.check_error("rag", dict(serviceUrl="https://rag.example.invalid/path"), "INVALID_ENDPOINT")
        self.lookup.assert_not_called()
        self.check_error("llm", dict(self.chat, action="save"), "INVALID_REQUEST")
        self.check_error("llm", dict(self.chat, disableThinking=1), "INVALID_REQUEST")
        self.check_error("llm", dict(self.chat, prompt="custom"), "INVALID_REQUEST")
        self.check_error("rag", dict(self.rag, enabled=True), "INVALID_REQUEST")
        self.check_error("other", {}, "INVALID_REQUEST")
        self.check_error("llm", [], "INVALID_REQUEST")
        self.check_error("llm", dict(self.chat, model=""), "MODEL_REQUIRED")
        self.check_error("llm", dict(self.chat, model="bad\nvalue"), "MODEL_REQUIRED")
        self.assertEqual([], self.calls)
        self.quota.reserve.assert_not_called()

    def test_status_mapping_never_returns_upstream_content_or_follows_redirect(self):
        for status, upstream, code in (
            (401, "", "AUTH_FAILED"), (403, "", "AUTH_FAILED"),
            (402, "", "QUOTA_EXCEEDED"), (400, "model_not_found", "MODEL_UNAVAILABLE"),
            (404, "", "MODEL_UNAVAILABLE"), (429, "insufficient_quota", "QUOTA_EXCEEDED"),
            (429, "", "RATE_LIMITED"), (503, "", "REMOTE_UNAVAILABLE"),
            (504, "", "CONNECTION_TIMEOUT"), (307, "", "INVALID_RESPONSE"),
            (200, "invalid_api_key", "AUTH_FAILED"),
        ):
            with self.subTest(status=status, code=code):
                self.calls.clear()
                self.reply.side_effect = lambda _: httpx.Response(
                    status, headers={"Location": "https://other.example.invalid"},
                    json={"error": {"code": upstream, "message": self.secret}},
                )
                self.check_error("llm", self.chat, code)
                self.assertEqual(1, len(self.calls))
        self.assertEqual(self.quota.reserve.call_count, self.reply.call_count)
        self.quota.refund.assert_not_called()

    def test_bad_response_and_transport_failures_are_bounded(self):
        for cause, expected in [
            (httpx.ReadTimeout(self.secret), "CONNECTION_TIMEOUT"),
            (httpx.ConnectError(self.secret), "CONNECTION_FAILED"),
        ]:
            self.reply.side_effect = cause
            self.check_error("llm", self.chat, expected)
        for data in (b"not json", b"[]", b'{"choices":[]}', b'{"choices":[{"message":{"content":"  "}}]}',
                     b"x" * (probe._MAX_BYTES + 1)):
            self.reply.side_effect = lambda _: httpx.Response(200, content=data)
            self.check_error("llm", self.chat, "INVALID_RESPONSE")
        self.reply.side_effect = lambda _: httpx.Response(404, text=self.secret)
        self.check_error("llm", self.models, "MODELS_UNAVAILABLE")

    def test_quota_and_emergency_controls_before_sending(self):
        self.stop.return_value = True
        self.check_error("llm", self.models, "FORCED_OFF")
        self.check_error("llm", self.chat, "FORCED_OFF")
        self.lookup.assert_not_called()
        self.quota.reserve.assert_not_called()
        self.stop.return_value = False
        self.quota.reserve.side_effect = probe.DailyLLMQuotaExceeded()
        self.check_error("llm", self.chat, "DAILY_QUOTA_EXCEEDED")
        self.quota.reserve.side_effect = probe.DailyLLMQuotaUnavailable()
        self.check_error("llm", self.chat, "DAILY_QUOTA_UNAVAILABLE")
        self.quota.reserve.side_effect = None
        self.stop.side_effect = [False, True]
        self.check_error("llm", self.chat, "FORCED_OFF")
        self.quota.refund.assert_called_once_with(self.quota.reserve.return_value)
        self.assertEqual([], self.calls)

    def test_concurrency_and_total_time_limits(self):
        with patch.object(probe, "_CAPACITY") as capacity:
            capacity.acquire.return_value = False
            self.check_error("llm", self.chat, "BUSY")
            capacity.release.assert_not_called()
        self.lookup.assert_not_called()
        with patch.object(probe, "time") as clock:
            clock.monotonic.side_effect = [0.0, 0.0, probe._TIMEOUT + 1]
            self.check_error("llm", self.models, "CONNECTION_TIMEOUT")

    def test_rag_uses_the_existing_authenticated_health_and_readiness_checks(self):
        self.reply.side_effect = lambda _: httpx.Response(200, json={"status": "ready", "info": self.secret})
        result = probe.test_connection("rag", dict(serviceUrl="http://127.0.0.1:8123/"), self.lookup)
        self.assertEqual({"ok", "latencyMs"}, set(result))
        self.lookup.assert_called_once_with("rag", "http://127.0.0.1:8123")
        self.assertEqual(["/healthz", "/readyz"], [r.url.path for r in self.calls])
        for r in self.calls:
            self.assertEqual("Bearer " + self.secret, r.headers["Authorization"])
        self.reply.side_effect = [httpx.Response(200), httpx.Response(503, text=self.secret)]
        self.check_error("rag", self.rag, "RAG_NOT_READY")
        self.reply.side_effect = lambda _: httpx.Response(403, text=self.secret)
        self.check_error("rag", self.rag, "AUTH_FAILED")
        self.reply.side_effect = lambda _: httpx.Response(400, content=b"[" * 10_000)
        self.check_error("rag", self.rag, "INVALID_RESPONSE")
        self.quota.reserve.assert_not_called()


class RouteTests(unittest.TestCase):
    llm = "/api/system/ai-llm-daily-quota"
    rag = "/api/system/rag-search-config"
    base = "https://models.example.invalid/v1"
    secret = "synthetic-connection-fixture"

    def setUp(self):
        self.f = quota_api.AiLlmDailyQuotaApiTests()
        self.addCleanup(self.f.doCleanups)
        self.f.setUp()
        self.enterContext(patch.dict(os.environ, {"APP_SECRET_KEY": "synthetic-probe-session"}))
        self.enterContext(patch.object(probe, "ai_llm_force_disabled", return_value=False))
        self.reader = self.enterContext(self.f._client({"system:param:read"}))
        self.admin = self.enterContext(self.f._client({"system:param:read", "system:param:write"}))
        self.requests = []
        client_type = httpx.Client

        def handle(request):
            self.requests.append(request)
            if request.url.path.endswith("/models"):
                return httpx.Response(200, json={"data": [{"id": "demo", "secret": self.secret}]})
            if request.url.path.endswith("/chat/completions"):
                return httpx.Response(200, json={"choices": [{"message": {"content": self.secret}}]})
            return httpx.Response(200, json={"status": "ready"})

        def connect(**kwargs):
            return client_type(transport=httpx.MockTransport(handle), **kwargs)

        self.enterContext(patch.object(probe.httpx, "Client", side_effect=connect))

    def state(self):
        return (
            self.f.connection.execute("SELECT * FROM dwp.p_code_item").fetchall(),
            self.f.connection.execute("SELECT * FROM dwp.p_ai_credential").fetchall(),
        )

    def usage(self):
        return self.f.connection.execute("SELECT used_count FROM dwp.p_ai_llm_daily_usage").fetchone()[0]

    def test_draft_probes_require_write_permission_and_leave_configuration_unchanged(self):
        before = self.state()
        for url, body in (
            (self.rag, {"serviceUrl": "https://rag.example.invalid"}),
            (self.llm, {"baseUrl": self.base, "action": "models"}),
            (self.llm, {"baseUrl": self.base, "action": "test", "model": "demo"}),
        ):
            with self.subTest(url=url, action=body.get("action")):
                payload = dict(body, credential=self.secret)
                count = len(self.requests)
                denied = self.reader.post(url + "/test", json=payload)
                self.assertEqual(403, denied.status_code)
                self.assertEqual(count, len(self.requests))
                self.assertNotIn(self.secret, denied.text)
                result = self.admin.post(url + "/test", json=payload)
                self.assertEqual(200, result.status_code)
                self.assertTrue(result.json()["data"]["ok"])
                self.assertNotIn(self.secret, result.text)
                self.assertEqual("no-store", result.headers["cache-control"])
                self.assertEqual(before, self.state())
                self.assertEqual(5 if body.get("action") == "test" else 4, self.usage())
        self.assertEqual(4, len(self.requests))
        logs = self.f.connection.execute(
            "SELECT result_status, request_params FROM dwp.p_operation_log WHERE operation_type='测试连接'"
        ).fetchall()
        self.assertEqual(["success"] * 3, [status for status, _ in logs])
        self.assertNotIn(self.secret, str(logs))
        self.assertNotIn(self.base, str(logs))

    def test_saved_key_works_only_at_its_registered_address(self):
        stored = self.admin.put(self.llm, json={"baseUrl": self.base, "credential": self.secret})
        self.assertEqual(200, stored.status_code)
        before = self.state()
        result = self.admin.post(self.llm + "/test", json={"baseUrl": self.base, "action": "models"})
        self.assertEqual(200, result.status_code)
        self.assertNotIn(self.secret, result.text)
        request, = self.requests
        self.assertEqual("Bearer " + self.secret, request.headers["authorization"])
        failed = self.admin.post(self.llm + "/test", json={
            "baseUrl": "https://other.example.invalid", "action": "models",
        })
        self.assertEqual(422, failed.status_code)
        self.assertEqual("CREDENTIAL_REQUIRED", failed.json()["code"])
        self.assertEqual("no-store", failed.headers["cache-control"])
        self.assertEqual(1, len(self.requests))
        self.assertNotIn(self.secret, failed.text)
        self.assertEqual(before, self.state())
        logs = self.f.connection.execute(
            "SELECT result_status, request_params FROM dwp.p_operation_log WHERE operation_type='测试连接' ORDER BY id"
        ).fetchall()
        self.assertEqual(["success", "failure"], [status for status, _ in logs])
        self.assertNotIn(self.secret, str(logs))
