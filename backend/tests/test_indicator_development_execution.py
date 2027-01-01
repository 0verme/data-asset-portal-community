"""Indicator development stream with a real Demo catalog, DB authorization and request quota."""

import json
import os
import sqlite3
import time
import tempfile
import threading
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import Mock, patch

import httpx
from fastapi.testclient import TestClient

from backend.app.application import Identity, RequestContext
from backend.app.authorization.core import AuthorizationService, AuthorizationSubject
from backend.app.authorization.repository import DatabaseAuthorizationRepository
from backend.app.contracts.indicator_development import DevelopmentPlan, IndicatorDevelopmentRequest
from backend.app.db.facade import clear_engine_cache, connect_with_profile
from backend.app.fastapi_app import create_fastapi_app
from backend.app.migrations.schema import initialize
from backend.app.services.ai_ask_worker import AIAskProcessWorker
from backend.app.services.ai_ask_service import AIAskCancelled, AIAskService
from backend.app.services.ai_llm_daily_quota import DailyLLMQuotaUnavailable, daily_llm_quota_service
from backend.app.services.ai_llm_provider import LLMProviderError, OpenAICompatibleLLMProvider
from backend.app.services.indicator_development_execution import (
    IndicatorDevelopmentExecution,
    development_access,
    development_intent,
)
from backend.app.services.indicator_development_search import IndicatorSearch
from backend.app.services.indicator_service import IndicatorDataSourceError, IndicatorService
from backend.app.services.search_hot_keyword_service import SearchHotKeywordService
from demo.seed_sqlite import seed

FIXTURE = json.loads((Path(__file__).parent / "fixtures/indicator_development_final_gate.json").read_text())
STREAM = "/api/ai/ask/stream"


def frozen_comparison(proposal):
    def role(refs):
        return {
            "advice": {
                ref["id"]: {
                    "kind": {"match": "evaluate_reuse", "conflict": "caliber_differs"}.get(
                        ref["relation"], "confirm_conditions"
                    ),
                    "evidence": {"field": ref["field"], "quote": ref["quote"]},
                }
                for ref in refs
                if ref
            }
        }

    return {
        "operands": {i["key"]: role([i["primary"], *i["related"]]) for i in proposal["items"]},
        "targets": {b["expr"]: role([b["target"]]) for b in proposal["branches"]},
    }


def sse(response):
    response.raise_for_status()
    return [
        (frame.splitlines()[0][7:], json.loads(frame.splitlines()[1][6:]))
        for frame in response.text.strip().split("\n\n")
        if frame.startswith("event: ")
    ]


class DevelopmentExecutionTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.database = root / "demo.sqlite"
        config = root / "db.yaml"
        config.write_text(f"profiles:\n  pr2:\n    type: sqlite\n    database: '{self.database}'\n")
        self.enterContext(
            patch.dict(
                os.environ,
                {
                    "ASSET_DB_PROFILE": "pr2",
                    "ASSET_DB_CONFIG_PATH": str(config),
                    "APP_ENV": "development",
                    "PUBLIC_CATALOG_PROFILE": "strict",
                    "APP_SECRET_KEY": "test-indicator-development-only",
                },
            )
        )
        self.addCleanup(clear_engine_cache)
        with closing(connect_with_profile("pr2")) as connection:
            initialize(connection, {"type": "sqlite", "database": str(self.database)}, "sqlite")
        seed(self.database)
        with closing(sqlite3.connect(self.database)) as conn, conn:
            conn.execute(
                "INSERT INTO p_ai_llm_daily_usage (scope_key,business_date,used_count) "
                "VALUES ('GLOBAL','2000-01-01',0)"
            )
        self.seed_settings_row()
        self.catalog = IndicatorService()
        self.auth = AuthorizationService(DatabaseAuthorizationRepository())
        self.identity = Identity(role="admin", user="admin")
        self.calls = []
        self.responses = []

        def reply(request):
            self.calls.append(json.loads(request.content))
            value = self.responses.pop(0)
            if callable(value):
                value = value()
            if isinstance(value, int):
                return httpx.Response(value)
            raw = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
            return httpx.Response(200, json={"choices": [{"message": {"content": raw}}]})

        self.provider = OpenAICompatibleLLMProvider(
            client=httpx.Client(transport=httpx.MockTransport(reply))
        )
        self.addCleanup(self.provider.close)
        self.service = AIAskService(Mock(), self.provider)
        app = create_fastapi_app(
            ai_ask_service_instance=self.service,
            indicator_service_instance=self.catalog,
            search_hot_keyword_service_instance=SearchHotKeywordService(),
            authorization_service_instance=self.auth,
            identity_resolver=lambda _: self.identity,
        )
        self.client = self.enterContext(TestClient(app))

    def add_rows(self, rows):
        with closing(sqlite3.connect(self.database)) as conn, conn:
            conn.executemany(
                """INSERT INTO p_indicator_item
                (indicator_id, indicator_name, meaning_desc, caliber_desc, caliber_formula, aggregation_code,
                 semantic_state, dimension_code, status_code, registrar_name, registered_date)
                VALUES (:id,:name,:meaning,:caliber,:caliberFormula,:aggregation,:semanticState,'test',
                        :status,'demo','2026-01-01')""",
                rows,
            )

    def replay_candidates(self, codes_by_role):
        """Exercise the existing comparison gates with known, sometimes misleading, candidates.

        Literal Local discovery need not return a near name. Only the candidate input
        is fixed here. Read registrations, permissions and evidence from the real DB.
        """
        page = self.catalog.get_indicator_page

        def supplied(**kwargs):
            code = codes_by_role.get(kwargs["keyword"])
            if not code:
                return page(**kwargs)
            found = page(**{**kwargs, "keyword": code})
            offered = [row for row in found["items"] if row["id"] == code]
            self.assertEqual(len(offered), 1)
            return {**found, "items": offered, "total": 1}

        self.enterContext(patch.object(self.catalog, "get_indicator_page", side_effect=supplied))

    def execute(self, query, plan, comparison=None):
        self.responses += [plan, comparison or {}]
        frames = sse(self.client.post(STREAM, json={"query": query, "intent": "indicator_development"}))
        self.assertEqual([e for e, _ in frames][-2:], ["answer", "done"])
        self.assertEqual(sum(e == "answer" for e, _ in frames), 1)
        self.assertEqual(len({d["request_id"] for _, d in frames}), 1)
        for _, frame in frames[:-2]:
            self.assertNotIn("registration", json.dumps(frame))
        response = frames[-2][1]["data"]["response"]
        terminal = frames[-1][1]["data"]
        self.assertEqual(terminal["status"], "completed", frames[-2:])
        self.assertEqual(terminal.get("reasonCode"), response["reasonCode"])
        if response["reasonCode"] is None:
            self.assertNotIn("reasonCode", terminal)
        return response

    def test_planner_example_quotes_each_named_role_and_preserves_user_input(self):
        query = "研发平均客单价，用销售额除以有效订单数"
        plan = {
            "target": "平均客单价",
            "operands": {k: {"label": name, "sourceQuote": name}
                         for k, name in zip("ab", ("销售额", "有效订单数"))},
            "expressions": ["a/b"],
        }
        result = self.execute(query, plan)
        system, user = self.calls[0]["messages"]
        self.assertEqual(json.loads(user["content"]), {"query": query})
        self.assertNotIn(query, system["content"])
        # The example is itself a well-formed plan, with no placeholder quotes.
        lines = system["content"].splitlines()
        sample = DevelopmentPlan.model_validate_json(next(line for line in lines if line.startswith("{")))
        example_input = next(line for line in lines if "假设输入" in line).split("“")[1].split("”")[0]
        self.assertIn(sample.target, example_input)
        self.assertEqual(len({sample.target, *(o.label for o in sample.operands.values())}), 3)
        for item in sample.operands.values():
            self.assertEqual(item.label, item.sourceQuote)
            self.assertIn(item.sourceQuote, example_input)
        branch = result["development"]["branches"][0]
        for key, name in zip("ab", ("销售额", "有效订单数")):
            role = branch["operands"][key]
            self.assertEqual((role["requirement"], role["sourceOffset"]), (name, query.index(name)))

    def test_plan_retry_preserves_the_example_and_requires_an_array_for_empty_conditions(self):
        query = "研发全渠道有效订单率，分子为有效订单数，分母为提交订单总数。"
        plan = {
            "target": "全渠道有效订单率",
            "conditions": [],
            "operands": {k: {"label": name, "sourceQuote": name}
                         for k, name in zip("ab", ("有效订单数", "提交订单总数"))},
            "expressions": ["a/b"],
        }
        self.responses.append({**plan, "conditions": ""})
        before = daily_llm_quota_service.snapshot().used
        result = self.execute(query, plan)
        self.assertEqual(len(self.calls), 3)
        self.assertEqual(daily_llm_quota_service.snapshot().used, before + 1)
        first, retry = [call["messages"] for call in self.calls[:2]]
        self.assertEqual(first[1], retry[1])
        self.assertTrue(retry[0]["content"].endswith(first[0]["content"]))
        self.assertIn("conditions", retry[0]["content"].splitlines()[0])
        self.assertIn("数组", retry[0]["content"].splitlines()[0])
        self.assertNotIn(query, retry[0]["content"])
        self.assertEqual(result["development"]["branches"][0]["expression"], "a/b")

    def test_planner_rejects_copied_example_and_rewritten_condition_before_search(self):
        query = "设计转化率，分子是成交人数，分母是浏览人数。只计本月。"
        plan = {
            "target": "转化率",
            "operands": {k: {"label": name, "sourceQuote": name}
                         for k, name in zip("ab", ("成交人数", "浏览人数"))},
            "expressions": ["a/b"],
        }
        self.responses += [
            {**plan, "target": "甲指标"},
            {**plan, "conditions": ["按本月计算"]},
        ]
        before = daily_llm_quota_service.snapshot().used
        with patch.object(self.catalog, "get_indicator_page") as search:
            frames = sse(self.client.post(STREAM, json={"query": query, "intent": "indicator_development"}))
        search.assert_not_called()
        self.assertEqual(len(self.calls), 2)
        self.assertEqual(daily_llm_quota_service.snapshot().used, before + 1)
        self.assertEqual(frames[-1][1]["data"]["reasonCode"], "invalid_model_output")
        self.assertNotIn("development", frames[-2][1]["data"]["response"])

    def test_final_gate_demo01_real_catalog_and_quota(self):
        record = FIXTURE["demo01"]
        plan = {
            "target": record["plan"]["target"],
            "expressions": ["a/b"],
            "operands": {
                k: {"label": term["label"], "sourceQuote": term["need"][0], "searchTerms": [term["query"]]}
                for k, term in zip("ab", record["plan"]["terms"])
            },
        }
        self.replay_candidates({plan["operands"]["a"]["label"]: "ORD00003"})
        before = daily_llm_quota_service.snapshot().used
        result = self.execute(record["q"], plan, frozen_comparison(record["proposal"]))
        self.assertEqual(daily_llm_quota_service.snapshot().used, before + 1)
        self.assertEqual(len(self.calls), 2)
        body = json.loads(self.calls[-1]["messages"][-1]["content"])
        self.assertIn("caliberSql", body["registrations"]["ORD00003"])
        branch = result["development"]["branches"][0]
        self.assertIn(
            "ORD00003",
            [
                c["registration"]["citation"]["assetId"]
                for c in branch["operands"]["a"]["match"]["candidates"]
            ],
        )
        denominator = branch["operands"]["b"]["match"]
        self.assertIn(denominator["status"], ["UNKNOWN", "NOT_FOUND"])
        self.assertEqual(denominator["search"]["directory"], "complete")

    def test_final_gate_v03_branches_and_independent_zero_policies(self):
        record = FIXTURE["v03"]
        proposal = record["proposal"]
        self.add_rows(record["registrations"].values())
        plan = {
            "target": "人均借阅册次",
            "expressions": ["a/c", "a/b"],
            "operands": {
                i["key"]: {"label": i["label"], "sourceQuote": i["spans"][0]} for i in proposal["items"]
            },
        }
        branches = self.execute(record["gold"]["q"], plan, frozen_comparison(proposal))["development"][
            "branches"
        ]
        self.assertEqual([b["expression"] for b in branches], ["a/b", "a/c"])
        self.assertEqual([b["zeroDenominator"]["status"] for b in branches], ["registered", "pending"])
        self.assertEqual(list(branches[1]["operands"]), ["a", "c"])

    def test_two_denominators_only_the_explicitly_registered_side_gets_a_reference(self):
        query = "研发平均客单价，分子为销售额，分母为有效订单数或活跃会员数。"
        plan = {
            "target": "平均客单价",
            "operands": {k: {"label": name, "sourceQuote": name}
                         for k, name in zip("abc", ("销售额", "有效订单数", "活跃会员数"))},
            "expressions": ["a / b", "a / c"],
        }
        result = self.execute(query, plan)
        self.assertEqual(len(self.calls), 2)
        first, second = result["development"]["branches"]
        self.assertEqual([b["target"]["status"] for b in (first, second)], ["UNKNOWN", "UNKNOWN"])
        self.assertEqual([b["zeroDenominator"]["status"] for b in (first, second)], ["pending", "pending"])
        for branch in (first, second):
            self.assertFalse(branch["operands"]["a"]["formula_reference"])
        self.assertFalse(second["operands"]["c"]["formula_reference"])
        operand = first["operands"]["b"]
        self.assertEqual(operand["match"]["status"], "REGISTERED")
        self.assert_order_count_reference(operand)

    def assert_order_count_reference(self, operand):
        ref, = operand["formula_reference"]
        self.assertEqual(ref["parent"]["citation"]["assetId"], "ORD00004")
        self.assertEqual(ref["part"], "denominator")
        self.assertEqual(ref["fragment"], "NULLIF(COUNT(DISTINCT order_id), 0)")
        self.assertEqual(ref["evidence"]["quote"], "有效订单数（ORD00003）")
        self.assertTrue(ref["parent"]["caliber"].startswith(ref["evidence"]["quote"], ref["evidenceOffset"]))
        self.assertTrue(ref["parent"]["caliberFormula"].startswith(ref["fragment"], ref["formulaOffset"]))

    def test_denominator_code_locates_the_registered_formula_without_recommending_reuse(self):
        for label in ("ORD00003", "有效订单数（编码 ORD00003）"):
            with self.subTest(denominator=label):
                query = f"研发平均客单价，销售额除以{label}，也可以除以活跃会员数。"
                plan = {
                    "target": "平均客单价",
                    "operands": {k: {"label": v, "sourceQuote": v}
                                 for k, v in zip("abc", ("销售额", label, "活跃会员数"))},
                    "expressions": ["a/b", "a/c"],
                }
                first, second = self.execute(query, plan)["development"]["branches"]
                leaf = first["operands"]["b"]
                candidate, = leaf["match"]["candidates"]
                self.assertEqual(candidate["registration"]["citation"]["assetId"], "ORD00003")
                self.assertEqual(candidate["advice"]["kind"], "confirm_conditions")
                self.assertIsNone(candidate["advice"]["evidence"])
                self.assert_order_count_reference(leaf)
                self.assertFalse(second["operands"]["c"]["formula_reference"])
                for branch in (first, second):
                    self.assertFalse(branch["operands"]["a"]["formula_reference"])
                    self.assertEqual(branch["target"]["status"], "UNKNOWN")
                    self.assertEqual(branch["zeroDenominator"]["status"], "pending")

    def test_gate_and_intent(self):
        for q in [
            "我要开发全渠道有效订单率，哪些底层指标可以复用？",
            "会员客单价应该如何拆解？",
            "帮我分析商品退货率需要哪些基础指标。",
            "日均存款余额增长率需要哪些底层指标？",
            "这个复合指标有没有现成的计算逻辑？",
        ]:
            self.assertTrue(development_intent(q), q)
        for q in [
            "商品退货率是什么意思？",
            "查找销售额指标",
            "查找研发费用率",
            "研发投入率是什么意思？",
            "解释这个指标的分子和分母",
            "这个字段的计算口径是什么",
            "报表目录一共有多少张报表？",
        ]:
            self.assertFalse(development_intent(q), q)
        body = {"query": "帮我拆解复合指标", "intent": "indicator_development"}
        self.set_development_enabled(False)
        self.assertEqual(self.client.post(STREAM, json=body).status_code, 403)
        self.identity = None
        with patch.dict(os.environ, {"PUBLIC_CATALOG_PROFILE": "disabled"}):
            self.assertEqual(self.client.post(STREAM, json=body).status_code, 401)
        self.assertEqual(self.client.post("/api/ai/ask", json=body).status_code, 422)
        self.assertEqual(self.calls, [])

    def test_navigation_does_not_depend_on_recommendations_or_external_enrollment(self):
        from backend.app.services.indicator_retrieval import IndicatorChannel
        app = create_fastapi_app(
            ai_ask_service_instance=self.service,
            authorization_service_instance=self.auth,
            identity_resolver=lambda _: self.identity,
            typed_indicator_search_factory=IndicatorChannel("development"),
        )
        client = self.enterContext(TestClient(app))
        def status():
            response = client.get("/api/ai/status", headers={"Prefer": "indicator-development-state"})
            self.assertEqual(response.headers["cache-control"], "private, no-store")
            self.assertIn("Prefer", response.headers["vary"])
            return response.json()

        with patch.object(IndicatorChannel, "external", return_value=True), patch.object(
            IndicatorChannel, "capability",
        ) as capability:
            for condition, expected in (
                ("not_configured", "pending"), ("unsupported", "pending"), ("unauthorized", "pending"),
                ("unavailable", "unavailable"), ("stale", "unavailable"), ("partial", "unavailable"),
                ("configured", "ready"),
            ):
                capability.return_value = condition
                data = status()
                self.assertTrue(data["indicatorDevelopmentEnabled"] and data["indicatorDevelopmentVisible"])
                self.assertEqual(data["indicatorDevelopmentState"], expected)
                self.assertEqual(data.get("indicatorDevelopment", False), expected == "ready")
                self.assertRegex(data["indicatorDevelopmentScope"], r"^signed_in:[0-9a-f]{64}$")
                if expected == "ready":
                    continue
                for query in ("拆解指标公式", "查找销售额指标"):
                    with patch("backend.app.fastapi.routers.ai_ask.ai_ask_admission.reserve") as reserve:
                        result = client.post(STREAM, json={"intent": "indicator_development", "query": query})
                        self.assertEqual(result.status_code, 403 if condition == "unauthorized" else 503)
                        reserve.assert_not_called()
            self.assertEqual(self.calls, [])
            capability.reset_mock()
            self.identity = None
            data = status()
            self.assertEqual(data["indicatorDevelopmentState"], "denied")
            self.assertFalse(data["indicatorDevelopmentVisible"])
            self.assertNotIn("indicatorDevelopmentScope", data)
            self.assertNotIn("indicatorRetrieval", data)
            capability.assert_not_called()
            self.identity = Identity(role="admin", user="admin")
            self.set_development_enabled(False)
            self.assertEqual(status()["indicatorDevelopmentState"], "disabled")
            capability.assert_not_called()

    def test_navigation_keeps_authorized_entry_when_model_configuration_is_missing(self):
        with patch.dict(os.environ, {"APP_SECRET_KEY": "different-test-root"}):
            data = self.client.get("/api/ai/status", headers={"Prefer": "indicator-development-state"}).json()
            self.assertFalse(data["enabled"])
            self.assertTrue(data["indicatorDevelopmentVisible"])
            self.assertEqual(data["indicatorDevelopmentState"], "pending")
            self.assertNotIn("indicatorDevelopment", data)

    def test_browser_capability_matches_current_database_grant_and_feature_flags(self):
        with closing(sqlite3.connect(self.database)) as conn, conn:
            conn.execute(
                "INSERT INTO p_search_hot_keyword (keyword, category) VALUES ('研发示例', 'indicator_development')"
            )

        def check(allowed):
            response = self.client.get("/api/ai/status")
            self.assertEqual(response.headers["cache-control"], "private, no-store")
            self.assertEqual(response.json().get("indicatorDevelopment", False), allowed)
            scope = response.json().get("indicatorDevelopmentScope")
            if allowed and self.identity is not None:
                self.assertRegex(scope, r"^signed_in:[0-9a-f]{64}$")
            else:
                self.assertEqual(scope, "strict" if allowed else None)
            keywords = self.client.get("/api/search/hot-keywords", params={"includeDevelopment": True})
            self.assertEqual(any(row["category"] == "indicator_development" for row in keywords.json()["items"]), allowed)
            if not allowed:
                self.assertEqual(self.client.post(STREAM, json={
                    "query": "研发有效订单率", "intent": "indicator_development",
                }).status_code, 403)
            return scope

        admin_scope = check(True)
        self.assertEqual(check(True), admin_scope)
        self.set_development_enabled(False)
        check(False)
        self.set_development_enabled(True)
        self.identity = None
        check(True)
        self.identity = Identity(role="admin", user="admin")
        with closing(sqlite3.connect(self.database)) as conn, conn:
            conn.execute("UPDATE p_admin_user SET role='maintainer' WHERE username='admin'")
        # The current role inherits indicator:read but belongs to a different scope.
        self.assertNotEqual(check(True), admin_scope)
        with patch.dict(os.environ, {"PUBLIC_CATALOG_PROFILE": "disabled"}):
            check(True)  # The public profile governs guests, not enabled signed-in users.
        with patch.object(self.auth.repository, "get_permissions", side_effect=ConnectionError):
            check(False)
        with closing(sqlite3.connect(self.database)) as conn, conn:
            conn.execute("UPDATE p_role SET enabled='N' WHERE role_code='maintainer'")
        check(False)
        self.assertEqual(self.calls, [])
        self.assertTrue(development_intent("Which underlying indicators can I reuse for the omnichannel valid order rate?"))

    def test_guest_evidence_uses_public_projection(self):
        self.identity = None
        with closing(sqlite3.connect(self.database)) as conn, conn:
            conn.execute(
                "UPDATE p_indicator_item SET caliber_desc=caliber_desc || ?, caliber_sql=? WHERE indicator_id=?",
                (" host=private-fixture password=hidden-fixture", "private SQL fixture", "ORD00003"),
            )
        q = "研发订单率，用有效订单数除以在售商品数"
        plan = {
            "target": "订单率",
            "expressions": ["a/b"],
            "operands": {
                k: {"label": label, "sourceQuote": label}
                for k, label in zip("ab", ["有效订单数", "在售商品数"])
            },
        }
        public_search = IndicatorSearch(self.catalog, "strict", lambda: None, public_only=True)
        self.assertNotIn("ORD00003", public_search.role("private-fixture", []).ids)
        self.assertNotIn("ORD00003", public_search.role("private SQL fixture", []).ids)
        result = self.execute(q, plan)
        self.assertIn("ORD00003", json.dumps(result))
        comparison = json.loads(self.calls[-1]["messages"][-1]["content"])
        self.assertIn("ORD00003", comparison["registrations"])
        for key in ("caliberSql", "resultTableName", "resultFieldName", "sources"):
            self.assertNotIn(key, comparison["registrations"]["ORD00003"])
        for secret in ("private-fixture", "hidden-fixture", "private SQL fixture"):
            self.assertNotIn(secret, json.dumps(comparison))
            self.assertNotIn(secret, json.dumps(result))

    def set_development_enabled(self, enabled):
        response = self.client.put("/api/system/ai-llm-daily-quota", json={"indicatorDevelopmentEnabled": enabled})
        self.assertEqual(response.status_code, 200, response.text)

    def seed_settings_row(self):
        config = {"enabled": True, "indicatorDevelopmentEnabled": True,
                  "baseUrl": "https://example.invalid", "model": "replay"}
        from backend.app.services.ai_credentials import _seal

        with closing(sqlite3.connect(self.database)) as conn, conn:
            conn.execute("INSERT OR REPLACE INTO p_ai_credential (kind,ciphertext) VALUES('llm',?)",
                         (_seal("llm", config["baseUrl"], "synthetic"),))
            conn.execute("INSERT INTO p_code_category (category_id,category_code,category_name,is_active)"
                         " VALUES (9001,'AI_LLM_QUOTA_CONFIG','AI settings','N')")
            conn.execute("INSERT INTO p_code_item (item_id,category_code,item_code,item_name,item_value,is_active,ext_json)"
                         " VALUES (9001,'AI_LLM_QUOTA_CONFIG','AI_LLM_DAILY_LIMIT','AI settings','50','N',?)",
                         (json.dumps(config),))

    def test_stored_switch_matrix_and_provider_readiness(self):
        body = {"intent": "indicator_development", "query": "研发有效订单率"}
        for master, child in [(False, False), (False, True), (True, False), (True, True)]:
            with self.subTest(master=master, child=child):
                update = self.client.put("/api/system/ai-llm-daily-quota", json={
                    "enabled": master, "indicatorDevelopmentEnabled": child,
                })
                self.assertEqual(update.status_code, 200, update.text)
                self.assertIs(update.json()["data"]["indicatorDevelopmentEnabled"], child)
                status = self.client.get("/api/ai/status").json()
                self.assertIs(status["enabled"], master)
                self.assertIs(status.get("indicatorDevelopment", False), master and child)
                if not (master and child):
                    self.assertEqual(self.client.post(STREAM, json=body).status_code, 403)
        with patch.dict(os.environ, {"APP_SECRET_KEY": "different-test-root"}):
            self.assertEqual(self.client.get("/api/ai/status").json(), {"enabled": False})
            self.assertEqual(self.client.post(STREAM, json=body).status_code, 403)
        self.assertEqual(self.calls, [])

    def test_deployment_stop_preserves_admin_switches_and_blocks_both_intents(self):
        url = "/api/system/ai-llm-daily-quota"
        with closing(sqlite3.connect(self.database)) as conn, conn:
            conn.execute("DELETE FROM p_code_item WHERE item_id=9001")
        self.assertEqual(self.client.get(url).json()["data"]["configurationSource"], "absent")
        with closing(sqlite3.connect(self.database)) as conn, conn:
            conn.execute("DELETE FROM p_code_category WHERE category_id=9001")
        self.seed_settings_row()
        with closing(sqlite3.connect(self.database)) as conn, conn:
            conn.execute("UPDATE p_code_item SET ext_json=NULL WHERE item_id=9001")
        self.assertEqual(self.client.get(url).json()["data"]["configurationSource"], "quota_only")
        body = {"intent": "indicator_development", "query": "研发有效订单率"}
        with patch.dict(os.environ, {"AI_LLM_FORCE_DISABLED": "true"}):
            saved = self.client.put(url, json={"enabled": True, "indicatorDevelopmentEnabled": True,
                                               "baseUrl": "https://example.invalid", "model": "replay"})
            self.assertEqual(saved.status_code, 200, saved.text)
            data = saved.json()["data"]
            self.assertTrue(data["enabled"] and data["indicatorDevelopmentEnabled"])
            self.assertEqual((data["configurationSource"], data["availability"]), ("stored", "forced_off"))
            self.assertNotIn("synthetic", saved.text)
            for value in ("true", "yes", "1", "", "typo"):
                with patch.dict(os.environ, {"AI_LLM_FORCE_DISABLED": value}):
                    self.assertEqual(self.client.get("/api/ai/status").json(), {"enabled": False})
                    self.assertEqual(self.client.post(STREAM, json=body).status_code, 403)
                    with self.assertRaises(LLMProviderError):
                        self.provider.complete_json(system_prompt="fixture", user_payload={})
            self.assertEqual(self.calls, [])
        with patch.dict(os.environ, {"AI_ASK_ENABLED": "false"}):
            restored = self.client.get("/api/ai/status").json()
            self.assertTrue(restored["enabled"] and restored["indicatorDevelopment"])
            self.responses.append({"ok": True})
            self.provider.complete_json(system_prompt="fixture", user_payload={})
        self.assertEqual(len(self.calls), 1)

    def test_spawned_ask_and_development_workers_observe_deployment_stop(self):
        url = "/api/system/ai-llm-daily-quota"
        self.assertEqual(self.client.put(url, json={"enabled": True, "indicatorDevelopmentEnabled": True}).status_code, 200)
        with patch.dict(os.environ, {"AI_LLM_FORCE_DISABLED": "true"}):
            for mode in ("ask", "development"):
                with self.subTest(mode=mode):
                    payload = {"query": "研发有效订单率"}
                    if mode == "development":
                        payload["intent"] = "indicator_development"
                    worker = AIAskProcessWorker(mode=mode, payload=payload, profile="internal",
                                                subject=AuthorizationSubject("admin", "admin"))
                    worker.start()
                    try:
                        deadline = time.monotonic() + 20
                        while time.monotonic() < deadline:
                            message = worker.get_message(timeout=0.2)
                            if message and message[0] == "result":
                                self.assertEqual(message[1]["reasonCode"], "ai_disabled")
                                break
                        else:
                            self.fail("isolated worker did not return a result")
                    finally:
                        worker.join_after_completion()
        self.assertEqual(self.calls, [])

    def test_spawned_guest_uses_only_admitted_public_profile(self):
        snapshot = daily_llm_quota_service.snapshot()
        with closing(sqlite3.connect(self.database)) as conn, conn:
            conn.execute(
                "UPDATE p_ai_llm_daily_usage SET used_count=?, business_date=?",
                (snapshot.daily_limit, snapshot.business_date),
            )
        payload = {"query": "研发有效订单率", "intent": "indicator_development"}
        for profile, reason in (("strict", "llm_daily_quota_exceeded"), ("internal", "ai_disabled")):
            with self.subTest(profile=profile):
                worker = AIAskProcessWorker(mode="development", payload=payload, profile=profile)
                worker.start()
                try:
                    deadline = time.monotonic() + 20
                    while time.monotonic() < deadline:
                        message = worker.get_message(timeout=0.2)
                        if message and message[0] == "result":
                            self.assertEqual(message[1]["reasonCode"], reason)
                            break
                    else:
                        self.fail("isolated worker did not return a result")
                finally:
                    worker.join_after_completion()
        self.assertEqual(self.calls, [])

    def test_unreadable_settings_deny_both_intents(self):
        body = {"intent": "indicator_development", "query": "研发有效订单率"}
        with patch.object(daily_llm_quota_service, "read_stored_llm_config", side_effect=DailyLLMQuotaUnavailable):
            self.assertEqual(self.client.get("/api/ai/status").json(), {"enabled": False})
            self.assertEqual(self.client.post(STREAM, json=body).status_code, 403)
        for raw in ('[]', 'null', '{', '', '{}', '{"enabled":false,"enabled":true}', '{"enabled":"true"}', '{"indicatorDevelopmentEnabled":"true"}'):
            with closing(sqlite3.connect(self.database)) as conn, conn:
                conn.execute("UPDATE p_code_item SET ext_json=? WHERE item_code='AI_LLM_DAILY_LIMIT'", (raw,))
            self.assertEqual(self.client.get("/api/ai/status").json(), {"enabled": False})
            self.assertEqual(self.client.post(STREAM, json=body).status_code, 403)
            admin = self.client.get("/api/system/ai-llm-daily-quota")
            self.assertEqual(admin.status_code, 500)
            self.assertIn("AI 配置", admin.json()["error"]["message"])
            with self.assertRaises(LLMProviderError):
                self.provider.complete_json(system_prompt="fixture", user_payload={})
        self.assertEqual(self.calls, [])

    def test_switch_off_during_model_call_withholds_result(self):
        def disable_and_reply():
            saved = self.client.put("/api/system/ai-llm-daily-quota", json={"indicatorDevelopmentEnabled": False})
            self.assertEqual(saved.status_code, 200, saved.text)
            return {"target": "订单率", "expressions": ["a/b"], "operands": {
                k: {"label": label, "sourceQuote": label} for k, label in zip("ab", ["有效订单数", "在售商品数"])
            }}
        self.responses.append(disable_and_reply)
        response = self.client.post(STREAM, json={
            "intent": "indicator_development", "query": "研发订单率，用有效订单数除以在售商品数",
        })
        frames = sse(response)
        self.assertEqual(frames[-1][1]["data"]["status"], "failed")
        self.assertNotIn("development", frames[-2][1]["data"]["response"])
        self.assertEqual(len(self.calls), 1)

    def test_ask_readiness_lost_after_plan_skips_comparison(self):
        def lose_readiness():
            self.service._rag_service.is_configured.return_value = False
            return {"target": "订单率", "expressions": ["a"], "operands": {
                "a": {"label": "有效订单数", "sourceQuote": "有效订单数"}
            }}

        self.responses.append(lose_readiness)
        frames = sse(self.client.post(STREAM, json={
            "intent": "indicator_development", "query": "研发订单率，复用有效订单数",
        }))
        self.assertEqual(frames[-1][1]["data"]["status"], "failed")
        self.assertNotIn("development", frames[-2][1]["data"]["response"])
        self.assertEqual(len(self.calls), 1)

    def test_literal_role_reuses_directory_without_expansion_or_fuzzy_scoring(self):
        for guest in (False, True):
            with self.subTest(guest=guest), patch.object(
                self.catalog, "get_indicator_page", wraps=self.catalog.get_indicator_page
            ) as page:
                search = IndicatorSearch(self.catalog, "strict", lambda: None, public_only=guest)
                # The old model fields must not trigger a second query or add an unrelated row.
                pool = search.role("有效订单数", ["商品动销率"])
                self.assertEqual(pool.ids[0], "ORD00003")
                self.assertNotIn("PRD00002", pool.ids)
                self.assertEqual(pool, search.role("有效订单数", []))
                self.assertFalse(search.role("日优惠前GMV", ["销售额"]).ids)
                self.assertEqual(search.coverage_at_publication(), "complete")
                keys = [call.kwargs["keyword"] for call in page.call_args_list]
                self.assertEqual(keys, [None] if guest else [None, "有效订单数", "日优惠前GMV"])

    def test_local_keyword_miss_cannot_recommend_a_new_alias(self):
        query = "研发新指标，日优惠前GMV除以有效订单数"
        plan = {
            "target": "新指标",
            "operands": {k: {"label": v, "sourceQuote": v} for k, v in zip("ab", ("日优惠前GMV", "有效订单数"))},
            "expressions": ["a/b"],
        }
        branch = self.execute(query, plan)["development"]["branches"][0]
        self.assertEqual(json.loads(self.calls[-1]["messages"][-1]["content"])["operandPools"]["a"], [])
        miss = branch["operands"]["a"]["match"]
        self.assertEqual((miss["status"], miss.get("suggestion")), ("UNKNOWN", None))
        self.assertEqual(branch["operands"]["b"]["match"]["status"], "REGISTERED")

    def test_partial_failure_and_truncation_preserve_exact_asset(self):
        q = "研发测试指标，有效订单数与某甲、某乙"
        plan = {
            "target": "测试指标",
            "expressions": ["a+b+c"],
            "operands": {
                k: {"label": label, "sourceQuote": label}
                for k, label in zip("abc", ["有效订单数", "某甲", "某乙"])
            },
        }
        page = self.catalog.get_indicator_page

        def with_fault(**kwargs):
            if kwargs["keyword"] == "某甲":
                raise IndicatorDataSourceError("hidden")
            result = page(**kwargs)
            if kwargs["keyword"] == "某乙":
                result["total"] += 10
            return result

        self.enterContext(patch.object(self.catalog, "get_indicator_page", side_effect=with_fault))
        b = self.execute(q, plan)["development"]["branches"][0]
        a, failed, cut = (b["operands"][k]["match"] for k in "abc")
        self.assertEqual(a["status"], "REGISTERED")
        self.assertEqual((failed["status"], failed["coverage"]), ("UNKNOWN", "retrieval_failed"))
        self.assertEqual((cut["status"], cut["coverage"]), ("UNKNOWN", "candidates_truncated"))
        self.assertTrue(cut["search"]["truncated"])

    def test_frozen_near_names_do_not_claim_an_independent_registration_in_local(self):
        record = FIXTURE["demo01"]
        plan = {
            "target": record["plan"]["target"], "expressions": ["a/b"],
            "operands": {
                k: {"label": term["label"], "sourceQuote": term["need"][0], "searchTerms": ["有效订单数"]}
                for k, term in zip("ab", record["plan"]["terms"])
            },
        }
        before = daily_llm_quota_service.snapshot().used
        branch = self.execute(record["q"], plan)["development"]["branches"][0]
        self.assertEqual(daily_llm_quota_service.snapshot().used, before + 1)
        self.assertEqual(len(self.calls), 1)
        for role in (branch["target"], *(v["match"] for v in branch["operands"].values())):
            self.assertEqual((role["status"], role["candidates"], role["suggestion"]), ("UNKNOWN", [], None))

    def test_literal_miss_and_all_queries_failed_are_distinct(self):
        q = "研发壬癸指标，甲乙与丙丁相乘"
        plan = {
            "target": "壬癸指标",
            "operands": {k: {"label": x, "sourceQuote": x} for k, x in zip("ab", ["甲乙", "丙丁"])},
            "expressions": ["a*b"],
        }
        b = self.execute(q, plan)["development"]["branches"][0]
        for role in [b["target"], *(v["match"] for v in b["operands"].values())]:
            self.assertEqual(role["search"]["directory"], "complete")
            self.assertEqual((role["status"], role["coverage"]), ("UNKNOWN", "insufficient_evidence"))
            self.assertIsNone(role["suggestion"])
        self.assertEqual(len(self.calls), 1)
        self.responses.clear()
        with patch.object(self.catalog, "get_indicator_page", side_effect=IndicatorDataSourceError("hidden")):
            b = self.execute(q, plan)["development"]["branches"][0]
        for role in [b["target"], *(v["match"] for v in b["operands"].values())]:
            self.assertEqual((role["status"], role["coverage"]), ("UNKNOWN", "retrieval_failed"))
            self.assertIsNone(role["suggestion"])

    def test_provider_errors_and_cancellation(self):
        query = "帮我拆解复合指标"
        req = {"query": query, "intent": "indicator_development"}
        before = daily_llm_quota_service.snapshot().used
        for replies, reason in [
            (["{", "{"], "invalid_model_output"),
            ([402], "llm_unavailable"),
            ([504], "llm_timeout"),
        ]:
            self.responses += replies
            frames = sse(self.client.post(STREAM, json=req))
            self.assertEqual(frames[-1][1]["data"]["status"], "failed")
            self.assertEqual(frames[-1][1]["data"]["reasonCode"], reason)
            self.assertEqual(frames[-2][1]["data"]["response"]["reasonCode"], reason)
        self.assertEqual(daily_llm_quota_service.snapshot().used, before + 3)
        signal = threading.Event()
        signal.set()
        context = RequestContext(identity=self.identity)
        with self.assertRaises(AIAskCancelled):
            IndicatorDevelopmentExecution(
                self.provider, context, self.auth, self.catalog, access=development_access(context, self.auth),
                ask_enabled=self.service.enabled,
            ).ask(
                IndicatorDevelopmentRequest(**req),
                request_id="test",
                event_callback=None,
                cancel_event=signal,
            )
        self.assertEqual(len(self.calls), 4)

    def test_synthetic_bank_grains_and_same_name_candidates(self):
        def row(code, name, caliber, status="enabled"):
            return {
                "id": code,
                "name": name,
                "meaning": caliber,
                "caliber": caliber,
                "caliberFormula": "SUM(value)",
                "aggregation": "SUM",
                "status": status,
                "semanticState": "certified",
            }

        rows = [
            row("DEMO_B1", "存款余额", "按自然日计算日均余额。"),
            row("DEMO_B2", "存款余额", "只登记月末时点余额。", "disabled"),
            row("DEMO_B3", "客户数", "按客户号去重。"),
            row("DEMO_B4", "账户数", "按账户号去重。"),
        ]
        self.add_rows(rows)
        q = "研发余额指标，存款余额须用日均余额，分别除以客户数或账户数。"
        labels = {"a": "存款余额", "b": "客户数", "c": "账户数"}
        plan = {
            "target": "余额指标",
            "operands": {k: {"label": v, "sourceQuote": v} for k, v in labels.items()},
            "expressions": ["a/b", "a/c"],
            "pending": ["grain"],
        }
        comparison = {
            "operands": {
                "a": {
                    "advice": {
                        r["id"]: {"kind": kind, "evidence": {"field": "caliber", "quote": r["caliber"]}}
                        for r, kind in zip(rows[:2], ["evaluate_reuse", "caliber_differs"])
                    }
                }
            }
        }
        result = self.execute(q, plan, comparison)["development"]
        self.assertEqual(result["pending"], ["grain"])
        for branch, denominator, code in zip(result["branches"], "bc", ["DEMO_B3", "DEMO_B4"]):
            candidates = branch["operands"]["a"]["match"]["candidates"]
            self.assertEqual(
                {c["registration"]["citation"]["assetId"] for c in candidates}, {"DEMO_B1", "DEMO_B2"}
            )
            self.assertEqual(candidates[1]["advice"]["kind"], "caliber_differs")
            self.assertEqual(
                branch["operands"][denominator]["match"]["candidates"][0]["registration"]["citation"][
                    "assetId"
                ],
                code,
            )

    def test_negation_wrong_formula_side_and_fabricated_identifiers(self):
        scope, binding = FIXTURE["boundary"][2:]
        self.add_rows([scope["registration"], binding["registration"]])
        q = "研发采样指标，" + scope["q"]
        label = "有效采样帧数"
        plan = {
            "target": "采样指标",
            "operands": {"a": {"label": label, "sourceQuote": label}},
            "expressions": ["a"],
        }
        compare = frozen_comparison(scope["proposal"])
        compare["operands"]["a"]["advice"]["FAKE_ROLE"] = compare["operands"]["a"]["advice"]["ME701"]
        compare["targets"]["a"] = {"advice": {"FAKE_TARGET": compare["operands"]["a"]["advice"]["ME701"]}}
        ref = binding["proposal"]["items"][0]["formula_reference"][0]
        compare["operands"]["a"]["formula_reference"] = [
            {"parent_id": ref["id"], "part": ref["part"], "fragment": ref["fragment"], "quote": quote}
            for quote in (ref["evidence"], label)
        ]
        result = self.execute(q, plan, compare)["development"]
        self.assertIn("北区一概不算", "".join(result["conditions"]))
        op = result["branches"][0]["operands"]["a"]
        self.assertEqual([c["advice"]["kind"] for c in op["match"]["candidates"]], ["caliber_differs"])
        self.assertEqual([r["evidence"]["quote"] for r in op["formula_reference"]], [label])
        self.assertNotIn("FAKE_", json.dumps(result))
        self.assertEqual(result["branches"][0]["target"]["status"], "UNKNOWN")

    def test_revoked_after_comparison_and_detail_failure_never_echo_stale_row(self):
        q = "研发每日指标，用有效订单数除以在售商品数"
        plan = {
            "target": "每日指标",
            "operands": {
                k: {"label": x, "sourceQuote": x} for k, x in zip("ab", ["有效订单数", "在售商品数"])
            },
            "expressions": ["a/b"],
        }

        # Modify the actual detail source between comparison and publication.
        original = self.catalog.get_indicator_detail
        blocked = set()

        def detail(code):
            if code in blocked:
                raise PermissionError("nonpublic error body")
            return original(code)

        with patch.object(self.catalog, "get_indicator_detail", side_effect=detail):
            result = self.execute(q, plan, lambda: blocked.add("ORD00003") or {})
        b = result["development"]["branches"][0]["operands"]
        self.assertEqual((b["a"]["match"]["status"], b["b"]["match"]["status"]), ("UNKNOWN", "REGISTERED"))
        self.assertNotIn("ORD00003", json.dumps(result))
        self.assertNotIn("nonpublic", json.dumps(result))

        # A changed role can still read public indicators, but cannot publish
        # results obtained under the earlier authorization snapshot.
        for role, status in (("maintainer", "ACTIVE"), ("admin", "disabled")):
            def revoke():
                with closing(sqlite3.connect(self.database)) as conn, conn:
                    conn.execute("UPDATE p_admin_user SET role=?, status=? WHERE username='admin'", (role, status))
                return {}

            self.responses += [plan, revoke]
            frames = sse(self.client.post(STREAM, json={"query": q, "intent": "indicator_development"}))
            self.assertEqual(frames[-1][1]["data"]["status"], "failed")
            self.assertNotIn("ORD00003", json.dumps(frames))
            self.assertNotIn("PRD00001", json.dumps(frames))

    def test_quota_exhausted_before_planning(self):
        snapshot = daily_llm_quota_service.snapshot()
        with closing(sqlite3.connect(self.database)) as conn, conn:
            conn.execute(
                "UPDATE p_ai_llm_daily_usage SET used_count=?, business_date=?",
                (snapshot.daily_limit, snapshot.business_date),
            )
        frames = sse(
            self.client.post(STREAM, json={"query": "研发复合指标", "intent": "indicator_development"})
        )
        self.assertEqual(frames[-1][1]["data"]["reasonCode"], "llm_daily_quota_exceeded")
        self.assertEqual(self.calls, [])

    def test_member_paid_sales_and_all_channel_registered_target(self):
        self.replay_candidates({"实付净销售额": "ORD00001"})
        q = "研发平均客单价，仅限会员，用实付净销售额除以有效订单数，要求分母为零时返回0。"
        plan = {
            "target": "平均客单价",
            "operands": {
                "a": {"label": "实付净销售额", "sourceQuote": "实付净销售额", "searchTerms": ["销售额"]},
                "b": {"label": "有效订单数", "sourceQuote": "有效订单数"},
            },
            "expressions": ["a/b"],
            "conditions": ["仅限会员"],
        }
        rows = {c: self.catalog.get_indicator_detail(c) for c in ["ORD00001", "ORD00003", "ORD00004"]}

        def proposal(code, kind):
            return {code: {"kind": kind, "evidence": {"field": "caliber", "quote": rows[code]["caliber"]}}}

        comparison = {
            "operands": {
                "a": {
                    "advice": proposal("ORD00001", "caliber_differs"),
                    "formula_reference": [
                        {
                            "parent_id": "ORD00004",
                            "part": "numerator",
                            "fragment": "SUM(paid_amount)",
                            "quote": "实付净销售额",
                        }
                    ],
                },
                "b": {"advice": proposal("ORD00003", "confirm_conditions")},
            },
            "targets": {"a/b": {"advice": proposal("ORD00004", "caliber_differs")}},
        }
        b = self.execute(q, plan, comparison)["development"]["branches"][0]
        self.assertEqual(b["target"]["candidates"][0]["registration"]["citation"]["assetId"], "ORD00004")
        self.assertEqual(b["zeroDenominator"]["status"], "conflict")
        numerator = b["operands"]["a"]
        self.assertEqual(numerator["match"]["candidates"][0]["advice"]["kind"], "caliber_differs")
        # The parenthetical comma separates this proposed excerpt from the registered division.
        self.assertEqual(numerator["formula_reference"], [])
        self.assertEqual(b["operands"]["b"]["match"]["candidates"][0]["advice"]["kind"], "confirm_conditions")

    def test_split_identifier_cannot_establish_an_indirect_match(self):
        self.replay_candidates({"支付笔数": "N01"})
        self.add_rows([{
            **FIXTURE["boundary"][0]["registration"], "id": "N01", "name": "笔数",
            "caliber": "按支付编号去重，与 N010 分开统计。", "caliberFormula": "COUNT(payment_id)",
        }])
        plan = {
            "target": "单笔均价", "expressions": ["a/b"],
            "operands": {k: {"label": name, "sourceQuote": name} for k, name in (("a", "实收额"), ("b", "支付笔数"))},
        }
        comparison = {"operands": {"b": {"advice": {"N01": {
            "kind": "evaluate_reuse", "evidence": {"field": "caliber", "quote": "N01"},
        }}}}}
        result = self.execute("研发单笔均价，实收额除以支付笔数。", plan, comparison)
        self.assertEqual(len(self.calls), 2)
        self.assertIn("N01", json.loads(self.calls[-1]["messages"][-1]["content"])["operandPools"]["b"])
        match = result["development"]["branches"][0]["operands"]["b"]["match"]
        self.assertEqual(match["status"], "UNKNOWN")
        self.assertFalse(match["candidates"])
        self.assertIsNone(match["suggestion"])

    def test_wrong_formula_code_cannot_establish_coverage_or_hide_a_valid_reference(self):
        base = FIXTURE["boundary"][0]["registration"]
        self.add_rows([
            {**base, "id": code, "name": name, "caliber": f"按实收额除以笔数（{denominator}）计算。",
             "caliberFormula": "SUM(received) / COUNT(id)", "aggregation": "RATIO"}
            for code, name, denominator in (("R01", "单笔均价", "N010"), ("R02", "新单均价", "N01"))
        ])
        full = ("笔数（N010）", "笔数（N01）")
        for label, source, quotes, expected in (
            ("N01", "N01", ("N01", "N01"), ["R02"]),
            ("N0", "N0", ("N0", "N0"), []),
            ("笔数", "笔数（编码 N01）", full, ["R02"]),
            ("笔数", "笔数（编号：N010）", full, ["R01"]),
            ("笔数", "笔数（代码 N02）", full, []),
            ("笔数", "笔数（编码 N01）", ("笔数", "笔数"), []),
        ):
            with self.subTest(source=source, quotes=quotes):
                plan = {
                    "target": "单笔均价",
                    "operands": {"a": {"label": "实收额", "sourceQuote": "实收额"},
                                 "b": {"label": label, "sourceQuote": source}},
                    "expressions": ["a/b"],
                }
                comparison = {"operands": {"b": {"formula_reference": [
                    {"parent_id": code, "part": "denominator", "quote": quote, "fragment": "COUNT(id)"}
                    for code, quote in zip(("R01", "R02"), quotes)
                ]}}}
                result = self.execute(f"研发单笔均价，实收额除以{source}。", plan, comparison)
                payload = json.loads(self.calls[-1]["messages"][-1]["content"])
                self.assertCountEqual(payload["operandPools"]["b"], ["R01", "R02"])
                leaf = result["development"]["branches"][0]["operands"]["b"]
                self.assertEqual([r["parent"]["citation"]["assetId"] for r in leaf["formula_reference"]], expected)
                self.assertEqual(leaf["match"]["status"], "UNKNOWN")
                self.assertEqual(leaf["match"]["coverage"], "insufficient_evidence")
                self.assertIsNone(leaf["match"]["suggestion"])
                self.assertFalse(leaf["match"]["candidates"])

    def test_code_label_cannot_use_a_different_operand_name_to_prove_formula_coverage(self):
        base = FIXTURE["boundary"][0]["registration"]
        parents = (("R01", "结算均价", "箱数（N01）"), ("R02", "单笔均价", "笔数（N01）"))
        self.add_rows([
            {**base, "id": code, "name": name, "caliber": f"按实收额除以{quote}计算。",
             "caliberFormula": "SUM(received) / COUNT(id)", "aggregation": "RATIO"}
            for code, name, quote in parents
        ])
        source = "笔数（编码 N01）"
        plan = {
            "target": "单笔均价", "expressions": ["a/b"],
            "operands": {"a": {"label": "实收额", "sourceQuote": "实收额"},
                         "b": {"label": "N01", "sourceQuote": source}},
        }
        comparison = {"operands": {"b": {"formula_reference": [
            {"parent_id": code, "part": "denominator", "quote": quote, "fragment": "COUNT(id)"}
            for code, _, quote in parents
        ]}}}
        result = self.execute(f"研发单笔均价，实收额除以{source}。", plan, comparison)
        self.assertEqual(len(self.calls), 2)
        pool = json.loads(self.calls[-1]["messages"][-1]["content"])["operandPools"]["b"]
        self.assertCountEqual(pool, ["R01", "R02"])
        leaf = result["development"]["branches"][0]["operands"]["b"]
        self.assertEqual([r["parent"]["citation"]["assetId"] for r in leaf["formula_reference"]], ["R02"])
        match = leaf["match"]
        self.assertEqual((match["status"], match["coverage"], match["suggestion"]),
                         ("UNKNOWN", "insufficient_evidence", None))

    def test_literal_code_cannot_be_shortened_to_a_nearby_registration(self):
        q = "研发复合指标，核验编码 ORD00001-INVALID 与有效订单数之比。"
        plan = {
            "target": "复合指标",
            "operands": {
                "a": {
                    "label": "ORD00001-INVALID",
                    "sourceQuote": "编码 ORD00001-INVALID",
                    "searchTerms": ["销售额"],
                },
                "b": {"label": "有效订单数", "sourceQuote": "有效订单数"},
            },
            "expressions": ["a/b"],
        }
        row = self.catalog.get_indicator_detail("ORD00001")
        compare = {
            "operands": {
                "a": {
                    "advice": {
                        "ORD00001": {
                            "kind": "evaluate_reuse",
                            "evidence": {"field": "caliber", "quote": row["caliber"]},
                        }
                    }
                }
            }
        }
        b = self.execute(q, plan, compare)["development"]["branches"][0]
        self.assertEqual(b["operands"]["a"]["match"]["status"], "UNKNOWN")
        self.assertFalse(b["operands"]["a"]["match"]["candidates"])
        self.assertEqual(b["operands"]["b"]["match"]["status"], "REGISTERED")

    def test_local_pair_is_exact_without_treating_parenthesized_years_or_initials_as_codes(self):
        names = {"A.12": "单笔均价", "B-13": "单笔均价（AOV）", "C_14": "单笔均价 (2026)"}
        self.add_rows([
            dict(id=code, name=name, caliber="按交易日统计。", meaning="测试口径。",
                 caliberFormula="SUM(paid) / COUNT(id)", aggregation="SUM", status="enabled",
                 semanticState="certified")
            for code, name in names.items()
        ])
        for code, name in names.items():
            label = f"{name}（{code}）" if code == "A.12" else name
            with self.subTest(label=label):
                plan = {
                    "target": label, "expressions": ["a/b"],
                    "operands": {k: {"label": v, "sourceQuote": v}
                                 for k, v in zip("ab", ("销售额", "有效订单数"))},
                }
                response = self.execute(f"研发{label}，用销售额除以有效订单数。", plan)
                target = response["development"]["branches"][0]["target"]
                self.assertEqual(target["status"], "REGISTERED")
                candidate, = target["candidates"]
                self.assertEqual(candidate["registration"]["citation"]["assetId"], code)
                self.assertEqual(candidate["advice"]["kind"], "confirm_conditions")

    def test_named_operand_codes_keep_registrations_without_accepting_comparison_keys(self):
        labels = {"a": "销售额（编码 ORD00001）", "b": "有效订单数 (编号: ORD00003)"}
        query = f"平均客单价，用{labels['a']}除以{labels['b']}。"
        plan = {
            "target": "平均客单价", "expressions": ["a/b"],
            "operands": {k: {"label": name, "sourceQuote": name} for k, name in labels.items()},
        }
        # Even a real quote under a name or placeholder is not advice for the registered code.
        comparison = {"operands": {
            k: {"advice": {key: {
                "kind": "evaluate_reuse",
                "evidence": {"field": "caliber", "quote": self.catalog.get_indicator_detail(code)["caliber"]},
            }}}
            for k, key, code in (("a", labels["a"], "ORD00001"), ("b", "目录编码", "ORD00003"))
        }}
        result = self.execute(query, plan, comparison)
        self.assertEqual((len(self.calls), result["status"]), (2, "partial_answer"))
        pools = json.loads(self.calls[-1]["messages"][-1]["content"])["operandPools"]
        for key, code in (("a", "ORD00001"), ("b", "ORD00003")):
            with self.subTest(key=key):
                self.assertIn(code, pools[key])
                leaf = result["development"]["branches"][0]["operands"][key]
                self.assertEqual(leaf["requirement"], labels[key])
                if key == "b":
                    # The registered denominator can be verified independently of the invalid advice key.
                    self.assert_order_count_reference(leaf)
                else:
                    self.assertEqual(leaf["formula_reference"], [])
                match = leaf["match"]
                self.assertEqual((match["status"], match["coverage"]), ("REGISTERED", "verification_incomplete"))
                candidate, = match["candidates"]
                self.assertEqual(candidate["registration"]["citation"]["assetId"], code)
                self.assertEqual(candidate["advice"]["kind"], "confirm_conditions")
                self.assertIsNone(candidate["advice"]["evidence"])

    def test_real_advice_or_code_only_label_cannot_override_a_qualified_name(self):
        code = "ORD00001"
        row = self.catalog.get_indicator_detail(code)
        proposed = {"advice": {code: {
            "kind": "evaluate_reuse", "evidence": {"field": "caliber", "quote": row["caliber"]},
        }}}
        pair = "净销售额（编码 ORD00001）"
        for identity in (self.identity, None):
            self.identity = identity
            for label in (pair, code):
                with self.subTest(guest=identity is None, label=label):
                    plan = {
                        "target": pair, "expressions": ["a/b"],
                        "operands": {
                            "a": {"label": label, "sourceQuote": pair},
                            "b": {"label": "有效订单数", "sourceQuote": "有效订单数"},
                        },
                    }
                    comparison = {"operands": {"a": proposed}, "targets": {"a/b": proposed}}
                    result = self.execute(f"研发{pair}，用{pair}除以有效订单数。", plan, comparison)
                    payload = json.loads(self.calls[-1]["messages"][-1]["content"])
                    self.assertIn(code, payload["targetPool"])
                    self.assertIn(code, payload["operandPools"]["a"])
                    b = result["development"]["branches"][0]
                    for match in (b["target"], b["operands"]["a"]["match"]):
                        self.assertEqual((match["status"], match["candidates"]), ("UNKNOWN", []))
                        self.assertNotEqual(match["coverage"], "complete")
                        self.assertIsNone(match["suggestion"])
                    self.assertEqual(b["operands"]["b"]["match"]["status"], "REGISTERED")

    def test_shorter_qualified_name_is_not_an_exact_target_or_operand(self):
        for marker in ("编码 ORD00001", "ORD00001"):
            label = f"销售额（{marker}）"
            for target, numerator in (("净" + label, "销售额"), ("均价", "净" + label)):
                with self.subTest(target=target, numerator=numerator):
                    clipped_target = numerator == "销售额"
                    plan = {
                        "target": label if clipped_target else target, "expressions": ["a/b"],
                        "operands": {k: {"label": v, "sourceQuote": v} for k, v in zip(
                            "ab", (numerator if clipped_target else label, "有效订单数"),
                        )},
                    }
                    branch = self.execute(
                        f"研发{target}，用{numerator}除以有效订单数。", plan,
                    )["development"]["branches"][0]
                    match = branch["target"] if clipped_target else branch["operands"]["a"]["match"]
                    self.assertEqual((match["status"], match["candidates"], match["suggestion"]), ("UNKNOWN", [], None))
                    self.assertEqual(branch["operands"]["b"]["match"]["status"], "REGISTERED")

    def test_planner_must_not_clip_a_user_qualified_registration_to_just_one_key(self):
        pair = "净销售额（编码 ORD00001）"
        for identity in (self.identity, None):
            self.identity = identity
            for short, candidate in (("ORD00001", "ORD00001"), ("净销售额", "ORD00004")):
                with self.subTest(guest=identity is None, excerpt=short):
                    row = self.catalog.get_indicator_detail(candidate)
                    proposal = {"advice": {candidate: {
                        "kind": "confirm_conditions", "evidence": {"field": "caliber", "quote": row["caliber"]},
                    }}}
                    plan = {
                        "target": short, "expressions": ["a/b"],
                        "operands": {
                            "a": {"label": short, "sourceQuote": short},
                            "b": {"label": "有效订单数", "sourceQuote": "有效订单数"},
                        },
                    }
                    comparison = {"targets": {"a/b": proposal}, "operands": {"a": proposal}}
                    result = self.execute(f"研发{pair}，用{pair}除以有效订单数。", plan, comparison)
                    b = result["development"]["branches"][0]
                    for match in (b["target"], b["operands"]["a"]["match"]):
                        self.assertEqual((match["status"], match["candidates"], match["suggestion"]),
                                         ("UNKNOWN", [], None))
                    self.assertFalse(b["operands"]["a"]["formula_reference"])
                    self.assertEqual(b["operands"]["b"]["match"]["status"], "REGISTERED")

    def test_partial_or_unquoted_identity_cannot_supply_a_registration(self):
        cases = (
            ("净销售额（编码 ORD00001）", "净销售额（编码 ORD00001）"),
            ("销售额（编码 ORD00001.2）", "销售额（编码 ORD00001.2）"),
            ("销售额（编码 ORD00001 或 编码 ORD00003）", "销售额（编码 ORD00001 或 编码 ORD00003）"),
            ("销售额（编码 ORD00001)", "销售额（编码 ORD00001)"),
            ("销售额（编码 ORD00001）除外", "销售额（编码 ORD00001）除外"),
            ("销售额（编码 ORD00001）", "优惠前金额"),
        )
        # A well-formed pair uses its complete code. Supply the wrong shorter
        # candidate even when that exact lookup would normally return nothing.
        self.replay_candidates({label: "ORD00001" for label, _ in cases} | {"ORD00001.2": "ORD00001"})
        for label, source in cases:
            with self.subTest(label=label, source=source):
                query = f"平均客单价，用{source}除以有效订单数。对照 ORD00001。"
                plan = {
                    "target": "平均客单价", "expressions": ["a/b"],
                    "operands": {
                        "a": {"label": label, "sourceQuote": source, "searchTerms": ["销售额"]},
                        "b": {"label": "有效订单数", "sourceQuote": "有效订单数"},
                    },
                }
                branch = self.execute(query, plan)["development"]["branches"][0]
                payload = json.loads(self.calls[-1]["messages"][-1]["content"])
                self.assertIn("ORD00001", payload["operandPools"]["a"])
                match = branch["operands"]["a"]["match"]
                self.assertEqual((match["status"], match["candidates"], match["suggestion"]), ("UNKNOWN", [], None))

    def test_operand_code_needs_its_own_excerpt_on_every_branch(self):
        query = "研发平均客单价，分子用编码 ORD00001，分母分别用有效订单数（ORD00003）或 MEM00002。"
        plan = {
            "target": "平均客单价",
            "operands": {
                "a": {"label": "ORD00003", "sourceQuote": "编码 ORD00001"},
                "b": {"label": "ORD00003", "sourceQuote": "有效订单数（ORD00003）"},
                "c": {"label": "MEM00002", "sourceQuote": "MEM00002"},
            },
            "expressions": ["a/b", "a/c"],
        }
        result = self.execute(query, plan)
        self.assertEqual(len(self.calls), 2)
        self.assertEqual(result["status"], "partial_answer")
        first, second = result["development"]["branches"]
        for branch, key, code in ((first, "b", "ORD00003"), (second, "c", "MEM00002")):
            numerator = branch["operands"]["a"]
            self.assertEqual(numerator["match"]["status"], "UNKNOWN")
            self.assertEqual(numerator["label"], "编码 ORD00001")
            self.assertEqual(numerator["formula_reference"], [])
            other, = branch["operands"][key]["match"]["candidates"]
            self.assertEqual(other["registration"]["citation"]["assetId"], code)

    def test_natural_measure_alias_and_explicit_ratio_operand(self):
        q = "开发支付产出指数，日优惠前GMV除以全渠道有效订单数，再乘当日商品动销率。"
        labels = dict(a="日优惠前GMV", b="全渠道有效订单数", c="当日商品动销率")
        ids = dict(a="ORD00001", b="ORD00003", c="PRD00002")
        self.replay_candidates({labels[key]: code for key, code in ids.items()})
        plan = {
            "target": "支付产出指数",
            "expressions": ["(a/b)*c"],
            "operands": {k: {"label": name, "sourceQuote": name} for k, name in labels.items()},
        }

        def compare():
            evidence = json.loads(self.calls[-1]["messages"][-1]["content"])
            result = {}
            for key, code in ids.items():
                self.assertIn(code, evidence["operandPools"][key])
                quote = evidence["registrations"][code]["caliber"]
                result[key] = {
                    "advice": {
                        code: {"kind": "confirm_conditions", "evidence": {"field": "caliber", "quote": quote}}
                    }
                }
            return {"operands": result}

        branch = self.execute(q, plan, compare)["development"]["branches"][0]
        for key, code in ids.items():
            self.assertIn(
                code,
                [
                    c["registration"]["citation"]["assetId"]
                    for c in branch["operands"][key]["match"]["candidates"]
                ],
            )

    def test_exact_name_and_id_precede_broad_keyword_limit(self):
        template = FIXTURE["boundary"][0]["registration"]
        self.add_rows(
            [
                {
                    **template,
                    "id": f"A{i:03}",
                    "name": f"参照项{i}",
                    "meaning": "此项登记提到了有效订单数和 ORD00003。",
                }
                for i in range(105)
            ]
        )
        self.assertNotIn(
            "ORD00003", {r["id"] for r in self.catalog.get_indicator_page(page_size=100)["items"]}
        )
        for identity in (self.identity, None):
            self.identity = identity
            for term in ("有效订单数", "ORD00003"):
                with self.subTest(term=term, guest=identity is None):
                    plan = {
                        "target": term,
                        "operands": {"a": {"label": term, "sourceQuote": term}},
                        "expressions": ["a"],
                    }
                    b = self.execute(f"研发测试指标，核验{term}。", plan)["development"]["branches"][0]
                    for match in (b["target"], b["operands"]["a"]["match"]):
                        self.assertIn(
                            "ORD00003", [c["registration"]["citation"]["assetId"] for c in match["candidates"]]
                        )
                        self.assertTrue(match["search"]["truncated"])
                        self.assertEqual(match["search"]["directory"], "catalog_incomplete")

        name = "Échéances clients"
        self.add_rows([{**template, "id": "ZACCESS01", "name": name}])
        public_search = IndicatorSearch(self.catalog, "strict", lambda: None, public_only=True)
        self.assertNotIn("ZACCESS01", public_search.directory.items)
        self.assertIn("ZACCESS01", public_search.role(name, ()).ids)

        # Literal rows that are removed by projection must not exhaust the
        # query budget for a differently written, visible match.
        name = "DİR: Daily returns"
        hidden_ids = {f"ZB{i:03}" for i in range(10)}
        self.add_rows([{**template, "id": code, "name": name} for code in sorted(hidden_ids)])
        self.add_rows([{**template, "id": "ZZVISIBLE", "name": name.lower()}])
        public_search = IndicatorSearch(self.catalog, "strict", lambda: None, public_only=True)
        matches = set(public_search.role(name, ()).ids)
        self.assertIn("ZZVISIBLE", matches)
        self.assertFalse(matches & hidden_ids)

    def test_sql_or_source_only_changes_invalidate_affected_role(self):
        q = "开发复合指标，用有效订单数除以在售商品数。"
        labels = {"a": "有效订单数", "b": "在售商品数"}
        plan = {
            "target": "复合指标",
            "expressions": ["a/b"],
            "operands": {k: {"label": v, "sourceQuote": v} for k, v in labels.items()},
        }
        original = self.catalog.get_indicator_detail
        for field in ("caliberSql", "resultTableName", "resultFieldName", "sources"):
            with self.subTest(field=field):
                changed = threading.Event()

                def detail(code):
                    row = original(code)
                    if code == "ORD00003" and changed.is_set():
                        row[field] = (
                            [{"availability": "available", "tableName": "updated", "fieldName": "amount"}]
                            if field == "sources"
                            else "updated"
                        )
                    return row

                with patch.object(self.catalog, "get_indicator_detail", side_effect=detail):
                    b = self.execute(q, plan, lambda: changed.set() or {})["development"]["branches"][0]
                self.assertEqual(b["operands"]["a"]["match"]["status"], "UNKNOWN")
                self.assertFalse(b["operands"]["a"]["match"]["search"]["detailsComplete"])
                self.assertEqual(b["operands"]["b"]["match"]["status"], "REGISTERED")
