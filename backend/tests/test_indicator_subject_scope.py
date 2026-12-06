"""Metamorphic coverage for the registered indicator versus the scoped quantity."""

import sqlite3
import unittest
from contextlib import closing
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient

from backend.app.contracts.ai_ask import AiAskCandidate
from backend.app.contracts.catalog_candidate import IndicatorRegistration
from backend.app.contracts.rag_search import RagRecommendation, RagRecommendationsResponse
from backend.app.db.facade import get_db_profile
from backend.app.fastapi_app import create_fastapi_app
from backend.app.services.ai_ask_service import AIAskService, assets_service, local_retrieval_provider, report_service
from backend.app.services.answer_evidence import RegisteredEdges, answer_scope
from backend.app.services.rag_index_verification import IndexDecision
from backend.app.services.retrieval_provider import ModeAwareRetrievalProvider
from scripts.retail_eval.answer_replay import RecordedSelector
from scripts.retail_eval.fixtures import sqlite_catalog
from scripts.retail_eval.scoring import parse_sse


BASE_CODE = "DELIVERY_LATENCY"
BASE_NAME = "配送延迟（分钟）"
BASE_FORMULA = "AVG(delivery_seconds)"
DERIVED_CODE = "LATE_ORDER_COUNT"
DERIVED_NAME = "高延迟订单数（个）"
DERIVED_FORMULA = "COUNT(late_order_id)"
POPULATION = "仅统计配送耗时（分钟）超过30的"


def spellings(unit):
    yield ""
    yield f"（{unit}）"
    yield f"({unit})"
    yield f" （ {unit} ） "
    yield f" ( {unit} ) "


