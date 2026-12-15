"""Exercise the serialized Chat Completions contract through all DAP Ask transports."""
import json
import unittest

import httpx
from fastapi.testclient import TestClient

from backend.app.contracts.ai_ask import AiGeneratedAnswer
from backend.app.fastapi_app import create_fastapi_app
from backend.app.services.ai_ask_execution_service import AIAskExecutionService
from backend.app.services.ai_ask_service import AIAskService, assets_service, local_retrieval_provider, report_service
from backend.app.services.ai_llm_provider import OpenAICompatibleLLMProvider
from backend.app.services.retrieval_provider import ModeAwareRetrievalProvider
from backend.tests.test_ai_llm_provider import _FakeQuotaService, llm_config, success_response
from scripts.retail_eval.answer_replay import DUAL
from scripts.retail_eval.fixtures import sqlite_catalog
from scripts.retail_eval.scoring import parse_sse


class JsonModeTests(unittest.TestCase):
    def test_wire_contract_and_authoritative_citations(self):
        calls = []

        def deepseek(request):
            body = json.loads(request.content)
            self.assertEqual({"type": "json_object"}, body["response_format"])
            self.assertEqual(256, body["max_tokens"])
            system, user = body["messages"]
            payload = json.loads(user["content"])
            stage = ("repair" if "selectionError" in payload else
                     "selection" if "candidates" in payload else "planning")
            calls.append(stage)
            if not any("json" in msg["content"].lower() for msg in (system, user)):
                return httpx.Response(400, json={"error": {"message":
                    "Prompt must contain the word 'json' to use 'response_format' of type 'json_object'."}})
            # The serialized example must itself pass the production parser.
            example = system["content"].splitlines()[-1]
            if stage == "planning":
                AIAskExecutionService._parse_plan(example, payload["query"])
                plan = {"queryType": "complex", "queries": [payload["query"]],
                        "keyConcepts": [], "supplementalQuery": None}
                return success_response(json.dumps(plan))
            AiGeneratedAnswer.model_validate_json(example)
            keys = ["unknown"] if stage == "selection" else payload["requiredKeys"]
            if stage == "repair":
                self.assertEqual("unknown_candidate_key", payload["selectionError"])
            return success_response(json.dumps({"questionType": "field_explanation", "claims": [
                {"candidateKey": key, "relevance": "direct"} for key in keys]}))

        quota = _FakeQuotaService()
        provider = OpenAICompatibleLLMProvider(client=httpx.Client(transport=httpx.MockTransport(deepseek)),
                                               config_getter=llm_config, quota_service=quota)
        self.addCleanup(provider.close)
        with sqlite_catalog():
            mode = ModeAwareRetrievalProvider(local_retrieval_provider, None, lambda: {"retrievalMode": "local"})
            base = AIAskService(mode, provider, assets_service, report_service)
            with TestClient(create_fastapi_app(ai_ask_service_instance=base)) as client:
                for suffix, query, expected in (
                    ("", "sales_amount", {(13, 109), (19, 156), (22, 179)}),
                    ("/progress", "Compare sales_amount and gross_sales_amount in DWS_TRADE_SALES_STAT_1D", {(22, 179), (22, 180)}),
                    ("/stream", DUAL, {(22, 179), (22, 180)}),
                ):
                    with self.subTest(suffix=suffix):
                        calls.clear()
                        result = client.post("/api/ai/ask" + suffix, json={"query": query})
                        self.assertEqual(200, result.status_code)
                        if suffix == "/stream":
                            frames = list(parse_sse(result.content))
                            self.assertEqual(["answer", "done"], [name for name, _ in frames[-2:]])
                            answer = frames[-2][1]["data"]["response"]
                        elif suffix:
                            answer = json.loads(result.text.strip().splitlines()[-1].removeprefix("data: "))
                        else:
                            answer = result.json()
                        self.assertEqual("answered", answer["status"], calls)
                        self.assertEqual(expected, {(c["assetId"], c["fieldId"]) for c in answer["citations"]})
                        self.assertEqual((["planning"] if suffix else []) + ["selection", "repair"], calls)
        self.assertEqual(3, quota.reservations)

    def test_missing_role_repair_counts_only_required_keys_and_still_checks_identity(self):
        from backend.app.contracts.ai_ask import AiAskCandidate
        from backend.app.services.ai_llm_daily_quota import daily_llm_quota_question_scope
        from backend.app.services.answer_evidence import AnswerScope, select_evidence

        table = AiAskCandidate(assetId=7, assetType="table", tableName="PRIVATE_TABLE", matchReason="fixture")
        other = table.model_copy(update={"asset_id": 9, "table_name": "OTHER_TABLE"})
        field = AiAskCandidate(assetId=7, fieldId=3, assetType="field", fieldName="sample",
                               tableName="PRIVATE_TABLE", matchReason="fixture")
        candidates = [table, other, field]
        missing = "missing_required_role"
        for required, first, second, reason, count, error in (
            ([table, field], ["e3"], ["e1", "e3"], missing, 2, None),
            ([table, field], ["e3"], ["e2", "e3"], missing, 2, "invalid_citation"),
            (candidates, ["e1", "e3"], ["e1", "e2", "e3"], missing, 3, None),
            ([table, field], ["unknown"], ["e1", "e3"], "unknown_candidate_key", None, None),
            ([table], ["e3"], ["e1"], missing, None, None),
        ):
            with self.subTest(first=first, second=second):
                messages = []

                def upstream(request):
                    messages.append(json.loads(request.content)["messages"])
                    keys = first if len(messages) == 1 else second
                    return success_response(json.dumps({"questionType": "general", "claims": [
                        {"candidateKey": key, "relevance": "direct"} for key in keys
                    ]}))

                quota = _FakeQuotaService()
                provider = OpenAICompatibleLLMProvider(client=httpx.Client(transport=httpx.MockTransport(upstream)),
                                                       config_getter=llm_config, quota_service=quota)
                self.addCleanup(provider.close)
                with daily_llm_quota_question_scope():
                    _, selected, actual_error = select_evidence(
                        provider, "private question", "all", AnswerScope("trace", candidates, required),
                    )
                self.assertEqual((len(messages), quota.reservations), (2, 1))
                initial, repair = messages
                self.assertNotIn("至少需要", initial[0]["content"])
                system = repair[0]["content"]
                for text in ("private question", "PRIVATE_TABLE", "unknown"):
                    self.assertNotIn(text, system)
                if count:
                    self.assertIn(f"至少需要 {count} 条", system)
                else:
                    self.assertNotIn("至少需要", system)
                self.assertEqual({**json.loads(initial[1]["content"]), "selectionError": reason},
                                 json.loads(repair[1]["content"]))
                self.assertEqual(error, actual_error)
                self.assertEqual([] if error else [(row, "direct") for row in required], selected)

    def test_response_diagnostics_and_bounded_repair(self):
        from backend.app.contracts.ai_ask import AiAskCandidate
        from backend.app.services.ai_llm_daily_quota import daily_llm_quota_question_scope
        from backend.app.services.ai_llm_provider import LLMProviderError
        from backend.app.services.answer_evidence import AnswerScope, select_evidence

        question = "private question"
        trace_id = "a" * 32
        candidate = AiAskCandidate(assetId=7, assetType="table", tableName="PRIVATE_TABLE", matchReason="fixture")
        scope = AnswerScope("location", [candidate], [candidate])
        for status, body, category, expected_calls in (
            (400, {"error": {"message": "messages must contain json for response_format json_object"}}, "json_mode_contract", 1),
            (400, {"error": {"message": "private invalid parameter"}}, "http_400", 1),
            (401, {}, "authentication_failed", 1),
            (429, {}, "rate_limited", 1),
            (504, {}, "llm_timeout", 1),
            (200, {"choices": [{"message": {"content": "   "}}]}, "empty_content", 2),
            (200, {"choices": [{"message": {"content": "{}"}, "finish_reason": "length"}]}, "json_truncated", 2),
            (200, {"choices": [{"message": {"content": "{"}}]}, "invalid_json", 2),
        ):
            with self.subTest(category=category):
                sent = []

                def upstream(request):
                    sent.append(json.loads(request.content))
                    return httpx.Response(status, json=body)

                quota = _FakeQuotaService()
                provider = OpenAICompatibleLLMProvider(client=httpx.Client(transport=httpx.MockTransport(upstream)),
                                                       config_getter=llm_config, quota_service=quota)
                self.addCleanup(provider.close)
                with self.assertLogs("backend.app.services", level="INFO") as logs, daily_llm_quota_question_scope():
                    if expected_calls == 1:
                        with self.assertRaises(LLMProviderError) as raised:
                            select_evidence(provider, question, "all", scope, request_id=trace_id)
                        self.assertEqual(category, raised.exception.category)
                    else:
                        _, selected, error = select_evidence(provider, question, "all", scope, request_id=trace_id)
                        self.assertEqual(([], "invalid_model_output"), (selected, error))
                log = "\n".join(logs.output)
                self.assertEqual(expected_calls, len(sent))
                self.assertEqual(1, quota.reservations)
                self.assertIn(f"stage=selection http={status} provider_attempt=1", log)
                self.assertIn(f"request_id={trace_id} model=deepseek-flash-test", log)
                if expected_calls == 2:
                    self.assertIn("final_failure_stage=repair category=repair_exhausted", log)
                    self.assertIn("stage=repair http=200 provider_attempt=2", log)
                    self.assertEqual(category, json.loads(sent[1]["messages"][1]["content"])["selectionError"])
                else:
                    self.assertIn(f"final_failure_stage=selection category={category}", log)
                for private in (question, "PRIVATE_TABLE", "private invalid parameter", "test-provider-key"):
                    self.assertNotIn(private, log)
