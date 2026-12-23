from __future__ import annotations

import json
import threading
import unittest
from copy import deepcopy

from backend.app.contracts.ai_ask import AiAskRequest
from backend.app.contracts.rag_search import (
    RagRecommendation,
    RagRecommendationsResponse,
    RagRelatedTable,
)
from backend.app.services.ai_ask_execution_service import AIAskExecutionService
from backend.app.services.ai_ask_service import AIAskCancelled, AIAskService
from backend.app.services.ai_llm_provider import LLMProviderError


TABLE_7 = RagRecommendation(
    assetId=7,
    assetType="table",
    name="INDEX_TABLE_7",
    displayName="索引表 7",
    description="仅为 RAG 索引摘要",
)
FIELD_7 = RagRecommendation(
    assetId=7,
    fieldId=11,
    assetType="field",
    name="INDEX_FIELD_11",
    displayName="索引字段 11",
    description="索引摘要字段说明",
    relatedTable=RagRelatedTable(assetId=7, name="INDEX_TABLE_7"),
)
TABLE_8 = RagRecommendation(
    assetId=8,
    assetType="table",
    name="INDEX_TABLE_8",
    displayName="索引表 8",
    description="索引摘要",
)


def search_response(query: str, items=(), *, status="available", reason=None):
    return RagRecommendationsResponse(
        query=query,
        status=status,
        recommendations=list(items),
        count=len(items),
        reasonCode=reason,
    )


class StubLLMProvider:
    def __init__(self, *, plan=None, answer=None, planning_error=None, answer_error=None):
        self.plan = plan or {
            "queryType": "natural_language",
            "keyConcepts": ["合成概念", "合成字段"],
            "queries": ["合成概念字段", "字段含义"],
            "supplementalQuery": "目录字段说明",
        }
        self.answer = answer or {
            "questionType": "field_explanation",
            "claims": [{"candidateKey": "e1", "relevance": "direct"}],
        }
        self.planning_error = planning_error
        self.answer_error = answer_error
        self.calls = []

    def is_enabled(self):
        return True

    def complete_json(self, *, system_prompt, user_payload, cancel_event=None, **kwargs):
        self.calls.append((system_prompt, user_payload))
        if "检索查询规划器" in system_prompt:
            if self.planning_error:
                raise self.planning_error
            return json.dumps(self.plan, ensure_ascii=False)
        if self.answer_error:
            raise self.answer_error
        return json.dumps(self.answer, ensure_ascii=False)


class StubRagService:
    def __init__(self, responses=None):
        self.responses = responses or {}
        self.calls = []
        self.configured = True

    def is_configured(self):
        return self.configured

    def recommend(
        self,
        query,
        *,
        profile,
        top_k=None,
        cancel_event=None,
        search_id=None,
        execution_callback=None,
    ):
        self.calls.append((query, profile, top_k, search_id))
        if execution_callback is not None:
            execution_callback("start", {
                "searchId": search_id,
                "query": query,
                "startedAt": "2026-01-01T00:00:00.000Z",
                "retrievalMode": "auto",
                "requestCount": 1,
            })
        response = self.responses.get(query, search_response(query))
        if execution_callback is not None:
            hits = []
            for rank, recommendation in enumerate(response.recommendations, start=1):
                hits.append({
                    "rank": rank,
                    "assetId": recommendation.asset_id,
                    "fieldId": recommendation.field_id,
                    "entityType": recommendation.asset_type,
                    "name": recommendation.name,
                    "retrievalChannels": ["vector" if rank == 1 else "bm25"],
                    "matchedTerms": [f"真实命中词 {query}"],
                })
            execution_callback("complete", {
                "searchId": search_id,
                "query": query,
                "startedAt": "2026-01-01T00:00:00.000Z",
                "finishedAt": "2026-01-01T00:00:00.015Z",
                "durationMs": 15,
                "retrievalMode": "auto",
                "requestedMode": "auto",
                "effectiveMode": "hybrid",
                "channelsUsed": ["vector", "bm25"],
                "resultCount": response.count,
                "verifiedCount": response.count,
                "hits": hits,
                "status": response.status,
                "errorCode": response.reason_code,
                "requestCount": 1,
            })
        return response


class StubReportCountService:
    def __init__(self, value=4):
        self.value = value
        self.calls = 0

    def count_reports(self):
        self.calls += 1
        return self.value


