"""Deterministic consumer-side regressions. No model endpoints or external instances."""

import argparse
import asyncio
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx

from scripts.retail_eval.__main__ import isolated_origin, main
from scripts.retail_eval.catalog import EvalError, catalog_identities, load_gold
from scripts.retail_eval.fixtures import mock_transport
from scripts.retail_eval.remote import evaluate, preflight
from scripts.retail_eval.report import metrics
from scripts.retail_eval.scoring import new_sample, observe, parse_sse


class RetailEvalTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.gold, cls.catalog, cls.facts = load_gold()
        cls.cases = {c["id"]: c for c in cls.gold["cases"]}
        path = Path(__file__).with_name("fixtures") / "ai_ask_stream_contract.json"
        cls.contract = json.loads(path.read_text())["scenarios"][0]

    def test_real_seed_local_routes_and_bounded_mock_selector(self):
        with tempfile.TemporaryDirectory() as directory, contextlib.redirect_stdout(io.StringIO()):
            status = main(["mock", "--out", directory, "--case", "sales-table", "--case", "order-api",
                           "--case", "domain-layer-count", "--variant", "technical", "--repeat", "2",
                           "--concurrency", "2", "--budget", "6"])
            report = json.loads((Path(directory) / "mock/report.json").read_text())
        self.assertEqual(0, status, report)
        self.assertEqual("NOT RUN", report["realModel"])
        self.assertEqual(self.gold["counts"], report["observedCounts"])
        self.assertEqual(6, len(report["samples"]))
        self.assertEqual(2, report["metrics"]["exactCountAccuracy"]["n"])
        self.assertEqual(4, report["metrics"]["citationPrecision"]["numerator"])
        self.assertEqual(4, report["metrics"]["recall@10"]["searches"])
        self.assertTrue(all(d["catalog"] for row in report["samples"] for d in row["details"]))

    def test_live_requires_explicit_target_authorization_and_budget_before_io(self):
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            main(["live"])
        for url in ("https://data.overme.cn.", "https://person@demo.invalid", "https://retail.test/?secret=1",
                    "http://retail.test"):
            with self.subTest(url=url), self.assertRaises(argparse.ArgumentTypeError):
                isolated_origin(url)
        with tempfile.TemporaryDirectory() as directory, patch("httpx.AsyncClient") as client:
            code = main(["live", "--allow-real", "--target", "http://127.0.0.1:3000", "--model", "test",
                         "--expect-sha", "a"*40, "--case", "table-count", "--budget", "1", "--out", directory])
            self.assertEqual(1, code)
            client.assert_not_called()
            report = json.loads((Path(directory) / "live/report.json").read_text())
            self.assertEqual({"value": None, "n": 0}, report["metrics"]["p95LatencyMs"])

    def test_preflight_detects_semantic_drift_with_identical_volumes(self):
        async def check():
            with mock_transport() as app:
                async def changed(request):
                    self.assertEqual("GET", request.method)
                    response = await app.handle_async_request(request)
                    if request.url.path == "/api/indicators/ORD00001":
                        await response.aread()
                        data = response.json()
                        data["data"]["caliberFormula"] = "SUM(sales_amount)"
                        return httpx.Response(200, json=data)
                    return response

                async with httpx.AsyncClient(base_url="http://retail.test",
                                             transport=httpx.MockTransport(changed)) as client:
                    with self.assertRaisesRegex(EvalError, "detail_drift_indicator"):
                        await preflight(client, {}, self.gold, self.catalog, self.facts, "local", None)
                    with self.assertRaisesRegex(EvalError, "retrieval_mode_mismatch"):
                        await preflight(client, {}, self.gold, self.catalog, self.facts, "hybrid", None)
        asyncio.run(check())

    def test_shared_wire_contract_and_empty_observation_denominators(self):
        case = self.cases["no-evidence"]
        wire = ": ping\r\n\r\n" + "".join(f"event: {f['event']}\r\ndata: {f['data']}\r\n\r\n"
                                           for f in self.contract["events"])
        sample = new_sample(case, case["questions"][0], 1, self.gold)
        observe(sample, parse_sse(wire.encode()), case, self.gold, set(), 3)
        self.assertTrue(sample["terminalComplete"])
        self.assertEqual([], sample["failures"])
        sample["latencyMs"] = 5
        self.assertIsNone(metrics([sample], 3)["recall@3"]["value"])
        self.assertIsNone(metrics([sample], 3)["citationPrecision"]["value"])

    def test_terminal_disagreement_duplicate_missing_or_cross_request_fails(self):
        case = self.cases["no-evidence"]
        frames = [(f["event"], json.loads(f["data"])) for f in self.contract["events"]]
        for variant in ("duplicate", "missing", "mixed", "status", "steps", "after-done"):
            with self.subTest(variant=variant):
                events = json.loads(json.dumps(frames))
                if variant == "duplicate":
                    events.insert(-1, events[-2])
                elif variant == "missing":
                    events.pop()
                elif variant == "mixed":
                    events[-1][1]["request_id"] = "other"
                elif variant == "status":
                    events[-1][1]["data"]["status"] = "failed"
                elif variant == "steps":
                    events[-1][1]["data"]["stepCount"] += 1
                else:
                    events.append(events[0])
                row = new_sample(case, "test", 1, self.gold)
                with contextlib.suppress(EvalError):
                    observe(row, events, case, self.gold, set(), 3)
                self.assertFalse(row["terminalComplete"])

    def test_typed_refs_wrong_parent_stale_field_and_answer_only_points(self):
        case = self.cases["gross-field"]
        for parent, field, text in [(22, 180, "只有引用"), (21, 180, "优惠前"),
                                    (22, 99999, "优惠前"), (22, 180, "gross_sales_amount DWS_TRADE_SALES_STAT_1D 优惠前")]:
            with self.subTest(parent=parent, field=field, text=text):
                ref = dict(assetType="field", assetId=parent, fieldId=field, source="dap_catalog")
                candidate = dict(ref, tableName="DWS_TRADE_SALES_STAT_1D", fieldName="gross_sales_amount",
                                 relevance="direct", matchReason="优惠前", fieldDisplayName="销售总额（GMV）")
                answer = dict(status="answered", answer=text, retrievalStatus="available", generationStatus="completed",
                              candidates=[candidate], citations=[ref])
                events = [("answer", dict(request_id="a", step_id="answer", data={"response": answer})),
                          ("done", dict(request_id="a", step_id="done", data={"status": "completed", "stepCount": 0}))]
                row = new_sample(case, "test", 1, self.gold)
                observe(row, events, case, self.gold, set(), 1)
                self.assertEqual(parent == 22 and field == 180, row["citations"][0]["goldMatch"])
                self.assertEqual("gross_sales_amount" not in text, "missing_point" in row["failures"])
                self.assertEqual([], row["searches"])

    def test_only_ranked_hits_bound_to_current_catalog_enter_recall(self):
        case = self.cases["gross-field"]
        ids = catalog_identities(self.catalog)
        for targets, recall in (([(999, 180)], None), ([(22, None), (22, 180)], 0), ([(22, 180)], 1)):
            row = new_sample(case, "test", 1, self.gold)
            hits = [dict(rank=i, entityType="field" if field else "table", assetId=table, fieldId=field)
                    for i, (table, field) in enumerate(targets, 1)]
            observe(row, [("step_complete", dict(request_id="r", step_id="search-1", data={"hits": hits}))],
                    case, self.gold, ids, 1)
            row["latencyMs"] = 1
            self.assertEqual(recall, metrics([row], 1)["recall@1"]["value"])
            self.assertEqual(recall is None, "stale_search_hit" in row["failures"])

    def test_business_coverage_includes_zero_hit_questions(self):
        case = self.cases["gross-field"]
        empty = new_sample(case, "unmatched", 1, self.gold)
        found = new_sample(case, "matched", 1, self.gold)
        found["searches"] = [{"hits": [dict(found["expectedAssets"][0], catalogVerified=True, rank=1)],
                              "relevant": 1, "recalled": 1}]
        empty["latencyMs"] = found["latencyMs"] = 1
        values = metrics([empty, found], 10)
        self.assertEqual(1, values["recall@10"]["value"])
        self.assertEqual({"n": 2, "numerator": 1, "value": .5}, values["businessQuestionCoverage@10"])

    def test_partial_stream_timeout_closes_before_follow_up_and_redacts(self):
        first = self.contract["events"][0]
        closed = []
        class Stall(httpx.AsyncByteStream):
            async def __aiter__(self):
                yield f"event: {first['event']}\ndata: {first['data']}\n\n".encode()
                # Disconnect halfway through a multibyte character of the next event.
                yield b"event: answer\ndata: " + "问".encode()[:1]
                await asyncio.sleep(10)

            async def aclose(self):
                closed.append(True)

        async def check():
            requests = []
            def serve(request):
                requests.append(request.method)
                if len(requests) == 1:
                    return httpx.Response(200, headers={"content-type": "text/event-stream"}, stream=Stall())
                return httpx.Response(403, text="fixture-private-error")

            async with httpx.AsyncClient(transport=httpx.MockTransport(serve), base_url="http://fixture") as client:
                case = self.cases["no-evidence"]
                args = (client, case, case["questions"][0], 1, self.gold, self.catalog, self.facts, 5)
                rows = [await evaluate(*args, timeout=.03), await evaluate(*args, timeout=1)]
            self.assertEqual([True], closed)
            self.assertEqual(["POST", "POST"], requests)
            self.assertIn("step_start/planning", rows[0]["events"])
            self.assertEqual(.5, metrics(rows, 5)["timeoutRate"]["value"])
            self.assertNotIn("fixture-private-error", json.dumps(rows))
            self.assertIn("http_403", rows[1]["failures"])
        asyncio.run(check())
