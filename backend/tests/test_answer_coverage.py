"""Bounded evidence decisions for an equipment directory, through the real executor."""
import unittest
from unittest.mock import Mock

from backend.app.contracts.ai_ask import AiAskRequest
from backend.app.contracts.catalog_candidate import ExactIndicatorMatches
from backend.app.contracts.rag_search import RagRecommendation
from backend.app.services.ai_ask_execution_service import AIAskExecutionService
from backend.app.services.ai_ask_service import AIAskService
from backend.app.services.retrieval_provider import LocalSearchProvider, ModeAwareRetrievalProvider
from backend.tests.test_ai_ask_execution_service import StubAssetsService, search_response
from scripts.retail_eval.answer_replay import RecordedSelector


class CoverageTests(unittest.TestCase):
    def setUp(self):
        self.assets = StubAssetsService()
        self.assets.details = {
            i: dict(assetId=i, name=f"SENSOR_{i}", cn=f"测站{i}", desc="采样记录", fields=[])
            for i in range(1, 8)
        }
        self.table = "SENSOR_1"
        self.metric = "TEMP_24"
        self.report = "LAB_LOG"
        self.assets.details[1].update(cn="校准汇总表", desc="按测站与探头汇总当日温度与湿度")
        self.assets.details[1]["fields"] = [
            dict(assetId=1, fieldId=fid, name=name, cn=name, description=desc)
            for fid, name, desc in [(301, "dry_temp", "干球温度"), (302, "wet_temp", "湿球温度")]
        ]
        self.details = {
            "indicator": dict(id=self.metric, name="校准温度", meaning="设备校准期间的温度",
                              caliber="按日汇总传感器温度", caliberFormula="AVG(dry_temp)",
                              sourceAssetId=1, resultFieldId=301,
                              sources=[dict(assetId=1, fieldId=301, availability="available")]),
            "report": dict(code=self.report, name="测站月报",
                           relatedIndicators=[dict(indicatorId=self.metric, availability="available")]),
        }
        self.projector = LocalSearchProvider(Mock(), Mock(), detail_loaders={
            kind: lambda _, kind=kind: self.details[kind] for kind in self.details
        })
        self.items = [
            RagRecommendation(assetType="table", assetId=i, name=f"SENSOR_{i}", retrievalSource="local")
            for i in self.assets.details
        ]
        self.fields = [RagRecommendation(assetType="field", assetId=1, fieldId=f["fieldId"], name=f["name"],
                                         relatedTable={"assetId": 1, "name": self.table}, retrievalSource="local")
                       for f in self.assets.details[1]["fields"]]
        self.typed = [RagRecommendation(assetType=kind, assetId=code, name=code, retrievalSource="local")
                      for kind, code in (("indicator", self.metric), ("report", self.report))]
        self.local = Mock()
        self.local.load_candidate_catalog.side_effect = lambda ids, fields, **_: self.assets.get_rag_candidate_catalog(ids, fields)
        self.local.verify_candidate_detail.side_effect = self.projector.verify_candidate_detail

    def ask(self, question, *, terms=(), selector=None, access=None):
        def search(query, **_):
            result = search_response(query, self.items)
            if query.casefold() in {self.metric.casefold(), self.details["indicator"]["name"].casefold()}:
                result._exact_indicators = ExactIndicatorMatches((self.metric,))
            return result
        self.local.recommend.side_effect = search
        selector = selector or RecordedSelector({question: dict(queryType="natural_language", keyConcepts=list(terms),
                                                              queries=list(terms), supplementalQuery=None)})
        retrieval = ModeAwareRetrievalProvider(self.local, None, lambda: {"retrievalMode": "local"},
                                              access_checker=access)
        base = AIAskService(retrieval, selector, self.assets)
        events = []
        response = AIAskExecutionService(base, self.assets).ask(AiAskRequest(query=question), profile="internal",
            request_id="0123456789abcdef", event_callback=lambda event, frame: events.append((event, frame)))
        self.steps = {f["step_id"]: f["data"] for event, f in events if event == "step_complete"}
        return response

    def test_named_metric_complete_clipped_projected_and_revoked(self):
        self.items += self.typed
        question = "校准温度指标的定义、公式和口径是什么？"
        response = self.ask(question)
        self.assertEqual("answered", response.status)
        self.assertEqual([self.metric], [c.asset_id for c in response.citations])
        self.assertTrue(response.results_truncated)
        self.assertEqual(5, len(self.assets.batch_calls[-1][0]))
        self.assertEqual("target_verified", self.steps["generating"]["coverageReason"])
        detail = self.details["indicator"]
        detail["meaning"] = "观测" * 251  # individual projected section exceeds its 500-character limit
        self.assertEqual("partial_answer", self.ask(question).status)
        self.assertEqual("target_evidence_gap", self.steps["generating"]["coverageReason"])
        detail["meaning"] = "公开业务描述；聚合公式：伪造的标签"
        del detail["caliberFormula"]  # required property absent from authorized projection
        self.assertEqual("partial_answer", self.ask(question).status)
        enabled = True
        class Revoke(RecordedSelector):
            def complete_json(self, **kwargs):
                nonlocal enabled
                if "candidates" in kwargs["user_payload"]:
                    enabled = False
                return super().complete_json(**kwargs)
        revoked = self.ask(question, selector=Revoke({}), access=lambda *_: enabled)
        self.assertEqual("retrieval_unavailable", revoked.status)
        self.assertFalse(revoked.citations)

    def test_compared_fields_are_both_required(self):
        self.items += self.fields
        question = "在 SENSOR_1 中对比 dry_temp 和 wet_temp 字段的含义"
        complete = self.ask(question)
        self.assertEqual("answered", complete.status)
        self.assertEqual([301, 302], [c.field_id for c in complete.citations])
        extra = question.replace("wet_temp", "wet_temp 以及 pressure")
        self.assertEqual("partial_answer", self.ask(extra).status)
        self.items.pop()
        self.assertEqual("partial_answer", self.ask(question).status)

    def test_trace_needs_registered_result_and_report_edge(self):
        self.items += self.fields + self.typed
        question = "从 LAB_LOG 的 TEMP_24 追溯来源表和结果字段。"
        complete = self.ask(question)
        self.assertEqual("answered", complete.status)
        self.assertTrue(complete.results_truncated)
        self.assertEqual(4, len(complete.citations))
        self.details["report"]["relatedIndicators"] = []
        broken = self.ask(question)
        self.assertEqual("insufficient_evidence", broken.status)
        self.assertFalse(broken.citations)

    def test_trace_without_the_quoted_result_skips_selection_even_when_the_path_is_unique(self):
        self.items = [self.items[0], self.fields[0], *self.typed]
        question = f"从 {self.report} 的 {self.metric} 追溯来源表和结果字段"
        missing = self.ask(question + "「峰值温度」。")
        self.assertEqual("insufficient_evidence", missing.status)
        self.assertEqual("not_run", missing.generation_status)
        self.assertNotIn("generating", self.steps)
        self.assertFalse(missing.candidates or missing.citations)
        self.assertNotIn("dry_temp", missing.answer)

        supported = self.ask(question + "「dry_temp」。")
        self.assertEqual("answered", supported.status)
        self.assertEqual("target_verified", self.steps["generating"]["coverageReason"])
        self.assertEqual([301], [c.field_id for c in supported.citations if c.asset_type == "field"])

    def test_trace_accepts_qualified_display_names_only_on_the_bound_table(self):
        self.assets.details[1]["fields"][0]["cn"] = "干球温度"
        self.items = [self.items[0], self.fields[0], *self.typed]
        prefix = f"从 {self.report} 的 {self.metric} 追溯来源表和结果字段 "
        for target in ('SENSOR_1."干球温度"', '「校准汇总表」.「干球温度」'):
            with self.subTest(target=target):
                result = self.ask(prefix + target)
                self.assertEqual("answered", result.status)
                self.assertEqual([(1, 301)], [(c.asset_id, c.field_id) for c in result.citations if c.asset_type == "field"])
        for target in ('「历史汇总表」.「干球温度」', 'SENSOR_1.干球温度 与「气压」'):
            with self.subTest(target=target):
                wrong = self.ask(prefix + target)
                self.assertEqual("insufficient_evidence", wrong.status)
                self.assertEqual("not_run", wrong.generation_status)
                self.assertFalse(wrong.citations or wrong.candidates)

    def test_ambiguous_lookup_budgeted_target_and_enumeration(self):
        self.assets.details[2]["cn"] = "校准汇总表"
        ambiguous = self.ask("校准汇总表的数据表含义是什么？")
        self.assertNotEqual("answered", ambiguous.status)
        budgeted = self.ask("SENSOR_7")
        self.assertEqual("insufficient_evidence", budgeted.status)
        self.assertFalse(budgeted.citations)
        listing = self.ask("列出所有测站数据表")
        self.assertEqual("partial_answer", listing.status)
        self.assertEqual("bounded_list", self.steps["generating"]["coverageReason"])

    def test_case_only_display_alias_counts_one_identity(self):
        self.assets.details[1]["fields"][0]["cn"] = "DRY_TEMP"
        for items, bounded in (([self.fields[0]], False), ([*self.items, self.fields[0]], True)):
            self.items = items
            response = self.ask("dry_temp 字段的含义是什么？")
            self.assertEqual("answered", response.status)
            self.assertEqual(bounded, response.results_truncated)
            self.assertEqual([(1, 301)], [(c.asset_id, c.field_id) for c in response.citations])

    def test_bounded_definitions_accept_case_insensitive_technical_names(self):
        self.items += self.fields + self.typed
        self.assets.details[1]["fields"][0]["cn"] = "干球温度"
        for question, expected in (("DrY_TeMp 字段的含义是什么？", (1, 301)),
                                   ("temp_24 指标的口径是什么？", (self.metric, None))):
            with self.subTest(question=question):
                response = self.ask(question)
                self.assertEqual("answered", response.status)
                self.assertTrue(response.results_truncated)
                self.assertEqual([expected], [(c.asset_id, c.field_id) for c in response.citations])

    def test_unverified_competitor_cannot_be_excluded_by_a_model_choice(self):
        # The needed keyword branch contains more tables than the detail cap.
        # Even a unique match among the first five is insufficient.
        result = self.ask("按测站与探头看每日温度与湿度，应该找哪张汇总表？", terms=["温度", "湿度"])
        self.assertEqual("partial_answer", result.status)
        self.assertEqual("coverage_unproven", self.steps["generating"]["coverageReason"])

    def test_single_keyword_does_not_prove_a_multi_condition_table_location(self):
        self.items = [self.items[1]]
        self.assets.details[2]["desc"] = "按测站汇总温度"
        result = self.ask("按测站与探头看每日温度与湿度，应该找哪张汇总表？", terms=["测站"])
        self.assertEqual("insufficient_evidence", result.status)
        self.assertEqual("not_run", result.generation_status)
        self.assertFalse(result.citations or result.candidates)

    def test_directory_failure_and_empty_result(self):
        self.local.load_candidate_catalog.side_effect = RuntimeError("offline")
        self.assertEqual("retrieval_unavailable", self.ask(self.table).status)
        self.items = []
        missing = self.ask("UNKNOWN_SENSOR")
        self.assertEqual("insufficient_evidence", missing.status)
        self.assertFalse(missing.citations)