class StubAssetsService:
    def __init__(self, *, missing_field=False, fail_ids=(), count_error=False):
        self.calls = []
        self.batch_calls = []
        self.count_calls = []
        self.fail_ids = set(fail_ids)
        self.count_error = count_error
        fields_7 = [{
            "assetId": 7,
            "fieldId": 11 if not missing_field else 999,
            "name": "AUTHORITATIVE_FIELD_11",
            "cn": "权威字段中文名",
            "description": "从 DAP 资产明细按稳定 ID 读取的字段说明。",
            "type": "DECIMAL(12,2)",
            "nullable": False,
            "pk": False,
            "part": False,
        }]
        self.details = {
            7: {
                "assetId": 7,
                "name": "AUTHORITATIVE_TABLE_7",
                "cn": "权威表中文名",
                "desc": "DAP 权威表说明",
                "domain": "合成主题域",
                "layer": "DWS",
                "fields": fields_7,
            },
            8: {
                "assetId": 8,
                "name": "AUTHORITATIVE_TABLE_8",
                "cn": "权威表 8",
                "desc": "DAP 权威说明",
                "domain": "合成主题域",
                "layer": "DWS",
                "fields": [],
            },
        }

    def get_asset_detail_by_id(self, asset_id):
        self.calls.append(asset_id)
        if asset_id in self.fail_ids or asset_id not in self.details:
            raise RuntimeError("private data source error")
        return self.details[asset_id]

    def get_rag_candidate_catalog(self, asset_ids, field_ids_by_asset=None):
        self.batch_calls.append((list(asset_ids), {
            asset_id: set(field_ids)
            for asset_id, field_ids in (field_ids_by_asset or {}).items()
        }))
        result = []
        for asset_id in asset_ids:
            if asset_id in self.fail_ids or asset_id not in self.details:
                continue
            detail = deepcopy(self.details[asset_id])
            allowed_fields = set((field_ids_by_asset or {}).get(asset_id, set()))
            detail["fields"] = [
                field for field in detail.get("fields", [])
                if field.get("fieldId") in allowed_fields
            ]
            result.append(detail)
        return result

    def get_asset_count_filter_catalog(self):
        return {
            "domains": [{"code": "SYNTH", "name": "合成主题域"}],
            "layers": [{"code": "MART", "name": "数据集市层"}],
        }

    def count_asset_tables(self, **filters):
        self.count_calls.append(filters)
        if self.count_error:
            raise RuntimeError("synthetic catalog count failure")
        return 73