class IndicatorSubjectScopeTests(unittest.TestCase):
    def setUp(self):
        self.base = AiAskCandidate(assetType="indicator", assetId=BASE_CODE, name=BASE_CODE, displayName=BASE_NAME,
                                   matchReason="合成登记指标")
        self.derived = AiAskCandidate(
            assetType="indicator", assetId=DERIVED_CODE, name=DERIVED_CODE, displayName=DERIVED_NAME,
            matchReason="合成登记指标",
        )
        self.base._indicator_registration = IndicatorRegistration(formula=BASE_FORMULA)
        self.derived._indicator_registration = IndicatorRegistration(formula=DERIVED_FORMULA)

    def assert_formula(self, query, candidate, formula, *, qualified):
        scope = answer_scope(query, [self.base, self.derived], RegisteredEdges())
        self.assertEqual([candidate], scope.required)
        self.assertEqual([formula], [fact.value for fact in scope.indicator_answer.facts if fact.role == "formula"])
        self.assertEqual(qualified, "applicability" in scope.indicator_answer.required)

    def test_unregistered_output_quantities_do_not_bind_the_base_formula(self):
        quantities = (
            ("订单数量", "个"), ("订单计数", "次"), ("订单数", "个"),
            ("订单占比", "%"), ("订单比例", "百分比"), ("实付金额", "元"),
            ("配送耗时均值", "分钟"), ("商品总量", "件"),
        )
        for subject in (BASE_CODE, BASE_NAME):
            for quantity, unit in quantities:
                for annotation in spellings(unit):
                    query = f"{subject}{POPULATION}{quantity}{annotation}时的公式是什么？"
                    with self.subTest(query=query):
                        scope = answer_scope(query, [self.base, self.derived], RegisteredEdges())
                        self.assertFalse(scope.allowed)
                        self.assertIsNone(scope.indicator_answer)

    def test_real_conditions_and_units_do_not_change_the_registered_subject(self):
        for subject in (BASE_CODE, BASE_NAME):
            for annotation in spellings("笔"):
                for condition in ("", "（不含退款订单）", " ( 不含退款订单 ) ",
                                  "（仅限已签收或已发货的订单）", "（不含退款订单（已确认））"):
                    query = f"{subject}{POPULATION}订单{annotation}{condition}时的公式是什么？"
                    with self.subTest(query=query):
                        self.assert_formula(query, self.base, BASE_FORMULA, qualified=True)
            for qualifier in ("仅统计已签收订单时", "仅统计配送耗时（分钟）超过30且耗时高于历史均值时",
                              "仅统计配送耗时（分钟）超过30且耗时高于历史均值（分钟）时",
                              "仅统计配送耗时（分钟）超过30且订单数量高于历史订单数时",
                              "仅统计配送耗时（分钟）超过30的订单且不含退款金额时",
                              "仅统计已签收订单且不计入已取消订单的实付金额时",
                              "仅统计已签收订单且不计入已取消订单的实付金额（元）时",
                              "仅统计配送耗时（分钟）超过30的订单并按月汇总时"):
                with self.subTest(subject=subject, qualifier=qualifier):
                    self.assert_formula(f"{subject}{qualifier}的公式是什么？", self.base, BASE_FORMULA,
                                        qualified=True)

    def test_parenthetical_scope_is_evidence_and_can_leave_the_subject_ambiguous(self):
        for subject in (BASE_CODE, BASE_NAME):
            for scope in ("仅统计已签收订单数时", "仅统计已签收订单数（笔）时",
                          "仅统计不含退款订单的总金额（元）时",
                          "仅统计已签收订单或不计入已取消订单的实付金额时",
                          "仅统计已签收订单且给出不计入已取消订单的实付金额时",
                          f"{POPULATION}订单数（不含退款订单）时",
                          f"{POPULATION}订单（按数量或金额）时",
                          f"{POPULATION}订单数（个）并按月汇总时",
                          f"{POPULATION}订单数（个）且不含退款订单时",
                          f"{POPULATION}订单数（笔）或订单时",
                          f"{POPULATION}订单数（单位（个））时"):
                query = f"{subject}{scope}的公式是什么？"
                with self.subTest(query=query):
                    self.assertFalse(answer_scope(query, [self.base, self.derived], RegisteredEdges()).allowed)

    def test_registered_names_keep_parentheses_and_their_own_formulas(self):
        for candidate, name, code, formula in (
            (self.base, BASE_NAME, BASE_CODE, BASE_FORMULA),
            (self.derived, DERIVED_NAME, DERIVED_CODE, DERIVED_FORMULA),
        ):
            for subject in (name, code):
                with self.subTest(subject=subject):
                    self.assert_formula(f"{subject}的公式是什么？", candidate, formula, qualified=False)
                    self.assert_formula(f"{subject}（不含退款订单）的公式是什么？", candidate, formula,
                                        qualified=True)

        different = self.base.model_copy(update={"asset_id": "LATENCY_SECONDS", "display_name": "配送延迟（秒）"})
        different._indicator_registration = IndicatorRegistration(formula="SUM(other_seconds)")
        scope = answer_scope(f"{BASE_NAME}的公式是什么？", [self.base, different], RegisteredEdges())
        self.assertEqual([self.base], scope.required)
        self.assertEqual([BASE_FORMULA], [fact.value for fact in scope.indicator_answer.facts if fact.role == "formula"])
        nested_name = f"{BASE_NAME}的高延迟订单数（个）"
        registered_count = self.derived.model_copy(update={"display_name": nested_name})
        scope = answer_scope(f"{nested_name}的公式是什么？", [self.base, registered_count], RegisteredEdges())
        self.assertEqual([registered_count], scope.required)
        self.assertEqual([DERIVED_FORMULA], [fact.value for fact in scope.indicator_answer.facts if fact.role == "formula"])

    def test_public_remote_routes_enforce_indicator_subject_before_evidence_selection(self):
        expected = {
            f"{BASE_CODE}{POPULATION}订单数时的公式是什么？": None,
            f"{BASE_CODE}{POPULATION}订单数（个）时的公式是什么？": None,
            f"{BASE_NAME}{POPULATION}订单比例 ( % ) 时的公式是什么？": None,
            f"{BASE_NAME}{POPULATION}订单（不含退款订单）时的公式是什么？": (BASE_CODE, BASE_FORMULA, "partial_answer"),
            f"{BASE_CODE}仅统计已签收订单且不计入已取消订单的实付金额时的公式是什么？":
                (BASE_CODE, BASE_FORMULA, "partial_answer"),
            f"{DERIVED_NAME}的公式是什么？": (DERIVED_CODE, DERIVED_FORMULA, "answered"),
        }
        plan = {"queryType": "natural_language", "keyConcepts": ["配送延迟"],
                "queries": [BASE_CODE], "supplementalQuery": None}

        with sqlite_catalog(), patch.dict("os.environ", {"PUBLIC_CATALOG_PROFILE": "strict"}):
            with closing(sqlite3.connect(get_db_profile("retail_eval")["database"])) as conn, conn:
                conn.executemany(
                    """INSERT INTO p_indicator_item
                       (indicator_pk, indicator_id, indicator_name, caliber_formula,
                        dimension_code, status_code, registrar_name, registered_date)
                       VALUES (?, ?, ?, ?, 'ops', 'enabled', '合成目录', '2025-01-01')""",
                    [(9500, BASE_CODE, BASE_NAME, BASE_FORMULA), (9501, DERIVED_CODE, DERIVED_NAME, DERIVED_FORMULA)],
                )
                asset_id, table = conn.execute(
                    "SELECT asset_id, table_name FROM p_asset_table WHERE is_deleted = 'N' ORDER BY asset_id LIMIT 1"
                ).fetchone()
            external = Mock()
            external.recommend.side_effect = lambda query, **_: RagRecommendationsResponse(
                query=query, status="available", count=1, recommendations=[
                    RagRecommendation(assetType="table", assetId=asset_id, name=table, displayName=table),
                ],
            )
            with patch("backend.app.services.retrieval_provider.hybrid_index_decision",
                       return_value=IndexDecision(None, generation="fixture", recheck=lambda: None)):
                for mode in ("local", "hybrid", "external"):
                    config = {"retrievalMode": mode, "enabled": mode != "local",
                              "serviceUrl": "https://example.invalid"}
                    provider = ModeAwareRetrievalProvider(local_retrieval_provider, external, lambda: config)
                    selector = RecordedSelector({query: plan for query in expected})
                    service = AIAskService(provider, selector, assets_service, report_service)
                    with TestClient(create_fastapi_app(ai_ask_service_instance=service)) as client:
                        for route in ("/api/ai/ask/stream", "/api/ai/ask"):
                            for query, evidence in expected.items():
                                with self.subTest(mode=mode, route=route, query=query):
                                    response = client.post(route, json={"query": query, "topK": 5})
                                    self.assertEqual(200, response.status_code)
                                    if route.endswith("/stream"):
                                        frames = list(parse_sse(response.content))
                                        events = [event for event, _ in frames]
                                        self.assertEqual(["answer", "done"], events[-2:])
                                        self.assertEqual(1, events.count("answer"))
                                        self.assertEqual(1, events.count("done"))
                                        answer = frames[-2][1]["data"]["response"]
                                    else:
                                        answer = response.json()
                                    refs = [c["assetId"] for c in answer["citations"]]
                                    if evidence is None or mode == "external":
                                        self.assertEqual("insufficient_evidence", answer["status"])
                                        self.assertEqual([], refs)
                                        self.assertNotIn(BASE_FORMULA, answer["answer"])
                                        self.assertNotIn(DERIVED_FORMULA, answer["answer"])
                                        continue
                                    code, formula, status = evidence
                                    self.assertEqual(status, answer["status"])
                                    self.assertEqual([code], refs)
                                    self.assertIn(formula, answer["answer"])
                                    other_formula = DERIVED_FORMULA if code == BASE_CODE else BASE_FORMULA
                                    self.assertNotIn(other_formula, answer["answer"])
                self.assertTrue(external.recommend.called)
