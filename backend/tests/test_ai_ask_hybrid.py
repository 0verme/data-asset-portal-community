"""Former Hybrid deployments must select exactly one provider per question. These executor tests use an explicit contract double."""

import json
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import Mock, patch

import httpx
from fastapi.testclient import TestClient

from backend.app.application.identity import Identity
from backend.app.authorization.core import AuthorizationService, AuthorizationSubject
from backend.app.contracts.ai_ask import AiAskRequest
from backend.app.contracts.rag_search import RagRecommendation
from backend.app.fastapi_app import create_fastapi_app
from backend.app.services.ai_ask_execution_service import AIAskExecutionService
from backend.app.services.ai_ask_service import AIAskCancelled, AIAskService
from backend.app.services.rag_index_verification import IndexDecision
from backend.app.services.rag_search_http_client import RagSearchHttpClient
from backend.app.services.rag_search_service import RagSearchService
from backend.app.services.retrieval_provider import ModeAwareRetrievalProvider
from backend.tests.test_ai_ask_execution_service import (
    FIELD_7, TABLE_7, StubAssetsService, StubLLMProvider, StubRagService, search_response,
)

GATE = "backend.app.services.retrieval_provider.external_index_decision"
VERIFIED = IndexDecision(None, generation="fixture", recheck=lambda: None)
CONFIG = {"enabled": True, "retrievalMode": "external", "requireIndexProof": True, "serviceUrl": "https://rag.example.invalid"}
QUESTION = "AUTHORITATIVE_FIELD_11"


