"""R4 provider replies, real Local retrieval/verification, and all three Ask routes."""
import json
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient

from backend.app.fastapi_app import create_fastapi_app
from backend.app.services.ai_ask_service import AIAskService, assets_service, local_retrieval_provider, report_service
from backend.app.services.retrieval_provider import ModeAwareRetrievalProvider
from backend.tests.recorded_local_handoff import recorded_local_inputs
from scripts.retail_eval.fixtures import sqlite_catalog
from scripts.retail_eval.local_recall import ReplayExecutor, key
from scripts.retail_eval.scoring import parse_sse


class R4CompletenessTests(unittest.TestCase):
    def setUp(self):
        self.records = json.loads(Path(__file__).with_name("fixtures").joinpath("ai_ask_r4_completeness.json").read_text())

    def test_original_searches_candidates_selection_and_citations(self):
        # Physical inputs recorded from 574e445a with the unchanged R4 plans.
        # All hits, facts, eligibility and citations still come from the live test catalog.
        inputs = {
            "sales-table-2": [("客单价", "asset"), ("每日销售", "asset"), ("渠道", "all")],
            "gmv-caliber-2": [("销售额", "indicator"), ("应付", "indicator"), ("实付", "all")],
        }
        with recorded_local_inputs({r["query"]: inputs[r["case"]] for r in self.records}):
            self._check_routes(archived=True)
            self._check_routes(archived=True, repeat_invalid=True)

    def test_current_local_searches_candidates_selection_and_citations(self):
        self._check_routes(archived=False)

    def _check_routes(self, *, archived, repeat_invalid=False):
        with sqlite_catalog():
            for record in self.records:
                if repeat_invalid and record["case"] != "sales-table-2":
                    continue
                provider = Mock()
                retrieval = ModeAwareRetrievalProvider(local_retrieval_provider, None, lambda: {"retrievalMode": "local"})
                base = AIAskService(retrieval, provider, assets_service, report_service)
                executor = ReplayExecutor(base, assets_service)
                app = create_fastapi_app(ai_ask_service_instance=base, ai_ask_execution_service_instance=executor)
                # JSON and progress construct a fresh executor inside AIAskService.
                # Observe those runs with the same production-backed recorder as SSE.
                with patch("backend.app.services.ai_ask_execution_service.AIAskExecutionService",
                           return_value=executor), TestClient(app) as client:
                    for route in ("stream", "progress", ""):
                        with self.subTest(case=record["case"], route=route, repeat_invalid=repeat_invalid):
                            # The known choice question still renders the verified
                            # facts. Literal planner suffixes no longer prove the
                            # full business alternatives in the original question.
                            qualified_basis = record["case"] == "gmv-caliber-2"
                            executor.batch, executor.evidence = [], []
                            provider.complete_json.reset_mock()
                            replies = [record["planning"], record["selection"]]
                            if archived and not qualified_basis:
                                # The frozen e3 is now out of scope. A distinct
                                # repair must pick the one remaining candidate.
                                repaired = {"questionType": "asset_location",
                                            "claims": [{"candidateKey": "e1", "relevance": "direct"}]}
                                replies.append(record["selection"] if repeat_invalid else repaired)
                            provider.complete_json.side_effect = [json.dumps(reply) for reply in replies]
                            response = client.post("/api/ai/ask" + ("/" + route if route else ""),
                                                   json={"query": record["query"], "topK": 10})
                            response.raise_for_status()
                            if route == "stream":
                                frames = list(parse_sse(response.content))
                                self.assertEqual(["answer", "done"], [event for event, _ in frames[-2:]])
                                self.assertEqual("failed" if repeat_invalid else "completed", frames[-1][1]["data"]["status"])
                                steps = {f["step_id"]: f["data"] for event, f in frames if event == "step_complete"}
                                expected_searches = record["searches"] if archived else (
                                    {"销售额指标": False} if qualified_basis else {"渠道": True})
                                parents = record["parents"] if archived else ([] if qualified_basis else [7, 2, 1, 3, 15])
                                self.assertEqual(expected_searches, {d["query"]: d["resultsTruncated"]
                                                 for step, d in steps.items() if step.startswith("search-")})
                                actual_parents = steps["verification"]["selectedAssetIds"]
                                self.assertCountEqual(parents, actual_parents)
                                self.assertEqual(list(dict.fromkeys(
                                    int(k.split("/")[1]) for k in executor.batch
                                    if k.startswith(("table/", "field/"))))[:5], actual_parents)
                                self.assertEqual(archived or not qualified_basis, steps["verification"]["truncated"])
                                self.assertEqual(0, steps["verification"]["errorCount"])
                                if repeat_invalid:
                                    self.assertTrue(any(e == "step_error" and f["step_id"] == "generating"
                                                        and f["data"]["errorCode"] == "invalid_citation" for e, f in frames))
                                elif archived or qualified_basis:
                                    self.assertEqual(not qualified_basis, steps["generating"]["answerComplete"])
                                    self.assertEqual("target_evidence_gap" if qualified_basis else "target_verified",
                                                     steps["generating"]["coverageReason"])
                                else:
                                    self.assertNotIn("generating", steps)
                                body = frames[-2][1]["data"]["response"]
                            elif route == "progress":
                                body = json.loads(response.text.strip().splitlines()[-1].removeprefix("data: "))
                            else:
                                body = response.json()
                            verified = [key(c["assetType"], c["assetId"], c["fieldId"]) for c in executor.evidence]
                            if not archived and not qualified_basis:
                                self.assertEqual(1, provider.complete_json.call_count)
                                self.assertNotIn(record["citation"], executor.batch)
                                self.assertNotIn(record["citation"], verified)
                                self.assertEqual("insufficient_evidence", body["status"])
                                self.assertEqual("not_run", body["generationStatus"])
                                self.assertFalse(body["candidates"] or body["citations"])
                                continue
                            self.assertEqual(2 if qualified_basis else 3, provider.complete_json.call_count)
                            if not qualified_basis:
                                repair = provider.complete_json.call_args.kwargs["user_payload"]
                                self.assertEqual("unknown_candidate_key", repair["selectionError"])
                                self.assertEqual([("e1", "DWS_TRADE_SALES_STAT_1D")],
                                                 [(c["candidateKey"], c["name"]) for c in repair["candidates"]])
                            # Keep every frozen identity. Assert order separately
                            # against the live input before deduplication.
                            self.assertCountEqual(record["rrf"] if archived else [record["citation"]], executor.batch)
                            self.assertEqual(list(dict.fromkeys(executor.incoming))[:20], executor.batch)
                            self.assertCountEqual(record["verified"] if archived else [record["citation"]], verified)
                            self.assertEqual([key for key in executor.batch if key in verified], verified)
                            if repeat_invalid:
                                self.assertEqual("generation_unavailable", body["status"])
                                self.assertEqual("invalid_citation", body["reasonCode"])
                                self.assertFalse(body["candidates"] or body["citations"])
                                continue
                            self.assertEqual(archived, body["resultsTruncated"])
                            for collection in ("candidates", "citations"):
                                self.assertEqual([record["citation"]], [key(c["assetType"], c["assetId"], c["fieldId"])
                                                 for c in body[collection]])
                            self.assertEqual("partial_answer" if qualified_basis else "answered", body["status"])
                            if qualified_basis:
                                for fact in ("ORD00001", "SUM(gross_sales_amount)", "优惠前应付", "扣除优惠后的实付",
                                             "不含已取消订单", "售后退款金额按退货单另计", "适用性"):
                                    self.assertIn(fact, body["answer"])
                            else:
                                self.assertEqual(record["body"], body["answer"])
