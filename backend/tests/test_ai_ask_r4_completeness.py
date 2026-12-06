"""R4 provider replies, real Local retrieval/verification, and all three Ask routes."""
import json
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient

from backend.app.fastapi_app import create_fastapi_app
from backend.app.services.ai_ask_service import AIAskService, assets_service, local_retrieval_provider, report_service
from backend.app.services.retrieval_provider import ModeAwareRetrievalProvider
from scripts.retail_eval.fixtures import sqlite_catalog
from scripts.retail_eval.local_recall import ReplayExecutor, key
from scripts.retail_eval.scoring import parse_sse


class R4CompletenessTests(unittest.TestCase):
    def test_original_searches_candidates_selection_and_citations(self):
        records = json.loads(Path(__file__).with_name("fixtures").joinpath("ai_ask_r4_completeness.json").read_text())
        with sqlite_catalog():
            for record in records:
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
                        with self.subTest(case=record["case"], route=route):
                            # The known choice question still renders the verified
                            # facts. Literal planner suffixes no longer prove the
                            # full business alternatives in the original question.
                            qualified_basis = record["case"] == "gmv-caliber-2"
                            executor.rrf, executor.evidence = [], []
                            provider.complete_json.reset_mock()
                            provider.complete_json.side_effect = [json.dumps(record[k]) for k in ("planning", "selection")]
                            response = client.post("/api/ai/ask" + ("/" + route if route else ""),
                                                   json={"query": record["query"], "topK": 10})
                            response.raise_for_status()
                            if route == "stream":
                                frames = list(parse_sse(response.content))
                                self.assertEqual(["answer", "done"], [event for event, _ in frames[-2:]])
                                self.assertEqual("completed", frames[-1][1]["data"]["status"])
                                steps = {f["step_id"]: f["data"] for event, f in frames if event == "step_complete"}
                                self.assertEqual(record["searches"], {d["query"]: d["resultsTruncated"]
                                                 for step, d in steps.items() if step.startswith("search-")})
                                self.assertEqual(record["parents"], steps["verification"]["selectedAssetIds"])
                                self.assertTrue(steps["verification"]["truncated"])
                                self.assertEqual(0, steps["verification"]["errorCount"])
                                self.assertEqual(not qualified_basis, steps["generating"]["answerComplete"])
                                self.assertEqual("target_evidence_gap" if qualified_basis else "target_verified",
                                                 steps["generating"]["coverageReason"])
                                body = frames[-2][1]["data"]["response"]
                            elif route == "progress":
                                body = json.loads(response.text.strip().splitlines()[-1].removeprefix("data: "))
                            else:
                                body = response.json()
                            self.assertEqual(2, provider.complete_json.call_count)
                            self.assertEqual(record["rrf"], executor.rrf)
                            self.assertEqual(record["verified"], [key(c["assetType"], c["assetId"], c["fieldId"])
                                             for c in executor.evidence])
                            self.assertTrue(body["resultsTruncated"])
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
