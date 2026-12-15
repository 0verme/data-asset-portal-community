"""Issue #776. All business assertions use the public synthetic Retail catalog."""

from contextlib import closing
from copy import copy
from pathlib import Path
import os
import sqlite3
import unittest
from unittest.mock import Mock, patch

import httpx
import yaml
from fastapi.testclient import TestClient

from backend.app.contracts.catalog_candidate import candidate_identity
from backend.app.contracts.rag_search import RagHttpSearchHit
from backend.app.fastapi_app import create_fastapi_app
from backend.app.services.ai_ask_service import AIAskService, assets_service, local_retrieval_provider, report_service
from backend.app.services.indicator_answer import IndicatorAnswer, IndicatorFact
from backend.app.services.rag_search_http_client import RagSearchHttpClient
from backend.app.services.rag_search_service import RagSearchService
from backend.app.services.retrieval_provider import ModeAwareRetrievalProvider
from backend.tests.test_ai_ask_hybrid import GATE, VERIFIED
from scripts.retail_eval.answer_replay import RecordedSelector
from scripts.retail_eval.fixtures import sqlite_catalog
from scripts.retail_eval.scoring import parse_sse

HOME = "销售额怎么算？口径是什么，从哪张表出？"
FORMULA = "销售额的计算公式是什么？"
SOURCE = "销售额的来源表是什么？"
RESULT = "销售额怎么算？口径是什么？来源表和结果字段是什么？"
FORMULA_VALUE = "SUM(gross_sales_amount)"
METRIC = ("indicator", "ORD00001", None)
TABLE = ("table", 22, None)
FIELD = ("field", 22, 180)


class IndicatorAnswerContractTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(sqlite_catalog())
        self.enterContext(patch.dict(os.environ, {"PUBLIC_CATALOG_PROFILE": "strict"}))
        self.mode = "local"
        self.config = lambda: {"retrievalMode": self.mode, "enabled": self.mode != "local",
                               "serviceUrl": "https://rag.example.invalid"}
        self.local = copy(local_retrieval_provider)
        self.local.recommend = Mock(wraps=local_retrieval_provider.recommend)
        self.selector = RecordedSelector({})
        self.authorized = True
        self.external_failure = False
        self.sent = []
        self.http = RagSearchHttpClient(client=httpx.Client(transport=httpx.MockTransport(self.external_search)))
        self.addCleanup(self.http.close)
        external = RagSearchService(assets_service, self.config, lambda: "synthetic-fixture", http_client=self.http)
        provider = ModeAwareRetrievalProvider(self.local, external, self.config,
                                              access_checker=lambda *_: self.authorized)
        service = AIAskService(provider, self.selector, assets_service, report_service)
        self.client = self.enterContext(TestClient(create_fastapi_app(ai_ask_service_instance=service)))
        self.enterContext(patch(GATE, return_value=VERIFIED))

    def external_search(self, request):
        self.sent.append(request)
        if self.external_failure:
            return httpx.Response(503, json={"error": {"code": "NOT_READY"}})
        return httpx.Response(200, json={
            "status": "ok", "indexGeneration": "fixture",
            "retrieval": {"requestedMode": "auto", "effectiveMode": "hybrid", "channelsUsed": ["exact"]},
            "results": [
                {"entityType": "field", "assetId": asset, "fieldId": field, "name": "index-only",
                 "retrievalChannels": ["exact"], "score": 1, "evidence": []}
                for asset, field in ((13, 109), (19, 156), (22, 180), (22, 180))
            ] + [{"entityType": "table", "assetId": 22, "name": "index-only",
                  "retrievalChannels": ["exact"], "score": 1, "evidence": []}],
        })

    def stream(self, query, *, top_k=5):
        wire = self.client.post("/api/ai/ask/stream", json={"query": query, "topK": top_k})
        self.assertEqual(200, wire.status_code)
        frames = list(parse_sse(wire.content))
        self.assertEqual(["answer", "done"], [event for event, _ in frames[-2:]])
        answer = frames[-2][1]["data"]["response"]
        terminal = frames[-1][1]["data"]
        self.assertEqual(answer["reasonCode"], terminal.get("reasonCode"))
        self.assertEqual(
            len({p["step_id"] for event, p in frames if event.startswith("step_")}), terminal["stepCount"],
        )
        if answer["generationStatus"] == "not_run" and terminal["status"] == "completed":
            self.assertFalse(any(p["step_id"] == "generating" for _, p in frames))
        identities = [(c["assetType"], c["assetId"], c["fieldId"]) for c in answer["citations"]]
        self.assertEqual(len(set(identities)), len(identities))
        self.assertEqual(set(identities), {
            (c["assetType"], c["assetId"], c["fieldId"]) for c in answer["candidates"]
        })
        return answer, set(identities), terminal, frames

    def change_catalog(self, sql):
        config = yaml.safe_load(Path(os.environ["ASSET_DB_CONFIG_PATH"]).read_text())
        path = config["profiles"]["retail_eval"]["database"]
        with closing(sqlite3.connect(path)) as connection, connection:
            connection.executescript(sql)

    def test_precise_identity_and_role_coverage_across_transports(self):
        for query, expected, includes, excludes in (
            ("ord00001", {METRIC}, "ORD00001", FORMULA_VALUE),
            ("销售额", {METRIC}, "ORD00001", FORMULA_VALUE),
            (HOME, {METRIC, TABLE}, FORMULA_VALUE, "结果字段："),
            (FORMULA, {METRIC}, FORMULA_VALUE, "来源表："),
            (SOURCE, {METRIC, TABLE}, "来源表：DWS_TRADE_SALES_STAT_1D", FORMULA_VALUE),
            (RESULT, {METRIC, TABLE, FIELD}, "结果字段：DWS_TRADE_SALES_STAT_1D.gross_sales_amount", "尚未核实"),
        ):
            with self.subTest(query=query):
                answer, ids, terminal, _ = self.stream(query)
                self.assertEqual(("answered", "completed"), (answer["status"], terminal["status"]), answer)
                self.assertEqual(expected, ids)
                self.assertIn(includes, answer["answer"])
                self.assertNotIn(excludes, answer["answer"])
        for suffix in ("", "/progress"):
            with self.subTest(transport=suffix):
                result = self.client.post("/api/ai/ask" + suffix, json={"query": FORMULA})
                self.assertEqual(200, result.status_code)
                self.assertIn(FORMULA_VALUE, result.text)
                self.assertNotIn("来源表：", result.text)
        exact = self.client.post("/api/ai/ask", json={"query": "ORD00001"})
        self.assertEqual(["ORD00001"], [c["assetId"] for c in exact.json()["citations"]])
        self.assertEqual([], self.sent)

    def test_same_name_is_ambiguous_but_an_exact_code_remains_unique(self):
        self.change_catalog("""INSERT INTO p_indicator_item
            (indicator_pk, indicator_id, indicator_name, meaning_desc, caliber_desc, caliber_formula,
             dimension_code, status_code, registrar_name, registered_date)
            SELECT 9001, 'SYNTH_776', indicator_name, '其他登记', '仅指历史预算', 'SUM(target_amount)',
                   dimension_code, status_code, registrar_name, registered_date
            FROM p_indicator_item WHERE indicator_id='ORD00001'""")
        answer, refs, terminal, _ = self.stream(FORMULA, top_k=1)
        self.assertEqual(("insufficient_evidence", "not_run", "completed"),
                         (answer["status"], answer["generationStatus"], terminal["status"]), answer)
        self.assertFalse(refs)
        self.assertIn("同名指标", answer["answer"])
        answer, refs, _, _ = self.stream("ORD00001 的计算公式是什么？", top_k=1)
        self.assertEqual("answered", answer["status"], answer)
        self.assertEqual({METRIC}, refs)
        self.assertIn(FORMULA_VALUE, answer["answer"])
        self.assertNotIn("target_amount", answer["answer"])

    def test_missing_formula_does_not_invalidate_the_independent_source_obligation(self):
        self.change_catalog("UPDATE p_indicator_item SET caliber_formula='', caliber_desc='按单价*数量*折扣率汇总。' "
                            "WHERE indicator_id='ORD00001'")
        answer, refs, _, _ = self.stream(HOME)
        self.assertEqual(("partial_answer", {METRIC, TABLE}), (answer["status"], refs))
        self.assertIn("统计口径：` 按单价*数量*折扣率汇总。 `", answer["answer"])
        self.assertIn("尚未核实：登记公式", answer["answer"])
        self.assertNotIn(FORMULA_VALUE, answer["answer"])
        answer, refs, _, _ = self.stream(SOURCE)
        self.assertEqual(("answered", {METRIC, TABLE}), (answer["status"], refs))
        self.assertNotIn("折扣率", answer["answer"])

    def test_registered_text_is_literal_and_counts_towards_the_answer_limit(self):
        definition = "状态为 `PAID` 或 ```SETTLED``` 的[普通订单](含补单)。" * 8
        evidence = IndicatorAnswer(
            frozenset({"identity", "definition", "caliber"}),
            (IndicatorFact("identity", METRIC, "合成指标"), IndicatorFact("definition", METRIC, definition),
             IndicatorFact("caliber", METRIC, "按交易日汇总 gross_sales_amount。")),
        )
        answer, complete = evidence.render({METRIC}, "", 2000)
        self.assertTrue(complete)
        self.assertIn(f"登记定义：`` {definition} ``", answer)
        self.assertIn("统计口径：按交易日汇总 gross_sales_amount。", answer)
        limited, complete = evidence.render({METRIC}, "", 250)
        self.assertFalse(complete)
        self.assertNotIn("PAID", limited)
        self.assertIn("统计口径：按交易日汇总 gross_sales_amount。", limited)
        self.assertIn("尚未核实：登记定义。", limited)

    def test_marker_in_indicator_name_cannot_extend_into_other_facts(self):
        self.change_catalog(
            "UPDATE p_indicator_item SET indicator_name='优惠后销售额`估算', "
            "meaning_desc='汇总不含税&优惠金额。', caliber_formula='SUM(``gross_sales_amount``)', "
            "caliber_desc='按月汇总，限定[普通](含补单)。' WHERE indicator_id='ORD00001'"
        )
        answer, refs, _, _ = self.stream("ORD00001 的登记定义、计算公式、统计口径和来源表是什么？")
        self.assertEqual(("answered", {METRIC, TABLE}), (answer["status"], refs))
        self.assertEqual([
            "指标：`` 优惠后销售额`估算（ORD00001） ``",
            "登记定义：` 汇总不含税&优惠金额。 `",
            "登记公式：` SUM(``gross_sales_amount``) `",
            "统计口径：` 按月汇总，限定[普通](含补单)。 `",
            "来源表：DWS_TRADE_SALES_STAT_1D",
        ], answer["answer"].splitlines())

    def test_formula_remains_known_when_result_field_or_source_is_deleted(self):
        self.change_catalog("UPDATE p_asset_field SET is_deleted='Y' WHERE field_id=180")
        answer, refs, _, _ = self.stream(RESULT)
        self.assertEqual("partial_answer", answer["status"], answer)
        self.assertIn(FORMULA_VALUE, answer["answer"])
        self.assertNotIn(FIELD, refs)
        self.assertIn("结果字段", answer["answer"])
        self.change_catalog("UPDATE p_asset_table SET is_deleted='Y' WHERE asset_id=22")
        answer, refs, _, _ = self.stream(HOME)
        self.assertEqual(("partial_answer", {METRIC}), (answer["status"], refs), answer)
        self.assertIn("尚未核实：来源表", answer["answer"])

    def test_registered_formula_does_not_imply_a_source_binding(self):
        self.change_catalog("""
            UPDATE p_indicator_source SET is_deleted='Y' WHERE indicator_pk IN
                (SELECT indicator_pk FROM p_indicator_item WHERE indicator_id='ORD00001');
            UPDATE p_indicator_item SET source_asset_id=NULL, result_field_id=NULL WHERE indicator_id='ORD00001';
        """)
        answer, refs, _, _ = self.stream(HOME)
        self.assertEqual(("partial_answer", {METRIC}), (answer["status"], refs), answer)
        self.assertIn(FORMULA_VALUE, answer["answer"])
        self.assertIn("尚未核实：来源表", answer["answer"])
        answer, refs, _, _ = self.stream(FORMULA)
        self.assertEqual(("answered", {METRIC}), (answer["status"], refs), answer)

    def test_business_qualifiers_and_publish_time_revocation(self):
        answer, refs, _, _ = self.stream("仅统计已取消订单的销售额怎么算？")
        self.assertEqual(("partial_answer", {METRIC}), (answer["status"], refs))
        self.assertIn(FORMULA_VALUE, answer["answer"])
        self.assertIn("限定条件的适用性", answer["answer"])
        complete = self.selector.complete_json
        def revoke(**kwargs):
            if "candidates" in kwargs["user_payload"]:
                self.authorized = False
            return complete(**kwargs)
        with patch.object(self.selector, "complete_json", side_effect=revoke):
            answer, refs, terminal, _ = self.stream(HOME)
            self.assertEqual(("retrieval_unavailable", "failed", set()), (answer["status"], terminal["status"], refs))
            self.assertNotIn(FORMULA_VALUE, answer["answer"])
        with patch.dict(os.environ, {"PUBLIC_CATALOG_PROFILE": "disabled"}):
            response = self.client.post("/api/ai/ask/stream", json={"query": HOME})
        self.assertEqual(401, response.status_code)

    def test_external_only_does_not_recover_a_formula_with_local_search(self):
        self.mode = "external"
        answer, refs, terminal, frames = self.stream(FORMULA)
        self.assertEqual(("insufficient_evidence", "not_run", set()), (answer["status"], answer["generationStatus"], refs))
        self.assertEqual("completed", terminal["status"])
        self.assertTrue(any(p["step_id"] == "indicator-evidence" and p["data"]["status"] == "unsupported" for _, p in frames))
        answer, refs, _, _ = self.stream(HOME)
        self.assertEqual("partial_answer", answer["status"])
        self.assertEqual({("table", 13, None), ("table", 19, None)}, refs)
        self.assertNotIn(FORMULA_VALUE, answer["answer"])
        self.external_failure = True
        answer, _, terminal, _ = self.stream(HOME)
        self.assertEqual(("retrieval_unavailable", "failed"), (answer["status"], terminal["status"]))
        self.local.recommend.assert_not_called()
        self.assertTrue(self.sent)

    def test_hybrid_combines_types_and_deduplicates_duplicate_remote_hits(self):
        self.mode = "hybrid"
        answer, refs, _, frames = self.stream(RESULT)
        self.assertEqual("answered", answer["status"], answer)
        self.assertEqual({METRIC, TABLE, FIELD}, refs)
        branches = {p["data"].get("providerBranch") for event, p in frames
                    if event == "step_complete" and p["step_id"].startswith("search-")}
        self.assertEqual({"external", "local"}, branches)
        self.assertTrue(self.sent)
        self.local.recommend.assert_called()

    def test_generic_definition_keeps_verified_table_explanation_in_both_modes(self):
        for mode in ("local", "external"):
            self.mode = mode
            for query in ("全渠道销售汇总日表的业务含义是什么？", "DWS_TRADE_SALES_STAT_1D 的定义是什么？"):
                with self.subTest(mode=mode, query=query):
                    answer, refs, _, frames = self.stream(query)
                    self.assertIn(TABLE, refs, answer)
                    self.assertNotIn(METRIC, refs)
                    self.assertRegex(answer["answer"], "按渠道与省份汇总|全渠道销售汇总日表")
                    self.assertFalse(any(p["step_id"] == "indicator-evidence" for _, p in frames))

    def test_formula_preserves_registered_whitespace_and_checks_original_length(self):
        value = "SUM(CASE WHEN channel = 'a  b' THEN amount ELSE 0 END)"
        self.change_catalog("UPDATE p_indicator_item SET caliber_formula="
                            "'SUM(CASE WHEN channel = ''a  b'' THEN amount ELSE 0 END)' "
                            "WHERE indicator_id='ORD00001'")
        answer, refs, _, _ = self.stream(FORMULA)
        self.assertEqual(("answered", {METRIC}), (answer["status"], refs))
        self.assertIn("\n```\n" + value + "\n```", answer["answer"])
        self.assertNotIn("'a b'", answer["answer"])
        self.assertIn(value, answer["candidates"][0]["description"])
        self.assertIn(value, self.selector.chosen[0]["description"])
        self.change_catalog("UPDATE p_indicator_item SET caliber_formula=caliber_formula || printf('%600s', ' ') "
                            "WHERE indicator_id='ORD00001'")
        answer, _, _, _ = self.stream(FORMULA)
        self.assertEqual("partial_answer", answer["status"])
        self.assertIn("尚未核实：登记公式", answer["answer"])
        self.assertNotIn(value, answer["answer"])

    def test_registered_codes_match_the_definition_caliber_and_citation(self):
        self.change_catalog(
            "UPDATE p_indicator_item SET meaning_desc='渠道 A  01 的销售额。', "
            "caliber_desc='计入 A  01，排除 A 01。' WHERE indicator_id='ORD00001'"
        )
        answer, refs, _, _ = self.stream("销售额的登记定义和统计口径是什么？")
        self.assertEqual(("answered", {METRIC}), (answer["status"], refs))
        for value in ("渠道 A  01 的销售额。", "计入 A  01，排除 A 01。"):
            self.assertIn(f"` {value} `", answer["answer"])
            self.assertIn(value, answer["candidates"][0]["description"])
            self.assertIn(value, self.selector.chosen[0]["description"])

    def test_definition_limit_counts_registered_spaces(self):
        self.change_catalog(
            "UPDATE p_indicator_item SET meaning_desc='A  01' || printf('%0495d', 1) WHERE indicator_id='ORD00001'"
        )
        query = "销售额的业务含义是什么？"
        answer, _, _, _ = self.stream(query)
        self.assertEqual("answered", answer["status"])
        self.change_catalog("UPDATE p_indicator_item SET meaning_desc=meaning_desc || '元' WHERE indicator_id='ORD00001'")
        answer, refs, _, _ = self.stream(query)
        self.assertEqual(("partial_answer", {METRIC}), (answer["status"], refs))
        self.assertIn("尚未核实：登记定义", answer["answer"])
        self.assertFalse(answer["resultsTruncated"])

    def test_spacing_cannot_hide_a_pending_basis(self):
        self.change_catalog(
            "UPDATE p_indicator_item SET meaning_desc='订单数和用户数分别统计。', "
            "caliber_desc='按订单数统计。最终口径' || printf('%40s', ' ') || '待确认。' WHERE indicator_id='ORD00001'"
        )
        answer, refs, _, _ = self.stream("销售额按订单数还是用户数统计？")
        self.assertEqual(("partial_answer", {METRIC}), (answer["status"], refs))
        self.assertIn("尚未核实：所问业务限定条件的适用性", answer["answer"])

    def test_typed_attribute_requires_the_complete_statement(self):
        query = "ORD00001 采用哪种参考标准？"
        self.selector.plans[query] = {
            "queryType": "complex", "keyConcepts": ["ORD00001"], "queries": ["ORD00001"], "supplementalQuery": None,
        }
        for expression in ("'参考标准' || char(10) || '待确认'", "'参考标准' || printf('%494s', ' ') || '待确认'"):
            with self.subTest(statement=expression):
                self.change_catalog(f"UPDATE p_indicator_item SET meaning_desc={expression} WHERE indicator_id='ORD00001'")
                answer, refs, _, _ = self.stream(query)
                self.assertIn("参考标准", self.selector.chosen[0]["description"])
                self.assertEqual(("insufficient_evidence", set()), (answer["status"], refs))
        self.change_catalog(
            "UPDATE p_indicator_item SET meaning_desc='参考标准' || char(10) || '为 G  01' WHERE indicator_id='ORD00001'"
        )
        answer, refs, _, _ = self.stream(query)
        self.assertEqual(("answered", {METRIC}), (answer["status"], refs))
        self.assertIn("参考标准 为 G  01", answer["answer"])
        self.assertIn("参考标准\n为 G  01", answer["candidates"][0]["description"])

    def test_rendered_roles_not_selection_count_determine_completeness(self):
        evidence = IndicatorAnswer(
            frozenset({"identity", "formula"}),
            (IndicatorFact("identity", METRIC, "合成指标"), IndicatorFact("formula", METRIC, "x*y" * 160)),
        )
        answer, complete = evidence.render({METRIC}, "", 250)
        self.assertFalse(complete)
        self.assertIn("尚未核实：登记公式", answer)
        self.assertNotIn("x*y", answer)
        answer, complete = evidence.render({METRIC}, "", 2000)
        self.assertTrue(complete)
        self.assertIn("x*y", answer)
        self.assertLessEqual(len(answer), 2000)

    def test_candidate_contract_keeps_parent_and_rejects_unapproved_wire_type(self):
        metadata = {"name": "synthetic", "retrievalChannels": ["exact"], "score": 1, "evidence": []}
        field = RagHttpSearchHit(entityType="field", assetId="22", fieldId="180", **metadata)
        self.assertEqual(("22", "180"), (field.asset_id, field.field_id))
        with self.assertRaises(ValueError):
            RagHttpSearchHit(entityType="indicator", assetId="ORD00001", **metadata)
        result = local_retrieval_provider.recommend("销售额", profile="strict", probe_indicator=True)
        for candidate in result.recommendations:
            self.assertEqual((candidate.asset_type, candidate.asset_id, candidate.field_id), candidate_identity(candidate))