class AIAskExecutionServiceTests(unittest.TestCase):
    def _service(self, *, plan=None, answer=None, planning_error=None, answer_error=None, responses=None, assets=None, reports=None):
        rag = StubRagService(responses)
        provider = StubLLMProvider(
            plan=plan, answer=answer, planning_error=planning_error, answer_error=answer_error
        )
        base = AIAskService(rag, provider, reports_service=reports)
        assets_service = assets or StubAssetsService()
        return AIAskExecutionService(base, assets_service), rag, provider, assets_service

    def test_natural_language_plan_runs_multiple_real_queries_fuses_duplicates_and_reads_by_id(self):
        plan = {
            "queryType": "natural_language",
            "keyConcepts": ["合成概念", "合成字段"],
            "queries": ["合成概念字段", "字段含义"],
            "supplementalQuery": "不得在首轮命中时执行",
        }
        responses = {
            "合成概念字段": search_response("合成概念字段", [FIELD_7]),
            "字段含义": search_response("字段含义", [FIELD_7, TABLE_8]),
            "这个合成字段在哪个表？": search_response("这个合成字段在哪个表？", [TABLE_7]),
        }
        responses["合成概念字段"]._search_terms = {("field", 7, 11): {"合成"}}
        service, rag, llm, assets = self._service(plan=plan, responses=responses)
        assets.details[7]["fields"][0]["description"] = "合成字段的权威登记说明"
        events = []

        response = service.ask(
            AiAskRequest(query="这个合成字段在哪个表？"),
            profile="strict",
            request_id="request-test-1",
            event_callback=lambda event, data: events.append((event, data)),
        )

        self.assertEqual("answered", response.status)
        self.assertEqual([(7, 11)], [(item.asset_id, item.field_id) for item in response.citations])
        self.assertIn("AUTHORITATIVE_TABLE_7", response.answer)
        self.assertIn("AUTHORITATIVE_FIELD_11", response.answer)
        self.assertNotIn("INDEX_FIELD_11", response.answer)
        self.assertEqual(3, len(rag.calls))
        self.assertEqual(3, len({call[3] for call in rag.calls}))
        self.assertEqual([([7, 8], {7: {11}})], assets.batch_calls)
        self.assertEqual(2, len(llm.calls))  # one structured plan + one answer selection
        answer_payload = llm.calls[-1][1]
        self.assertEqual("AUTHORITATIVE_FIELD_11", answer_payload["candidates"][0]["fieldName"])
        self.assertNotIn("matchedTerms", json.dumps(answer_payload))

        planning = next(data for event, data in events if event == "step_complete" and data["step_id"] == "planning")
        self.assertEqual(3, len(planning["data"]["queries"]))
        search_starts = [data for event, data in events if event == "step_start" and data["step_id"].startswith("search-")]
        self.assertEqual(3, len(search_starts))
        asset_starts = [
            data for event, data in events
            if event == "step_start" and data["step_id"].startswith("asset-")
        ]
        self.assertEqual(2, len(asset_starts))
        self.assertTrue(all(item["data"]["phase"] == "database" for item in asset_starts))
        self.assertTrue(all(item["data"]["databaseCallCount"] == 2 for item in asset_starts))
        self.assertEqual(3, len({item["data"]["searchId"] for item in search_starts}))
        search_completes = [data for event, data in events if event == "step_complete" and data["step_id"].startswith("search-")]
        self.assertTrue(all(item["data"]["effectiveMode"] == "hybrid" for item in search_completes))
        self.assertTrue(any(event == "step_complete" and data["step_id"] == "merge" and data["data"]["fusionMethod"] == "reciprocal_rank_fusion" for event, data in events))
        self.assertTrue(any(event == "step_complete" and data["step_id"] == "field-7-11" for event, data in events))
        answer_event = next(data for event, data in events if event == "answer")
        self.assertEqual("request-test-1", answer_event["request_id"])

    def test_metadata_count_short_circuits_planner_rag_and_model_with_exact_count_evidence(self):
        service, rag, llm, assets = self._service()
        events = []

        response = service.ask(
            AiAskRequest(query="合成主题域集市有几张表？"),
            profile="strict",
            request_id="metadata-count",
            event_callback=lambda event, data: events.append((event, data)),
        )

        self.assertEqual("metadata_count_answered", response.status)
        self.assertEqual(73, response.metadata_count.value)
        self.assertEqual([{
            "domain_code": "SYNTH",
            "domain_name": "合成主题域",
            "layer_code": "MART",
            "layer_name": "数据集市层",
        }], assets.count_calls)
        self.assertEqual([], rag.calls)
        self.assertEqual([], llm.calls)
        self.assertEqual(
            [("step_start", "metadata-count"), ("step_complete", "metadata-count"), ("answer", "answer")],
            [(event, data["step_id"]) for event, data in events],
        )
        count_event = events[1][1]
        self.assertEqual(73, count_event["data"]["tableCount"])
        self.assertNotIn("planning", [data["step_id"] for event, data in events])
        self.assertNotIn("rag-round-1", [data["step_id"] for event, data in events])

    def test_report_count_short_circuits_planner_rag_and_emits_report_count_sse_contract(self):
        reports = StubReportCountService(value=0)
        service, rag, llm, _assets = self._service(reports=reports)
        events = []

        response = service.ask(
            AiAskRequest(query="有多少份报表？"),
            profile="strict",
            request_id="report-count",
            event_callback=lambda event, data: events.append((event, data)),
        )

        self.assertEqual("metadata_count_answered", response.status)
        self.assertEqual("report_count", response.metadata_count.metric)
        self.assertEqual(0, response.metadata_count.value)
        self.assertEqual("/report-assets", response.metadata_count.source_link)
        self.assertEqual(1, reports.calls)
        self.assertEqual([], rag.calls)
        self.assertEqual([], llm.calls)
        count_event = next(
            data for event, data in events
            if event == "step_complete" and data["step_id"] == "metadata-count"
        )
        self.assertEqual("report_count", count_event["data"]["intent"])
        self.assertEqual(0, count_event["data"]["reportCount"])
        self.assertNotIn("tableCount", count_event["data"])
        self.assertEqual("report_count", events[0][1]["data"]["intent"])

    def test_metadata_count_ambiguity_failure_and_cancellation_never_call_rag_or_model(self):
        service, rag, llm, assets = self._service()
        ambiguous_events = []
        ambiguous = service.ask(
            AiAskRequest(query="未知主题域有几张表？"),
            profile="strict",
            request_id="ambiguous-count",
            event_callback=lambda event, data: ambiguous_events.append((event, data)),
        )
        self.assertEqual("ambiguous_scope", ambiguous.status)
        self.assertIsNone(ambiguous.metadata_count)
        self.assertEqual([], assets.count_calls)
        self.assertTrue(any(event == "step_error" and data["step_id"] == "metadata-count" for event, data in ambiguous_events))

        failed_assets = StubAssetsService(count_error=True)
        failed_service, failed_rag, failed_llm, _assets = self._service(assets=failed_assets)
        unavailable = failed_service.ask(
            AiAskRequest(query="共有多少张数据表？"), profile="strict", request_id="count-failed"
        )
        self.assertEqual("metadata_count_unavailable", unavailable.status)
        self.assertIsNone(unavailable.metadata_count)
        self.assertEqual(1, len(failed_assets.count_calls))
        self.assertEqual([], failed_rag.calls)
        self.assertEqual([], failed_llm.calls)

        cancel_event = threading.Event()
        cancel_event.set()
        cancelled_events = []
        with self.assertRaises(AIAskCancelled):
            service.ask(
                AiAskRequest(query="共有多少张数据表？"),
                profile="strict",
                request_id="count-cancelled",
                event_callback=lambda event, data: cancelled_events.append((event, data)),
                cancel_event=cancel_event,
            )
        self.assertFalse(any(event == "answer" for event, _data in cancelled_events))
        self.assertEqual([], rag.calls)
        self.assertEqual([], llm.calls)

    def test_exact_identifier_uses_a_single_precise_search_without_planner_call(self):
        responses = {"AUTHORITATIVE_FIELD_11": search_response("AUTHORITATIVE_FIELD_11", [FIELD_7])}
        service, rag, llm, _assets = self._service(
            plan={"queryType": "exact_identifier", "keyConcepts": [], "queries": [], "supplementalQuery": None},
            responses=responses,
        )

        response = service.ask(AiAskRequest(query="AUTHORITATIVE_FIELD_11"), profile="strict", request_id="exact")

        self.assertEqual("answered", response.status)
        self.assertEqual(["AUTHORITATIVE_FIELD_11"], [call[0] for call in rag.calls])
        self.assertEqual(1, len(llm.calls))
        self.assertEqual("AUTHORITATIVE_FIELD_11", response.candidates[0].field_name)

    def test_identifier_miss_is_scoped_to_verified_candidates(self):
        # Table 8 is in the catalog, but neither query retrieves it.
        answers = set()
        for query in ("AUTHORITATIVE_TABLE_8", "MISSING_TABLE_9"):
            with self.subTest(query=query):
                service, rag, llm, assets = self._service(responses={query: search_response(query, [FIELD_7])})
                response = service.ask(AiAskRequest(query=query), profile="strict", request_id="identifier-miss")

                self.assertEqual("insufficient_evidence", response.status)
                self.assertEqual("not_run", response.generation_status)
                self.assertEqual([], response.citations)
                self.assertEqual([], response.candidates)
                self.assertEqual([query], [call[0] for call in rag.calls])
                self.assertEqual([([7], {7: {11}})], assets.batch_calls)
                self.assertEqual([], llm.calls)
                answers.add(response.answer)
                self.assertIn("本次核实的候选", response.answer)
        self.assertEqual(1, len(answers))

    def test_verified_subset_cannot_answer_a_field_total(self):
        for query, hits, label in (
            ("AUTHORITATIVE_TABLE_7 表有多少个字段？", [TABLE_7, FIELD_7], None),
            ("AUTHORITATIVE_TABLE_7 有几列？", [TABLE_7], None),
            ("请确认 AUTHORITATIVE_TABLE_7 的字段总数。", [FIELD_7], None),
            ("请确认 AUTHORITATIVE_TABLE_7 的字段总数。", [FIELD_7], "字段总数"),
            ("请告诉我 AUTHORITATIVE_TABLE_7 的列数量。", [TABLE_7, FIELD_7], "列数量"),
        ):
            with self.subTest(query=query, label=label):
                assets = StubAssetsService()
                if label:
                    assets.details[7]["fields"][0]["cn"] = label
                service, rag, llm, assets = self._service(
                    assets=assets,
                    plan={"queryType": "exact_identifier", "keyConcepts": [], "queries": [query]},
                    responses={query: search_response(query, hits)},
                )
                events = []
                response = service.ask(
                    AiAskRequest(query=query), profile="strict", request_id="field-total",
                    event_callback=lambda event, data: events.append((event, data)),
                )
                self.assertEqual("insufficient_evidence", response.status)
                self.assertEqual("insufficient_evidence", response.reason_code)
                self.assertEqual("not_run", response.generation_status)
                self.assertIn("字段总数", response.answer)
                self.assertFalse(response.citations or response.candidates or response.metadata_count)
                self.assertEqual([query], [call[0] for call in rag.calls])
                self.assertEqual(1, len(assets.batch_calls))
                self.assertFalse(assets.count_calls)
                self.assertEqual(1, len(llm.calls))  # planning only
                self.assertFalse(any(data["step_id"] == "generating" for _, data in events))

    def test_registered_field_named_like_a_count_can_be_located_with_its_parent(self):
        query = "字段总数在哪张表？"
        assets = StubAssetsService()
        assets.details[7]["fields"][0]["cn"] = "字段总数"
        service, _, _, _ = self._service(
            assets=assets,
            plan={"queryType": "exact_identifier", "keyConcepts": [], "queries": [query]},
            responses={query: search_response(query, [FIELD_7])},
            answer={"questionType": "asset_location", "claims": [
                {"candidateKey": "e1", "relevance": "direct"},
                {"candidateKey": "e2", "relevance": "direct"},
            ]},
        )
        response = service.ask(AiAskRequest(query=query), profile="strict", request_id="field-name")
        self.assertEqual("answered", response.status)
        self.assertCountEqual([(7, None), (7, 11)], [(c.asset_id, c.field_id) for c in response.citations])
        self.assertIn("AUTHORITATIVE_TABLE_7", response.answer)
        self.assertIn("字段总数", response.answer)
        self.assertIsNone(response.metadata_count)

    def test_invalid_or_unavailable_planning_explicitly_falls_back_to_raw_question(self):
        for code in ("AUTHORITATIVE_FIELD_11", "INDEX_FIELD_11", "FIELD_CODE"):
            with self.subTest(code=code):
                query = f"混合中文 {code} 问题"
                service, rag, llm, assets = self._service(
                    planning_error=LLMProviderError("llm_timeout"),
                    responses={query: search_response(query, [FIELD_7])},
                )
                events = []
                response = service.ask(
                    AiAskRequest(query=query), profile="strict", request_id="fallback",
                    event_callback=lambda event, data: events.append((event, data)),
                )
                self.assertEqual([query], [call[0] for call in rag.calls])
                self.assertEqual([([7], {7: {11}})], assets.batch_calls)
                planning = next(data["data"] for event, data in events
                                if event == "step_complete" and data["step_id"] == "planning")
                self.assertEqual("raw_query_fallback", planning["planningMode"])
                self.assertEqual("llm_timeout", planning["fallbackReason"])
                if code == "AUTHORITATIVE_FIELD_11":
                    self.assertEqual("answered", response.status)
                    self.assertEqual([(7, 11)], [(c.asset_id, c.field_id) for c in response.citations])
                    self.assertEqual(2, len(llm.calls))
                else:
                    self.assertEqual("insufficient_evidence", response.status)
                    self.assertEqual("not_run", response.generation_status)
                    self.assertFalse(response.citations or response.candidates)
                    self.assertEqual(1, len(llm.calls))
                    self.assertFalse(any(data.get("step_id") == "generating" for _, data in events))

    def test_long_verified_code_keeps_field_list_bounded_without_expanding_search(self):
        query = "列出 AUTHORITATIVE_TABLE_7 中的字段和 AUTHORITATIVE_TABLE_8 的资料"
        service, rag, llm, assets = self._service(
            planning_error=LLMProviderError("llm_timeout"),
            responses={query: search_response(query, [FIELD_7, TABLE_8])},
        )
        response = service.ask(AiAskRequest(query=query), profile="strict", request_id="bounded-list")
        self.assertEqual([query], [call[0] for call in rag.calls])
        self.assertEqual(1, len(assets.batch_calls))
        self.assertEqual("partial_answer", response.status)
        self.assertEqual(2, len(llm.calls))
        selection = llm.calls[-1][1]
        self.assertEqual(("list", query, []), (selection["intent"], selection["query"], selection["requiredKeys"]))
        self.assertCountEqual(["AUTHORITATIVE_FIELD_11", "AUTHORITATIVE_TABLE_8"],
                              [c["name"] for c in selection["candidates"]])

    def test_quota_failure_codes_survive_the_execution_stream_contract(self):
        for reason in ("llm_daily_quota_exceeded", "llm_quota_unavailable"):
            with self.subTest(reason=reason):
                service, _rag, _llm, _assets = self._service(
                    answer_error=LLMProviderError(reason),
                    responses={"AUTHORITATIVE_FIELD_11": search_response("AUTHORITATIVE_FIELD_11", [FIELD_7])},
                )
                response = service.ask(
                    AiAskRequest(query="AUTHORITATIVE_FIELD_11"), profile="strict", request_id=f"quota-{reason}"
                )
                self.assertEqual("generation_unavailable", response.status)
                self.assertEqual(reason, response.reason_code)
                if reason == "llm_daily_quota_exceeded":
                    self.assertEqual("今日 AI 问答次数已用完，请明日再试。", response.answer)
                elif reason == "llm_quota_unavailable":
                    self.assertEqual("每日 AI 问答额度服务暂不可用，请稍后重试。", response.answer)

    def test_supplemental_search_runs_once_only_after_zero_authorized_first_round_hits(self):
        plan = {
            "queryType": "natural_language",
            "keyConcepts": ["概念"],
            "queries": ["概念甲", "概念乙"],
            "supplementalQuery": "概念丙",
        }
        match = search_response("概念丙", [FIELD_7])
        match._search_terms = {("field", 7, 11): {"资产明细"}}
        responses = {
            "概念甲": search_response("概念甲"),
            "概念乙": search_response("概念乙"),
            "如何定位资产明细？": search_response("如何定位资产明细？"),
            "概念丙": match,
        }
        service, rag, _llm, _assets = self._service(plan=plan, responses=responses)
        events = []

        response = service.ask(
            AiAskRequest(query="如何定位资产明细？"),
            profile="strict",
            request_id="supplement",
            event_callback=lambda event, data: events.append((event, data)),
        )

        self.assertEqual("answered", response.status)
        self.assertCountEqual(
            ["概念甲", "概念乙", "如何定位资产明细？", "概念丙"],
            [call[0] for call in rag.calls],
        )
        self.assertEqual(4, len({call[3] for call in rag.calls}))
        round_one_complete = next(
            index for index, (event, data) in enumerate(events)
            if event == "step_complete" and data["step_id"] == "rag-round-1"
        )
        round_two_start = next(
            index for index, (event, data) in enumerate(events)
            if event == "step_start" and data["step_id"] == "rag-round-2"
        )
        self.assertLess(round_one_complete, round_two_start)
        round_two = next(data for event, data in events if event == "step_start" and data["step_id"] == "rag-round-2")
        self.assertEqual(1, round_two["data"]["maxRequests"])

    def test_partial_query_failure_keeps_verified_evidence_and_marks_degraded(self):
        plan = {
            "queryType": "natural_language",
            "keyConcepts": ["概念"],
            "queries": ["失败查询", "成功查询"],
            "supplementalQuery": None,
        }
        match = search_response("成功查询", [FIELD_7])
        match._search_terms = {("field", 7, 11): {"资产明细"}}
        responses = {
            "失败查询": search_response("失败查询", status="unavailable", reason="timeout"),
            "成功查询": match,
            "如何定位资产明细？": search_response("如何定位资产明细？"),
        }
        service, _rag, _llm, _assets = self._service(plan=plan, responses=responses)

        response = service.ask(AiAskRequest(query="如何定位资产明细？"), profile="strict", request_id="partial")

        self.assertEqual("partial_answer", response.status)
        self.assertEqual("degraded", response.retrieval_status)
        self.assertEqual([(7, 11)], [(item.asset_id, item.field_id) for item in response.citations])
        self.assertTrue(response.results_truncated)

    def test_qualified_field_explanation_checks_the_authoritative_description(self):
        query = "请解释 AUTHORITATIVE_TABLE_7.AUTHORITATIVE_FIELD_11 的含义。"
        assets = StubAssetsService()
        assets.details[7]["fields"][0]["description"] = "甲" * 400 + "乙"
        service, _, llm, _ = self._service(
            assets=assets,
            responses={query: search_response(query, [FIELD_7])},
            answer={"questionType": "asset_location", "claims": [{"candidateKey": "e1", "relevance": "direct"}]},
        )
        events = []
        response = service.ask(
            AiAskRequest(query=query), profile="strict", request_id="qualified",
            event_callback=lambda event, data: events.append((event, data)),
        )

        self.assertEqual("location", llm.calls[-1][1]["intent"])
        self.assertEqual([(7, 11)], [(c.asset_id, c.field_id) for c in response.citations])
        self.assertTrue(response.candidates[0].field_description.endswith("乙"))
        self.assertNotIn("乙", response.answer)
        self.assertEqual("partial_answer", response.status)
        self.assertFalse(response.results_truncated)
        completion = next(data["data"] for event, data in events
                          if event == "step_complete" and data["step_id"] == "generating")
        self.assertFalse(completion["answerComplete"])
        self.assertEqual("target_evidence_gap", completion["coverageReason"])

    def test_attribute_cannot_rely_on_a_clipped_field_or_parent_detail(self):
        for hit, subject in (
            (TABLE_7, "AUTHORITATIVE_TABLE_7"),
            (FIELD_7, "AUTHORITATIVE_TABLE_7"),
            (FIELD_7, "AUTHORITATIVE_TABLE_7.AUTHORITATIVE_FIELD_11"),
        ):
            query = f"{subject} 采用哪种参考标准？"
            for size, status in ((400, "answered"), (401, "partial_answer"), (2000, "partial_answer"),
                                 (2001, "insufficient_evidence")):
                with self.subTest(hit=hit.name, subject=subject, size=size):
                    assets = StubAssetsService()
                    message = "参考标准：待确认" if size > 2000 else "参考标准为 G  01。"
                    description = message.rjust(size, "甲")
                    detail = assets.details[7]
                    field = "." in subject
                    # Clipping the other object cannot invalidate the requested fact.
                    other = "参考标准为另一个值。".ljust(2001, "乙")
                    detail["desc"] = other if field else description
                    detail["fields"][0]["description"] = description if field else other
                    service, _, llm, _ = self._service(assets=assets, responses={query: search_response(query, [hit])})
                    events = []
                    response = service.ask(AiAskRequest(query=query), profile="strict", request_id="attribute",
                                           event_callback=lambda event, data: events.append((event, data)))
                    self.assertEqual(description[:2000], llm.calls[-1][1]["candidates"][0]["description"])
                    self.assertEqual(status, response.status)
                    self.assertFalse(response.results_truncated)
                    self.assertEqual([] if size > 2000 else [(7, 11 if field else None)],
                                     [(c.asset_id, c.field_id) for c in response.citations])
                    completion = next(data["data"] for event, data in events
                                      if event == "step_complete" and data["step_id"] == "generating")
                    self.assertEqual(status == "answered", bool(completion.get("answerComplete")))
                    if status == "partial_answer":
                        self.assertEqual("target_evidence_gap", completion["coverageReason"])

    def _mixed_explanation(self, query, keys):
        assets = StubAssetsService()
        detail = assets.details[7]
        detail["name"] = "ACCOUNT_BALANCE"
        detail["fields"] = [
            {**detail["fields"][0], "fieldId": i, "name": name, "cn": display}
            for i, (name, display) in enumerate((("NET_AMT", "净额"), ("TAX_AMT", "税额")), 11)
        ]
        hits = [FIELD_7, FIELD_7.model_copy(update={"field_id": 12, "name": "INDEX_FIELD_12"})]
        service, _, llm, _ = self._service(
            assets=assets, responses={query: search_response(query, hits)},
            answer={"questionType": "field_explanation", "claims": [
                {"candidateKey": key, "relevance": "direct"} for key in keys
            ]},
        )
        events = []
        response = service.ask(
            AiAskRequest(query=query), profile="strict", request_id="mixed",
            event_callback=lambda event, data: events.append((event, data)),
        )
        self.assertEqual(["ACCOUNT_BALANCE", "NET_AMT", "TAX_AMT"],
                         [c["name"] for c in llm.calls[-1][1]["candidates"]])
        self.assertEqual(2, len(llm.calls))
        return response, events

    def test_mixed_explanation_is_partial_when_a_named_field_is_omitted(self):
        query = "请解释数据表 ACCOUNT_BALANCE 及其字段 NET_AMT 和 TAX_AMT 的含义。"
        response, events = self._mixed_explanation(query, ("e1", "e2"))
        self.assertEqual([(7, None), (7, 11)], [(c.asset_id, c.field_id) for c in response.citations])
        self.assertIn("NET_AMT", response.answer)
        self.assertNotIn("TAX_AMT", response.answer)
        self.assertFalse(response.results_truncated)
        self.assertEqual("partial_answer", response.status)
        self.assertIn("未覆盖", response.answer)
        completion = next(data["data"] for event, data in events
                          if event == "step_complete" and data["step_id"] == "generating")
        self.assertFalse(completion["answerComplete"])
        self.assertEqual("target_evidence_gap", completion["coverageReason"])

    def test_mixed_explanation_keeps_the_quoted_column_alongside_a_code(self):
        query = "请解释数据表 ACCOUNT_BALANCE 及其字段 NET_AMT 和「税额」的含义。"
        response, _ = self._mixed_explanation(query, ("e1", "e2", "e3"))
        self.assertEqual("answered", response.status)
        self.assertEqual([(7, None), (7, 11), (7, 12)], [(c.asset_id, c.field_id) for c in response.citations])
        self.assertIn("税额", response.answer)

    def test_location_is_partial_when_field_names_alone_exceed_the_summary(self):
        assets = StubAssetsService()
        template = assets.details[7]["fields"][0]
        names = [f"MEASURE_{i}" for i in range(7)]
        assets.details[7]["fields"] = [
            {**template, "fieldId": i, "name": name, "cn": name.ljust(249, "甲")}
            for i, name in enumerate(names, 11)
        ]
        items = [FIELD_7.model_copy(update={"field_id": i, "name": name}) for i, name in enumerate(names, 11)]
        query = "请定位" + "、".join("AUTHORITATIVE_TABLE_7." + name for name in names)
        service, _, _, _ = self._service(
            assets=assets, responses={query: search_response(query, items)},
            answer={"questionType": "asset_location", "claims": [
                {"candidateKey": f"e{i}", "relevance": "direct"} for i in range(1, len(items) + 1)
            ]},
        )
        events = []
        response = service.ask(
            AiAskRequest(query=query, topK=10), profile="strict", request_id="location",
            event_callback=lambda event, data: events.append((event, data)),
        )
        self.assertEqual([item.field_id for item in items], [c.field_id for c in response.citations])
        self.assertFalse(response.results_truncated)
        self.assertIn("摘要受长度限制", response.answer)
        self.assertEqual("partial_answer", response.status)
        self.assertEqual("partial_results", response.reason_code)
        completion = next(data["data"] for event, data in events
                          if event == "step_complete" and data["step_id"] == "generating")
        self.assertFalse(completion["answerComplete"])
        self.assertEqual("target_evidence_gap", completion["coverageReason"])

    def test_comparison_with_repeated_descriptions_requires_every_direct_line(self):
        assets = StubAssetsService()
        template = assets.details[7]["fields"][0]
        names = ["ACTUAL_AMT", "PLANNED_AMT", "SETTLED_AMT", "ADJUSTED_AMT"]
        assets.details[7]["fields"] = [
            {**template, "fieldId": i, "name": name, "description": "甲" * 400}
            for i, name in enumerate(names, 11)
        ]
        items = [FIELD_7.model_copy(update={"field_id": i, "name": name}) for i, name in enumerate(names, 11)]
        query = "比较 " + " 和 ".join(names) + " 字段的区别"
        for failed, expected_reason in ((False, "target_evidence_gap"), (True, "retrieval_failure")):
            with self.subTest(failed_search=failed):
                responses = {query: search_response(query, items)}
                if failed:
                    responses["字段含义"] = search_response("字段含义", status="unavailable", reason="timeout")
                service, _, _, _ = self._service(
                    assets=assets,
                    responses=responses,
                    answer={"questionType": "general", "claims": [
                        {"candidateKey": f"e{i}", "relevance": "direct"} for i in range(1, 5)
                    ]},
                )
                events = []
                response = service.ask(
                    AiAskRequest(query=query, topK=10), profile="strict", request_id="comparison",
                    event_callback=lambda event, data: events.append((event, data)),
                )

                self.assertEqual({11, 12, 13, 14}, {c.field_id for c in response.citations})
                self.assertIn("摘要受长度限制", response.answer)
                self.assertEqual("partial_answer", response.status)
                self.assertEqual(failed, response.results_truncated)
                completion = next(
                    data["data"] for event, data in events
                    if event == "step_complete" and data["step_id"] == "generating"
                )
                self.assertFalse(completion["answerComplete"])
                self.assertEqual(expected_reason, completion["coverageReason"])

    def test_related_only_selection_is_partial_without_claiming_results_were_truncated(self):
        plan = {
            "queryType": "natural_language",
            "keyConcepts": ["相关字段"],
            "queries": ["相关字段查询"],
            "supplementalQuery": None,
        }
        hit = search_response("相关字段查询", [FIELD_7])
        hit._search_terms = {("field", 7, 11): {"功能"}}
        service, _rag, _llm, assets = self._service(
            plan=plan,
            answer={
                "questionType": "general",
                "claims": [{"candidateKey": "e1", "relevance": "related"}],
            },
            responses={
                "相关字段查询": hit,
                "这个功能可能使用哪个字段？": search_response("这个功能可能使用哪个字段？"),
            },
        )
        assets.details[7]["fields"][0]["description"] = "记录功能开关的状态。"

        response = service.ask(
            AiAskRequest(query="这个功能可能使用哪个字段？"),
            profile="strict",
            request_id="related-only",
        )

        self.assertEqual("partial_answer", response.status)
        self.assertFalse(response.results_truncated)
        self.assertEqual("available", response.retrieval_status)
        self.assertEqual("related", response.candidates[0].relevance)
        self.assertEqual([(7, 11)], [(item.asset_id, item.field_id) for item in response.citations])

    def test_field_with_wrong_parent_or_missing_detail_never_becomes_evidence(self):
        service, _rag, llm, _assets = self._service(
            plan={
                "queryType": "natural_language",
                "keyConcepts": ["字段"],
                "queries": ["字段查询"],
                "supplementalQuery": None,
            },
            responses={"字段查询": search_response("字段查询", [FIELD_7]), "未知字段问题": search_response("未知字段问题")},
            assets=StubAssetsService(missing_field=True),
        )
        events = []

        response = service.ask(
            AiAskRequest(query="未知字段问题"), profile="strict", request_id="missing-field",
            event_callback=lambda event, data: events.append((event, data)),
        )

        self.assertEqual("retrieval_unavailable", response.status)
        self.assertEqual("asset_verification_unavailable", response.reason_code)
        self.assertEqual([], response.citations)
        self.assertEqual(1, len(llm.calls))  # planner only; no unsupported answer call
        self.assertTrue(any(event == "step_error" and data["step_id"] == "field-7-11" for event, data in events))

    def test_real_search_start_event_is_delivered_before_blocking_retrieval_finishes(self):
        started = threading.Event()
        release = threading.Event()
        query_started = []

        class BlockingRag(StubRagService):
            def recommend(inner_self, query, **kwargs):
                callback = kwargs.get("execution_callback")
                search_id = kwargs.get("search_id")
                if callback:
                    callback("start", {"searchId": search_id, "query": query, "requestCount": 1})
                    query_started.append(query)
                    started.set()
                    release.wait(2)
                    callback("complete", {
                        "searchId": search_id,
                        "query": query,
                        "requestCount": 1,
                        "resultCount": 0,
                        "verifiedCount": 0,
                        "hits": [],
                        "status": "available",
                        "effectiveMode": "auto",
                        "channelsUsed": [],
                    })
                return search_response(query)

        rag = BlockingRag()
        provider = StubLLMProvider(plan={
            "queryType": "natural_language", "keyConcepts": ["问题"],
            "queries": ["规划查询"], "supplementalQuery": None,
        })
        assets = StubAssetsService()
        service = AIAskExecutionService(AIAskService(rag, provider), assets)
        events = []
        thread = threading.Thread(target=lambda: service.ask(
            AiAskRequest(query="等待检索结束的问题"), profile="strict", request_id="live",
            event_callback=lambda event, data: events.append((event, data)),
        ))
        thread.start()
        try:
            self.assertTrue(started.wait(1), "HTTP search must start");
            self.assertTrue(any(event == "step_start" and data["step_id"].startswith("search-") for event, data in events))
            self.assertTrue(thread.is_alive(), "RAG request must still be blocked when start event arrives")
        finally:
            release.set()
            thread.join(2)
        self.assertFalse(thread.is_alive())
        self.assertTrue(query_started)

    def test_cancellation_during_live_rag_search_stops_before_answer_generation(self):
        started = threading.Event()
        release = threading.Event()
        cancel_event = threading.Event()

        class WaitingRag(StubRagService):
            def recommend(inner_self, query, **kwargs):
                callback = kwargs.get("execution_callback")
                if callback:
                    callback("start", {
                        "searchId": kwargs.get("search_id"),
                        "query": query,
                        "requestCount": 1,
                    })
                started.set()
                release.wait(1)
                return search_response(query, status="unavailable", reason="service_unavailable")

        rag = WaitingRag()
        llm = StubLLMProvider(plan={
            "queryType": "natural_language", "keyConcepts": ["问题"],
            "queries": ["取消前查询"], "supplementalQuery": None,
        })
        assets = StubAssetsService()
        service = AIAskExecutionService(AIAskService(rag, llm), assets)
        events = []
        outcome = []

        def run():
            try:
                service.ask(
                    AiAskRequest(query="取消中的问题"),
                    profile="strict",
                    request_id="cancel-live",
                    event_callback=lambda event, data: events.append((event, data)),
                    cancel_event=cancel_event,
                )
            except Exception as error:
                outcome.append(error)

        thread = threading.Thread(target=run)
        thread.start()
        try:
            self.assertTrue(started.wait(1), "a real RAG search should start")
            cancel_event.set()
            release.set()
        finally:
            cancel_event.set()
            release.set()
            thread.join(2)

        self.assertFalse(thread.is_alive())
        self.assertEqual(1, len(outcome))
        self.assertIsInstance(outcome[0], AIAskCancelled)
        self.assertEqual(1, len(llm.calls))  # planner only; no answer generation
        self.assertEqual([], assets.batch_calls)
        self.assertFalse(any(event == "answer" for event, _data in events))

    def test_field_only_candidate_allows_explicit_parent_table_key(self):
        plan = {
            "queryType": "natural_language",
            "keyConcepts": ["平均客单价"],
            "queries": ["平均客单价 定义"],
            "supplementalQuery": None,
        }
        answer = {
            "questionType": "field_explanation",
            "claims": [
                {"candidateKey": "e2", "relevance": "direct"},
                {"candidateKey": "e1", "relevance": "direct"},
            ],
        }
        responses = {
            "平均客单价 定义": search_response("平均客单价 定义", [FIELD_7]),
            "平均客单价的定义是什么？用哪张表哪几个字段？": search_response(
                "平均客单价的定义是什么？用哪张表哪几个字段？",
                [FIELD_7],
            ),
        }
        assets = StubAssetsService()
        assets.details[7]["fields"][0]["cn"] = "平均客单价"
        service, _rag, llm, _assets = self._service(plan=plan, answer=answer, responses=responses, assets=assets)

        response = service.ask(
            AiAskRequest(query="平均客单价的定义是什么？用哪张表哪几个字段？"),
            profile="strict",
            request_id="parent-table-claim",
        )

        self.assertEqual("partial_answer", response.status)
        self.assertIn("未核实该指标的业务口径或计算公式", response.answer)
        self.assertEqual(2, len(llm.calls))
        self.assertEqual(
            [("field", 7, 11), ("table", 7, None)],
            [(item.asset_type, item.asset_id, item.field_id) for item in response.citations],
        )
        self.assertIn("AUTHORITATIVE_TABLE_7", response.answer)
        self.assertIn("AUTHORITATIVE_FIELD_11", response.answer)

        assets.fail_ids.add(7)
        response = service.ask(
            AiAskRequest(query="平均客单价的定义是什么？用哪张表哪几个字段？"),
            profile="strict", request_id="unavailable-parent",
        )
        self.assertEqual("retrieval_unavailable", response.status)
        self.assertEqual([], response.citations)

    def test_search_count_and_planning_query_count_are_bounded(self):
        plan = {
            "queryType": "complex",
            "keyConcepts": ["一", "二"],
            "queries": ["查询一", "查询二", "查询三"],
            "supplementalQuery": "补充查询",
        }
        responses = {query: search_response(query) for query in ["查询一", "查询二", "查询三", "边界原问题", "补充查询"]}
        service, rag, _llm, _assets = self._service(plan=plan, responses=responses)

        service.ask(AiAskRequest(query="边界原问题"), profile="strict", request_id="bounds")

        self.assertEqual(4, len(rag.calls))
        self.assertLessEqual(len(rag.calls), 4)
        self.assertLessEqual(len({call[3] for call in rag.calls}), 4)


if __name__ == "__main__":
    unittest.main()
