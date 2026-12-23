"""Local planning, source visibility and the R2 generation-boundary regression."""

import unittest
from unittest.mock import Mock

from backend.app.services.ai_ask_execution_service import _local_lookups
from backend.tests.recorded_local_handoff import recorded_local_inputs
from backend.app.services.retrieval_provider import LocalSearchProvider
from scripts.retail_eval.local_recall import replay


class LocalQueryPlanTests(unittest.TestCase):
    def test_identifiers_keep_boundaries_in_user_order(self):
        q = "比较 ASSET_21 与 STOCK_8 的 balance_due 和 net_due"
        self.assertEqual(["ASSET_21", "STOCK_8", "balance_due"], _local_lookups(q, ["无关", "due"], None))
        self.assertEqual(["balance_due"], _local_lookups("`balance_due`", [], None))
        self.assertEqual(["ASSET-001"], _local_lookups("查询 ASSET-001 API 接口路径", [], None))

    def test_explicit_plain_identifiers_are_not_collapsed_to_the_first_one(self):
        q = "sensors 表的 reading 字段是什么意思？"
        self.assertEqual(["sensors", "reading"], _local_lookups(q, ["sensors", "reading"], None))
        self.assertEqual(["sensors"], _local_lookups(q, ["sensors", "read"], None))
        self.assertEqual(["sensors"], _local_lookups(q, ["sensors", "measure"], None))

    def test_only_verbatim_concepts_in_planner_order(self):
        q = "哪个指标记录温室湿度和温室温度？"
        self.assertEqual(["温室湿度"], _local_lookups(q, ["指标", "温室产量", "温室湿度", "温室温度"], None))
        self.assertEqual([q], _local_lookups(q, ["指标", "设备"], None))

    def test_current_retrieval_against_unchanged_r2_gold(self):
        rows = replay()
        self.assertEqual(25, len(rows))
        self.assertEqual({"sales-table-2", "gross-field-2"}, {k for k, r in rows.items() if not r["pass"]})
        for name, row in rows.items():
            with self.subTest(case=name):
                self.assertLessEqual(len(row["calls"]), 3)
                for call in row["calls"]:
                    self.assertIn(call["query"], row["question"])
                    self.assertFalse(call["expandedTerms"] or call["failedGroups"])
                if row["pass"]:
                    self.assertEqual(row["required"], row["evidenceHits"])
                else:
                    self.assertFalse(row["rawHitsAtK"] or row["evidenceHits"])

    def test_only_available_edges_of_an_exact_visible_indicator_enter_the_bounded_batch(self):
        keyword, catalog = Mock(), Mock(return_value=[])
        code = "MTR_71"
        provider = LocalSearchProvider(keyword, catalog, detail_loaders={"indicator": lambda _: {
            "id": code, "sources": [
                {"assetId": 99, "fieldId": 100, "availability": "unknown"},
                {"assetId": 7, "fieldId": 11, "availability": "available"},
                {"assetId": 8, "fieldId": 12, "availability": "available"},
            ]}})
        for visible, query, follow in ((False, code, True), (True, "MTR", True), (True, code, False),
                                       (True, code, True)):
            with self.subTest(visible=visible, query=query, follow=follow):
                keyword.search.return_value = {"groups": [{"type": "indicator", "items": [{"ref": code}]}],
                                               "canReadSourceAssets": visible}
                result = provider.recommend(query, top_k=1, profile="strict", include_sources=follow)
                if visible and query == code and follow:
                    catalog.assert_called_once_with([7], {7: {11}}, profile="strict", cancel_event=None)
                    self.assertTrue(result.results_truncated)
                else:
                    catalog.assert_not_called()
                self.assertEqual(["indicator"], [r.asset_type for r in result.recommendations])
                catalog.reset_mock()

    def test_r2_recorded_plans_and_unchanged_retail_gold(self):
        with recorded_local_inputs():
            rows = replay()
        # Independently check the entities planned before any DB hit or verification.
        anchors = {
            "sales-table-2": {"销售总额", "客单价"}, "gross-field-2": {"应付总额", "全渠道销售汇总"},
            "gmv-caliber-1": {"ORD00001", "gross_sales_amount", "sales_amount"},
            "gmv-caliber-2": {"销售额", "应付", "实付"}, "daily-report-1": {"RPT_RETAIL_DAILY"},
            "daily-report-2": {"经营管理层", "全渠道零售"}, "order-api-2": {"订单", "应付"},
            "daily-gmv-lineage-1": {"RPT_RETAIL_DAILY", "ORD00001"},
            "daily-gmv-lineage-2": {"全渠道零售经营日报", "销售总额"},
        }
        self.assertEqual(25, len(rows))
        self.assertEqual(set(anchors), {name for name, row in rows.items() if row["required"]})
        for name, row in rows.items():
            with self.subTest(case=name):
                self.assertTrue(row["pass"], row)
                if name in anchors:
                    self.assertTrue(anchors[name].issubset(row["plan"]), row["plan"])
                    self.assertNotIn(row["question"], row["plan"])
                    raw = set(row["required"])
                    if name == "daily-gmv-lineage-1":
                        raw = {item for item in raw if item.startswith(("indicator/", "report/"))}
                    self.assertTrue(raw.issubset(row["rawHitsAtK"]), row["calls"])
                    self.assertEqual(row["required"], row["batchHits"])
                    self.assertEqual(row["required"], row["evidenceHits"])