class HybridMigrationTests(unittest.TestCase):
    def setUp(self):
        self.assets = StubAssetsService()
        self.local = StubRagService({QUESTION: search_response(QUESTION, [FIELD_7])})
        self.local.load_candidate_catalog = Mock(side_effect=lambda ids, fields, **kw:
                                                self.assets.get_rag_candidate_catalog(ids, fields))
        self.external = StubRagService()
        self.config = Mock(return_value=CONFIG.copy())
        self.llm = StubLLMProvider()
        self.events = []

    def services(self):
        retrieval = ModeAwareRetrievalProvider(self.local, self.external, self.config)
        base = AIAskService(retrieval, self.llm, self.assets)
        return base, AIAskExecutionService(base, self.assets)

    def ask(self, query=QUESTION, **kwargs):
        _, executor = self.services()
        return executor.ask(AiAskRequest(query=query), profile="strict", request_id="0123456789abcdef",
                            event_callback=lambda event, payload: self.events.append((event, payload)), **kwargs)

    def test_json_mode_provider_maps_authoritative_identity_in_each_mode(self):
        from backend.app.services.ai_llm_provider import OpenAICompatibleLLMProvider
        from backend.tests.test_ai_llm_provider import _FakeQuotaService, llm_config, success_response

        def completion(request):
            body = json.loads(request.content)
            system, user = body["messages"]
            self.assertEqual({"type": "json_object"}, body["response_format"])
            self.assertIn("json", system["content"].lower())
            key = json.loads(user["content"])["candidates"][0]["candidateKey"]
            return success_response(json.dumps({"questionType": "asset_location",
                                                "claims": [{"candidateKey": key, "relevance": "direct"}]}))

        self.llm = OpenAICompatibleLLMProvider(client=httpx.Client(transport=httpx.MockTransport(completion)),
                                               config_getter=llm_config, quota_service=_FakeQuotaService())
        self.addCleanup(self.llm.close)
        self.external.responses.update(self.local.responses)
        with patch(GATE, return_value=VERIFIED):
            for mode in ("local", "external", "hybrid"):
                with self.subTest(mode=mode):
                    self.config.return_value = {**CONFIG, "retrievalMode": mode}
                    result = self.ask()
                    self.assertEqual("answered", result.status)
                    self.assertEqual([(7, 11)], [(c.asset_id, c.field_id) for c in result.citations])

    def test_unverified_index_blocks_http_even_for_configured_ready_service(self):
        http = Mock()
        http.diagnostics.return_value = {"status": "ready", "ready": True}
        self.external = RagSearchService(self.assets, self.config, lambda: "fixture", http_client=http)
        self.assertTrue(self.external.diagnostics(CONFIG)["ready"])
        for mode in ("local", "hybrid"):
            with self.subTest(mode=mode):
                self.config.return_value = {**CONFIG, "retrievalMode": mode, "enabled": mode != "hybrid"}
                response = self.ask()
                self.assertEqual("answered", response.status)
                self.assertEqual("dap_catalog", response.citations[0].source)
                http.search.assert_not_called()
        self.assertFalse(any(p["step_id"] == "external-gate" for _, p in self.events))
        http.index_status.assert_not_called()
        self.config.return_value = CONFIG
        self.assertEqual("retrieval_unavailable", self.ask().status)
        self.assertEqual(2, len(self.local.calls))
        http.search.assert_not_called()
        gate = next(payload["data"] for _, payload in self.events if payload["step_id"] == "external-gate")
        self.assertEqual(("index_source_unverified", 0), (gate["errorCode"], gate["requestCount"]))

    def test_verified_contract_double_uses_pinned_http_config_and_authoritative_field(self):
        requests = []
        hit = {"entityType": "field", "assetId": 7, "fieldId": 11, "name": "remote label",
               "retrievalChannels": ["untrusted-channel"], "score": 1, "evidence": []}

        def service(request):
            requests.append(request)
            return httpx.Response(200, json={
                "status": "ok", "indexGeneration": "fixture",
                "retrieval": {"requestedMode": "auto", "effectiveMode": "vector",
                              "channelsUsed": ["untrusted-channel"]},
                "results": [hit, hit, {**hit, "assetId": 8}],
            })
        client = RagSearchHttpClient(client=httpx.Client(transport=httpx.MockTransport(service)))
        self.addCleanup(client.close)
        stale_config = Mock(side_effect=AssertionError("provider re-read the deployment config"))
        self.external = RagSearchService(self.assets, stale_config, lambda: "fixture", http_client=client)
        self.local.responses.clear()
        with patch(GATE, return_value=VERIFIED):
            result = self.ask()
        self.assertEqual("partial_answer", result.status)
        self.assertEqual([(7, 11)], [(c.asset_id, c.field_id) for c in result.citations])
        self.assertEqual("AUTHORITATIVE_FIELD_11", result.candidates[0].field_name)
        stale_config.assert_not_called()
        self.assertEqual(1, len(requests))
        self.assertEqual("https://rag.example.invalid/api/v1/search", str(requests[0].url))
        self.assertEqual({"query": QUESTION, "topK": 5}, json.loads(requests[0].content))
        report = next(p["data"] for event, p in self.events if event == "step_complete"
                      and p["step_id"].startswith("search-") and p["data"]["providerBranch"] == "external")
        self.assertEqual((3, 2, 1), (report["resultCount"], report["deduplicatedCount"], report["verifiedCount"]))
        self.assertEqual("vector", report["effectiveMode"])
        self.assertNotIn("untrusted-channel", str(self.events))
        self.assertNotIn("remote label", str(self.events))

    def test_all_transports_freeze_authenticated_subject_and_recheck_authority(self):
        self.external.responses.update(self.local.responses)
        base, executor = self.services()
        client = TestClient(create_fastapi_app(
            identity_resolver=lambda _: Identity(role="admin", user="fixture-admin"),
            authorization_service_instance=AuthorizationService(),
            ai_ask_service_instance=base, ai_ask_execution_service_instance=executor,
        ))
        with patch(GATE, return_value=VERIFIED) as proof:
            for suffix in ("", "/progress", "/stream"):
                with self.subTest(suffix=suffix):
                    r = client.post("/api/ai/ask" + suffix, json={"query": QUESTION})
                    self.assertEqual(200, r.status_code)
                    if suffix:
                        frames = [(chunk.splitlines()[0], json.loads(chunk.splitlines()[1][6:]))
                                  for chunk in r.text.strip().split("\n\n") if chunk.startswith("event:")]
                        if suffix == "/progress":
                            self.assertEqual("event: result", frames[-1][0])
                            result = frames[-1][1]
                        else:
                            self.assertEqual("event: done", frames[-1][0])
                            result = next(data["data"]["response"] for event, data in frames if event == "event: answer")
                    else:
                        result = r.json()
                    self.assertEqual("answered", result["status"])
                    self.assertEqual("dap_catalog", result["citations"][0]["source"])
                    self.assertEqual("AUTHORITATIVE_TABLE_7", result["candidates"][0]["tableName"])
                    self.assertEqual(("internal", AuthorizationSubject("fixture-admin", "admin")),
                                     proof.call_args.args[2:4])
        self.assertEqual(3, self.config.call_count)
        self.assertEqual(3, len(self.external.calls))
        self.assertEqual(3, self.local.load_candidate_catalog.call_count)

    def test_mismatched_or_unavailable_proof_never_submits_external_query(self):
        for decision in (IndexDecision("scope_policy_mismatch"), IndexDecision(None, generation="fixture"),
                         RuntimeError("private verifier error")):
            self.external = Mock(spec=RagSearchService)
            if isinstance(decision, Exception):
                self.external.verify_index.side_effect = decision
            else:
                self.external.verify_index.return_value = decision
            result = self.ask()
            self.assertEqual("retrieval_unavailable", result.status)
            self.assertFalse(result.citations or self.local.calls)
            self.external.recommend.assert_not_called()
            self.external.for_question.assert_not_called()
            self.assertNotIn("private verifier error", str(self.events))

    def test_direct_unscoped_lookup_cannot_bypass_the_pinned_question(self):
        provider = ModeAwareRetrievalProvider(self.local, self.external, self.config)
        result = provider.recommend(QUESTION, profile="strict")
        self.assertEqual("index_source_unverified", result.reason_code)
        self.assertFalse(self.local.calls or self.external.calls)

    def test_branch_diagnostics_keep_counts_and_remove_external_free_text(self):
        self.external.responses.update(self.local.responses)
        with patch(GATE, return_value=VERIFIED):
            result = self.ask()
        self.assertEqual("answered", result.status)
        completed = [p["data"] for event, p in self.events
                     if event == "step_complete" and p["step_id"].startswith("search-")]
        self.assertEqual({"external"}, {r["providerBranch"] for r in completed})
        self.assertEqual(1, len({r["searchId"] for r in completed}))
        for report in completed:
            self.assertEqual("external", report["dapMode"])
            self.assertEqual(1, report["physicalSearchCount"])
            self.assertGreaterEqual(report["durationMs"], 0)
            self.assertEqual(report["verifiedCount"], report["deduplicatedCount"])
            self.assertEqual([], report["hits"])
        self.assertNotIn("真实命中词", str(self.events))

    def test_budget_orders_original_first_bounds_parallelism_and_keeps_one_config(self):
        original = "查询 ORDER_1 和 FIELD_2"
        barrier = threading.Barrier(2)
        lock = threading.Lock()
        active = peak = 0
        observed = []

        def search(query, **kwargs):
            nonlocal active, peak
            with lock:
                active += 1
                peak = max(peak, active)
                observed.append((query, kwargs["profile"], kwargs["search_id"]))
            barrier.wait(timeout=2)
            with lock:
                active -= 1
            return search_response(query)
        self.local.recommend = search
        self.config.side_effect = [dict(CONFIG, retrievalMode="hybrid", enabled=False), AssertionError("configuration was read again")]
        with patch(GATE, return_value=VERIFIED):
            result = self.ask(original)
        self.assertEqual("insufficient_evidence", result.status)
        self.assertCountEqual(["ORDER_1", "FIELD_2"], [item[0] for item in observed])
        self.assertFalse(self.external.calls)
        self.assertEqual(2, len(observed))
        self.assertEqual(2, len({item[2] for item in observed}))
        self.assertEqual({"strict"}, {item[1] for item in observed})
        self.assertEqual(2, peak)
        self.assertEqual(1, self.config.call_count)

    def test_external_sends_one_raw_question_with_no_rewrite_or_search_retry(self):
        self.config.return_value = dict(CONFIG, requireIndexProof=False)
        original = "本题原始查询"
        result = self.ask(original)
        self.assertEqual("insufficient_evidence", result.status)
        self.assertEqual([original], [call[0] for call in self.external.calls])
        self.assertFalse(self.local.calls or self.llm.calls)

    def test_disabled_old_hybrid_uses_local_only_even_with_a_verified_remote(self):
        self.config.return_value = dict(CONFIG, retrievalMode="hybrid", enabled=False)
        with patch(GATE, return_value=VERIFIED) as gate:
            result = self.ask()
        self.assertEqual("answered", result.status)
        self.assertEqual([QUESTION], [call[0] for call in self.local.calls])
        gate.assert_not_called()
        self.assertFalse(self.external.calls)
        self.assertNotIn("真实命中词", str(self.events))
        self.assertNotIn('"dapMode": "hybrid"', json.dumps(self.events))

    def test_enabled_old_hybrid_stops_before_either_provider_when_index_is_unverified(self):
        self.config.return_value = {"enabled": True, "retrievalMode": "hybrid",
                                    "serviceUrl": CONFIG["serviceUrl"]}
        for reason in ("service_auth_not_configured", "scope_policy_mismatch", "index_coverage_incomplete",
                       "index_content_stale", "service_unavailable", "index_source_unverified"):
            with self.subTest(reason=reason), patch(GATE, return_value=IndexDecision(reason)) as gate:
                result = self.ask()
                self.assertEqual("retrieval_unavailable", result.status)
                self.assertFalse(result.citations or self.llm.calls or self.local.calls or self.external.calls)
                gate.assert_called_once()
                data = next(p["data"] for _, p in reversed(self.events) if p["step_id"] == "external-gate")
                self.assertEqual((reason, 0), (data["errorCode"], data["requestCount"]))

    def test_legacy_single_list_without_a_subject_cannot_bypass_proof(self):
        self.config.return_value = {"enabled": True, "retrievalMode": "hybrid",
                                    "serviceUrl": CONFIG["serviceUrl"]}
        remote = ModeAwareRetrievalProvider(self.local, self.external, self.config)
        response = remote.recommend(QUESTION, profile="strict")
        self.assertEqual("index_source_unverified", response.reason_code)
        self.assertFalse(self.local.calls or self.external.calls)

    def test_no_remote_followup_even_if_dispatch_is_delayed(self):
        original = "查询 ORDER_1 和 FIELD_2"
        scheduled = []

        class DelayedOriginal(ThreadPoolExecutor):
            def submit(self, fn, *args, **kwargs):
                scheduled.append(args[1])
                def delayed():
                    time.sleep(0.05)
                    return fn(*args, **kwargs)
                return super().submit(delayed)

        with patch(GATE, return_value=VERIFIED), patch(
            "backend.app.services.ai_ask_execution_service.ThreadPoolExecutor", DelayedOriginal
        ):
            result = self.ask(original)
        self.assertEqual([original], scheduled)
        self.assertEqual([original], [call[0] for call in self.external.calls])
        self.assertFalse(self.local.calls)
        self.assertEqual("insufficient_evidence", result.status)

    def test_migrated_external_waiter_does_not_dispatch_after_the_shared_deadline(self):
        seen = []

        def stalled(query, *, cancel_event, **kwargs):
            seen.append(query)
            while not cancel_event.is_set():
                time.sleep(0.005)
            return search_response(query, [TABLE_7])

        self.external.recommend = stalled
        with patch(GATE, return_value=VERIFIED), patch(
            "backend.app.services.ai_ask_execution_service._QUERY_ROUND_TIMEOUT_SECONDS", 0.1
        ):
            result = self.ask("本题原始查询")
        self.assertEqual(seen, ["本题原始查询"])
        self.assertFalse(self.local.calls)
        self.assertFalse(result.citations)

    def test_external_deadline_prevents_late_results_and_followups(self):
        self.config.return_value = dict(CONFIG, requireIndexProof=False)
        self.llm.plan["supplementalQuery"] = None
        observed = []

        def slow(query, *, cancel_event, execution_callback, **kwargs):
            observed.append(query)
            execution_callback("start", {"requestCount": 1})
            execution_callback("catalog_start", {"databaseCallCount": 1})
            while not cancel_event.is_set():
                time.sleep(0.005)
            execution_callback("catalog_complete", {"verifiedAssetCount": 99})
            return search_response(query, [TABLE_7])

        self.external.recommend = slow
        with patch("backend.app.services.ai_ask_execution_service._QUERY_ROUND_TIMEOUT_SECONDS", 0.1):
            result = self.ask("本题原始查询")
        self.assertEqual(["本题原始查询"], observed)
        self.assertFalse(result.citations)
        self.assertFalse(self.local.calls)
        catalog = [(event, p) for event, p in self.events if p["step_id"].startswith("catalog-")]
        self.assertEqual([event for event, _ in catalog], ["step_start", "step_error"])
        start, error = (p for _, p in catalog)
        self.assertEqual(start["step_id"], error["step_id"])
        self.assertEqual(error["data"]["errorCode"], "timeout")
        self.assertEqual(error["data"]["phase"], "database")
        for key in ("searchId", "round", "dapMode", "providerBranch"):
            self.assertEqual(error["data"][key], start["data"][key])
        self.assertNotIn("verifiedAssetCount", error["data"])
        self.assertEqual(self.events[-1][0], "answer")

    def test_unfinished_catalog_error_does_not_duplicate_an_existing_terminal_event(self):
        self.config.return_value = dict(CONFIG, requireIndexProof=False)
        for terminal in (None, "catalog_error", "catalog_complete"):
            with self.subTest(terminal=terminal):
                self.events.clear()

                def fail(query, *, execution_callback, **kwargs):
                    execution_callback("start", {"requestCount": 1})
                    execution_callback("catalog_start", {"databaseCallCount": 1})
                    if terminal:
                        execution_callback(terminal, {"durationMs": 1})
                    raise RuntimeError("synthetic provider diagnostic")

                self.external.recommend = fail
                result = self.ask()
                self.assertFalse(result.citations)
                catalog = [(event, p) for event, p in self.events if p["step_id"].startswith("catalog-")]
                expected = "step_complete" if terminal == "catalog_complete" else "step_error"
                self.assertEqual([event for event, _ in catalog], ["step_start", expected])
                self.assertNotIn("synthetic provider diagnostic", str(self.events))
                if terminal:
                    self.assertEqual(catalog[-1][1]["data"]["durationMs"], 1)

    def test_external_cancel_during_retrieval_never_dispatches_again(self):
        self.config.return_value = dict(CONFIG, requireIndexProof=False)
        caller = threading.Event()
        observed = []

        def cancel(query, *, execution_callback, **kwargs):
            observed.append(query)
            execution_callback("start", {"requestCount": 1})
            execution_callback("catalog_start", {"databaseCallCount": 1})
            time.sleep(0.02)
            caller.set()
            return search_response(query, [TABLE_7])

        self.external.recommend = cancel
        with self.assertRaises(AIAskCancelled):
            self.ask("本题原始查询", cancel_event=caller)
        self.assertEqual(["本题原始查询"], observed)
        self.assertFalse(any(event == "answer" for event, _ in self.events))
        self.assertEqual([event for event, p in self.events if p["step_id"].startswith("catalog-")], ["step_start"])

    def test_external_busy_is_not_retried_or_routed_to_local(self):
        self.config.return_value = dict(CONFIG, requireIndexProof=False)
        self.llm.plan.update(queries=[], supplementalQuery=None)
        self.external.responses[QUESTION] = search_response(QUESTION, status="unavailable", reason="busy")
        result = self.ask()
        self.assertEqual("retrieval_unavailable", result.status)
        self.assertEqual([QUESTION], [call[0] for call in self.external.calls])
        self.assertFalse(self.local.calls)
        self.assertFalse(result.citations)
        self.assertIn("busy", str(self.events))

    def test_legacy_supplement_cannot_trigger_more_searches(self):
        self.llm.plan = {"queryType": "natural_language", "keyConcepts": [], "queries": [],
                         "supplementalQuery": "补充查询"}
        with patch(GATE, return_value=VERIFIED):
            result = self.ask("查询字段")
        self.assertEqual("insufficient_evidence", result.status)
        self.assertEqual(["查询字段"], [call[0] for call in self.external.calls])
        self.assertFalse(self.local.calls)

    def test_unavailable_empty_and_one_sided_evidence(self):
        failure = search_response(QUESTION, status="unavailable", reason="timeout")
        hit = search_response(QUESTION, [FIELD_7])
        with patch(GATE, return_value=VERIFIED):
            for mode, local, external, expected in (
                ("external", failure, failure, "retrieval_unavailable"),
                ("external", failure, search_response(QUESTION), "insufficient_evidence"),
                ("external", hit, failure, "retrieval_unavailable"),
                ("external", failure, hit, "answered"),
                ("hybrid", failure, hit, "answered"),
                ("hybrid", hit, failure, "retrieval_unavailable"),
            ):
                with self.subTest(mode=mode, status=expected):
                    self.config.return_value = dict(CONFIG, retrievalMode=mode)
                    self.local.responses[QUESTION] = local
                    self.external.responses[QUESTION] = external
                    result = self.ask()
                    self.assertEqual(expected, result.status)
                    self.assertEqual(expected == "answered", bool(result.citations))
        self.assertEqual(2, len(self.llm.calls))

    def test_round_timeout_reaps_slow_branch_and_discards_late_evidence(self):
        stopped = threading.Event()

        def slow(query, *, cancel_event, execution_callback, **kwargs):
            execution_callback("start", {"requestCount": 1})
            execution_callback("catalog_start", {"databaseCallCount": 1})
            while not cancel_event.is_set():
                time.sleep(0.005)
            execution_callback("catalog_error", {"errorCode": "late-event"})
            execution_callback("complete", {"status": "available", "query": "late-event"})
            stopped.set()
            return search_response(query, [TABLE_7])
        self.external.recommend = slow
        with patch(GATE, return_value=VERIFIED), patch(
            "backend.app.services.ai_ask_execution_service._QUERY_ROUND_TIMEOUT_SECONDS", 0.1
        ):
            result = self.ask()
        self.assertEqual("retrieval_unavailable", result.status)
        self.assertTrue(stopped.is_set())
        self.assertNotIn("late-event", str(self.events))
        self.assertFalse(self.local.calls or result.citations)
        catalog = [(event, p) for event, p in self.events if p["step_id"].startswith("catalog-")]
        self.assertEqual([event for event, _ in catalog], ["step_start", "step_error"])
        self.assertEqual(catalog[-1][1]["data"]["providerBranch"], "external")
        self.assertEqual(catalog[-1][1]["data"]["errorCode"], "timeout")

    def test_local_cancellation_reaches_both_workers_and_next_request_is_independent(self):
        caller = threading.Event()
        self.config.return_value = dict(CONFIG, retrievalMode="hybrid", enabled=False)
        ready = threading.Barrier(2)
        stopped = []

        def until_cancelled(query, *, cancel_event, search_id, **kw):
            ready.wait(timeout=2)
            caller.set()
            self.assertTrue(cancel_event.is_set())
            stopped.append(search_id)
            return search_response(query, [FIELD_7])
        with patch.object(self.local, "recommend", until_cancelled):
            with self.assertRaises(AIAskCancelled):
                self.ask("查询 ORDER_1 和 FIELD_2", cancel_event=caller)
        self.assertEqual(2, len(stopped))
        self.assertFalse(self.external.calls)
        self.assertFalse(any(event == "answer" for event, _ in self.events))
        self.assertEqual("answered", self.ask().status)

    def test_exact_count_skips_configuration_proof_retrieval_and_llm(self):
        base, executor = self.services()
        with patch(GATE) as proof:
            for svc, args in ((base, {}), (executor, {"request_id": "count"})):
                response = svc.ask(AiAskRequest(query="共有多少张数据表？"), profile="strict", **args)
                self.assertEqual("metadata_count_answered", response.status)
            proof.assert_not_called()
        self.config.assert_not_called()
        self.assertFalse(self.llm.calls or self.local.calls or self.external.calls)

    def test_wrong_parent_and_hidden_catalog_entries_cannot_be_cited(self):
        self.config.return_value = dict(CONFIG, retrievalMode="hybrid", enabled=False)
        for details in ([], [{"assetId": 7, "name": "fixture", "fields": [
            {"assetId": 8, "fieldId": 11, "name": "other_parent"}]}]):
            self.local.load_candidate_catalog.side_effect = None
            self.local.load_candidate_catalog.return_value = details
            result = self.ask()
            self.assertEqual("retrieval_unavailable", result.status)
            self.assertFalse(result.citations)
        self.assertFalse(self.llm.calls)
        result = self.services()[0].ask(AiAskRequest(query=QUESTION), profile="disabled")
        self.assertEqual("retrieval_unavailable", result.status)
        self.assertEqual(2, len(self.local.calls))

    def test_repetition_cannot_move_a_later_hit_ahead_of_the_first(self):
        rows = AIAskExecutionService._candidate_batch([
            ("user", search_response("user", [TABLE_7, FIELD_7]), None),
            ("other", search_response("other", [FIELD_7, FIELD_7]), None),
        ])
        self.assertEqual([TABLE_7, FIELD_7], rows)

    def test_repeated_hits_do_not_vote_and_type_reservations_keep_input_order(self):
        typed = [RagRecommendation(assetId="shared", name="shared", assetType=t, retrievalSource="local")
                 for t in ("indicator", "report", "api")]
        tables = [TABLE_7.model_copy(update={"asset_id": i}) for i in range(1, 21)]
        merged = AIAskExecutionService._candidate_batch([
            ("q", search_response("q", [TABLE_7, TABLE_7, FIELD_7, *typed]), {"searchId": "L"}),
            ("q", search_response("q", tables), {"searchId": "E"}),
            ("q2", search_response("q2", tables), {"searchId": "E2"}),
        ], preserve_types=True)
        self.assertEqual(20, len(merged))
        self.assertEqual({"table", "field", "indicator", "report", "api"},
                         {r.asset_type for r in merged})
        self.assertEqual([TABLE_7, FIELD_7, *typed], merged[:5])
        self.assertEqual(1, merged.count(TABLE_7))
        tail = AIAskExecutionService._candidate_batch([
            ("tables", search_response("tables", tables), None),
            ("more", search_response("more", [FIELD_7, *typed]), None),
        ], preserve_types=True)
        self.assertEqual([*tables[:16], FIELD_7, *typed], tail)
