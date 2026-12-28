"""Ordinary Ask SSE, signed SQLite enrollment, real mTLS export, synthetic HTTP and model."""

import json
import os
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient

from backend.app.fastapi_app import create_fastapi_app
from backend.app.services.ai_ask_service import AIAskService
from backend.app.services.ai_llm_provider import _json_system_message
from backend.app.services.rag_index_verification import current_catalog_access
from backend.app.services.retrieval_provider import ModeAwareRetrievalProvider
from backend.tests import test_indicator_development_typed as dev
from backend.tests import test_typed_indicator_snapshot as fixture
from backend.tests.test_ai_ask_execution_service import StubRagService
from backend.tests.test_indicator_development_execution import STREAM, sse

QUESTION = "SYN-A怎么算？口径是什么，从哪张表出？"
INPUTS = "SYN-A的定义是什么？用哪张表哪几个字段？"


class TypedAskTests(fixture.TypedSnapshotFixture):
    bind_authority = dev.TypedDevelopmentTests.bind_authority
    remote = dev.TypedDevelopmentTests.remote

    def setUp(self):
        super().setUp()
        self.enterContext(patch.dict(os.environ, {"APP_SECRET_KEY": "synthetic-ask-test"}))
        self.identity = self.issuer
        self.factory = Mock()
        self.searches, self.calls = [], []
        self.truncated, self.failures = set(), {}
        self.config = dev.wire.CONFIG
        self.local, self.external = StubRagService(), StubRagService()
        retrieval = ModeAwareRetrievalProvider(
            self.local, self.external, lambda: self.config, access_checker=current_catalog_access,
        )
        self.model = Mock()
        self.model.complete_json.side_effect = self.select
        self.ask = AIAskService(retrieval, self.model)
        self.client = self.app(ask_typed_indicator_search_factory=self.factory)

    def app(self, **options):
        return self.enterContext(TestClient(create_fastapi_app(
            ai_ask_service_instance=self.ask, identity_resolver=lambda _: self.identity,
            authorization_service_instance=self.authorization, **options,
        )))

    def select(self, *, stage, user_payload, **kwargs):
        self.calls.append((stage, user_payload))
        if stage == "planning":
            return json.dumps({"queryType": "natural_language", "queries": [], "keyConcepts": []})
        return json.dumps({"questionType": "general", "claims": [
            {"candidateKey": key, "relevance": "direct"} for key in user_payload["requiredKeys"]
        ]})

    def run_stream(self, question=QUESTION, expected="completed", client=None):
        self.frames = sse((client or self.client).post(STREAM, json={"query": question}))
        self.assertEqual([e for e, _ in self.frames][-2:], ["answer", "done"])
        self.assertEqual(self.frames[-1][1]["data"]["status"], expected, self.frames[-2:])
        self.assertEqual(sum(e == "answer" for e, _ in self.frames), 1)
        starts = {f["step_id"] for e, f in self.frames if e == "step_start"}
        ends = {f["step_id"] for e, f in self.frames if e in {"step_complete", "step_error"}}
        self.assertLessEqual(starts, ends)
        return self.frames[-2][1]["data"]["response"]

    def approve(self, *, mtls=False):
        if mtls:
            self.bind_authority(*self.receive(self.start()))
        else:
            # Exercise export once over mTLS. For the authorization matrix use
            # the same issuer and manifest directly without spawning a server.
            config = fixture.get_db_profile(dev.wire.PROFILE)
            projection = fixture.TypedIndicatorProjection(config, catalog_id=fixture.CATALOG, policy_file=self.policy)
            service = fixture.TypedIndicatorSnapshotService(
                self.assets, self.authorization, projection=projection, workload_id=self.issuer.user, config=config,
            )
            lease = service.issue(issuer=self.issuer, identity=self.issuer, workload_id=self.issuer.user)
            credentials = self._credentials(lease)
            page = service.read_page(**credentials)
            self.bind_authority({"binding": lease.binding}, [page], service.confirm_manifest(**credentials))
        self.hits["SYN-A"] = self.hits["合成轨道率"]

    def test_code_disambiguates_and_only_approved_facts_and_sources_are_cited(self):
        self.approve(mtls=True)
        result = self.run_stream()
        self.assertEqual(result["status"], "answered", result)
        self.assertEqual(self.searches, [("SYN-A", "/api/v2/search", self.generation)])
        table, = self.registered["tables"]
        self.assertEqual([(c["assetType"], c["assetId"]) for c in result["citations"]],
                         [("indicator", "SYN-A"), ("table", table["assetId"])])
        for text in ("A / B", fixture.ENTITY["businessScope"], table["name"]):
            self.assertIn(text, result["answer"])
        self.assertTrue(all(c["retrievalSource"] == "external" for c in result["candidates"]))
        self.assertEqual([stage for stage, _ in self.calls], ["selection"])
        roles = self.calls[0][1]["requiredIndicatorRoles"]
        self.assertEqual(roles, {"e1": "indicator", "e2": "table"})
        for stage in ("selection", "repair"):
            example = _json_system_message("instructions", stage, roles)
            self.assertEqual(len(json.loads(example.splitlines()[-1])["claims"]), len(roles))
            self.assertNotIn(table["name"], example)
            self.assertNotIn("e2", _json_system_message("instructions", stage))
        for excluded in ("private_table", "synthetic_hidden", "SYN-4", self.generation, fixture.metric_id(1)):
            self.assertNotIn(excluded, json.dumps([self.frames, self.calls]))
        self.assertFalse(self.external.calls or self.local.calls)

    def test_named_question_with_source_field_still_lacks_proven_formula_inputs(self):
        self.registered["metrics"] = self.registered["metrics"][:1]
        self.install_policy()
        self.approve()
        result = self.run_stream("合成轨道率的定义是什么？用哪张表哪几个字段？")
        self.assertEqual(result["status"], "partial_answer", result)
        self.assertIn("参与计算的字段", result["answer"])
        self.assertIn(fixture.ENTITY["definition"], result["answer"])
        self.assertEqual([item["assetType"] for item in result["citations"]], ["indicator", "table"])

    def test_named_choice_uses_the_subject_and_keeps_all_conditions_for_evidence(self):
        caliber = "按采样次数而非告警次数计算。不计入离线设备。"
        with fixture.writer(self.database) as db:
            db.execute("UPDATE dwp.p_indicator_item SET caliber_desc=? WHERE indicator_pk=1", (caliber,))
        self.registered["metrics"][0]["attributes"]["caliber"] = fixture.approval(caliber)
        self.install_policy()
        self.approve()
        question = "请问 SYN-A 指标按采样次数还是告警次数统计？离线设备计入吗？"
        answer = self.run_stream(question)
        self.assertEqual("answered", answer["status"], answer)
        self.assertIn(caliber, answer["answer"])
        self.assertEqual(["SYN-A"], [c["assetId"] for c in answer["citations"]])
        self.assertEqual([("SYN-A", "/api/v2/search", self.generation)], self.searches)
        self.assertEqual(["selection"], [stage for stage, _ in self.calls])
        self.assertEqual(question, self.calls[0][1]["query"])
        for changed in (question.replace("离线", "停机"), question.replace("采样", "有效采样")):
            result = self.run_stream(changed)
            self.assertEqual("partial_answer", result["status"], result)
            self.assertIn("适用性", result["answer"])
        self.assertFalse(self.local.calls or self.external.calls)

    def test_named_choice_cannot_select_a_namesake_or_infer_an_unapproved_registration(self):
        self.approve()
        q = "合成轨道率指标按采样次数还是告警次数计算？"
        for question in (q, q.replace("合成轨道率", "未命名比率")):
            answer = self.run_stream(question)
            self.assertEqual("insufficient_evidence", answer["status"])
            self.assertFalse(answer["citations"] or answer["candidates"])
        self.assertEqual(["合成轨道率", "未命名比率"], [s[0] for s in self.searches])
        self.assertFalse(self.calls or self.local.calls or self.external.calls)

    def test_choice_requires_explicit_metric_and_does_not_retarget_field_or_trace(self):
        from backend.app.services.indicator_answer import named_indicator_choice

        for text in ("设备按台数还是次数统计？", "设备表的字段指标按台数还是次数统计？",
                     "设备日报中的在线指标按台数还是次数统计？", "SYN-A指标按台数统计？",
                     "SYN-A和SYN-B指标按台数还是次数统计？追溯来源表。"):
            self.assertIsNone(named_indicator_choice(text), text)

    def approve_formula(self, formula="SUM(amount)", *, dependency=True):
        with fixture.writer(self.database) as db:
            db.execute("UPDATE dwp.p_indicator_item SET caliber_formula=? WHERE indicator_pk=1", (formula,))
        metric = self.registered["metrics"][0]
        metric["attributes"]["formula"] = fixture.approval(formula, *(metric["sources"] if dependency else ()))
        self.install_policy()
        self.approve()

    def test_exact_aggregate_requires_its_own_verified_input_citation(self):
        self.approve_formula("sum( amount )")
        table, = self.registered["tables"]
        field, = table["fields"]
        result = self.run_stream(INPUTS)
        self.assertEqual(result["status"], "answered", result)
        self.assertIn(f"参与计算的字段：{table['name']}.amount", result["answer"])
        self.assertNotIn("结果字段", result["answer"])
        self.assertEqual([(c["assetType"], c["assetId"], c.get("fieldId")) for c in result["citations"]],
                         [("indicator", "SYN-A", None), ("table", table["assetId"], None),
                          ("field", table["assetId"], field["fieldId"])])
        self.assertEqual(self.calls[0][1]["requiredIndicatorRoles"], {"e1": "indicator", "e2": "table", "e3": "field"})
        # The browser requires strings even without a separately approved description.
        column = next(c for c in result["candidates"] if c["assetType"] == "field")
        self.assertEqual((column["fieldName"], column["fieldDisplayName"], column["fieldDescription"]),
                         ("amount", "amount", ""))
        self.assertEqual(len(self.searches), 1)
        self.assertFalse(self.external.calls or self.local.calls)
        # The same approval does not establish a result field or justify
        # showing a field locator in response to a source-only question.
        for question in (QUESTION, "SYN-A的结果字段是什么？"):
            with self.subTest(question=question):
                answer = self.run_stream(question)
                self.assertNotIn("field", [c["assetType"] for c in answer["citations"]])
                if "结果字段" in question:
                    self.assertEqual(answer["status"], "partial_answer")

    def test_input_only_does_not_add_an_unrequested_table_claim(self):
        self.approve_formula()
        result = self.run_stream("SYN-A指标参与计算的字段是什么？")
        self.assertEqual(result["status"], "answered", result)
        self.assertEqual([c["assetType"] for c in result["citations"]], ["indicator", "field"])
        self.assertNotIn("来源表：", result["answer"])

    def test_input_without_reviewed_dependency_must_remain_a_gap(self):
        self.approve_formula(dependency=False)
        result = self.run_stream(INPUTS)
        self.assertEqual(result["status"], "partial_answer", result)
        self.assertIn("尚未核实：参与计算的字段", result["answer"])
        self.assertEqual([c["assetType"] for c in result["citations"]], ["indicator", "table"])

    def test_field_name_in_a_more_complex_or_different_formula_is_not_a_binding(self):
        for formula in ("SUM(net_amount)", "SUM(AMOUNT)", "SUM(amount) + 1", "SUM(amount) / COUNT(x)",
                        "SUM(t.amount)", "SUM('amount')", "SUM(amount) OVER ()", "COUNT(*)"):
            with self.subTest(formula=formula):
                self.approve_formula(formula)
                result = self.run_stream(INPUTS)
                self.assertEqual(result["status"], "partial_answer", result)
                self.assertEqual([c["assetType"] for c in result["citations"]], ["indicator", "table"])

    def test_missing_input_selection_is_rejected_after_one_repair(self):
        self.approve_formula()

        def omit_field(**options):
            selection = json.loads(self.select(**options))
            selection["claims"] = selection["claims"][:2]
            return json.dumps(selection)

        self.model.complete_json.side_effect = omit_field
        result = self.run_stream(INPUTS, expected="failed")
        self.assertEqual(result["reasonCode"], "invalid_citation")
        self.assertEqual([stage for stage, _ in self.calls], ["selection", "repair"])
        self.assertFalse(result["candidates"] or result["citations"])

    def test_input_rename_during_selection_invalidates_the_whole_answer(self):
        self.approve_formula()

        def rename(**options):
            selection = self.select(**options)
            with fixture.writer(self.database) as db:
                db.execute("UPDATE dwp.p_asset_field SET field_name='renamed' WHERE field_name='amount'")
            return selection

        self.model.complete_json.side_effect = rename
        result = self.run_stream(INPUTS, expected="failed")
        self.assertEqual(result["status"], "retrieval_unavailable")
        self.assertFalse(result["candidates"] or result["citations"])
        self.assertNotIn("renamed", json.dumps(self.frames))

    def test_empty_truncated_wrong_hit_and_unreturned_namesake_never_prove_absence(self):
        self.approve()
        self.hits["SYN-A"] = self.hits["SYN-2"]
        self.truncated.add("合成轨道率")
        for q in ("未登记量怎么算？", QUESTION, "合成轨道率怎么算？"):
            result = self.run_stream(q)
            self.assertEqual(result["status"], "insufficient_evidence", result)
            self.assertEqual(result["retrievalStatus"], "degraded" if q.startswith("合成轨道率") else "available")
            self.assertNotIn("不存在", result["answer"])
            self.assertFalse(result["citations"] or result["candidates"])
        self.assertFalse(self.calls or self.local.calls or self.external.calls)

    def test_generation_conflict_incomplete_and_unsupported_are_not_empty_hits(self):
        self.approve()
        for status, code in [(503, "incomplete"), (422, "unsupported_type"), (409, "generation_conflict")]:
            self.failures["SYN-A"] = status, code
            result = self.run_stream(expected="failed")
            self.assertEqual(result["reasonCode"], "retrieval_unavailable")
            self.assertFalse(result["citations"])
        self.assertFalse(self.calls or self.local.calls or self.external.calls)

    def test_guest_other_user_local_hybrid_and_development_only_keep_ordinary_paths(self):
        self.approve()
        self.run_stream(client=self.app(typed_indicator_search_factory=self.factory))
        self.run_stream("我想看每天的销售情况，应该用哪张表哪个指标？")
        self.identity = None
        self.run_stream()
        self.factory.assert_not_called()
        self._sql("UPDATE dwp.p_admin_user SET role='maintainer' WHERE username='snapshot-viewer'")
        self.identity = self.viewer
        self.run_stream()
        self.factory.assert_called_once()
        self.identity = self.issuer
        for mode, enabled in (("local", True), ("hybrid", False)):
            self.config = self.config.model_copy(update={"retrieval_mode": mode, "enabled": enabled})
            self.run_stream()
        self.config = self.config.model_copy(update={"enabled": True})
        before = len(self.external.calls), len(self.local.calls)
        unavailable = self.run_stream(expected="failed")
        self.assertEqual("retrieval_unavailable", unavailable["status"])
        self.assertFalse(unavailable["citations"])
        self.assertEqual(before, (len(self.external.calls), len(self.local.calls)))
        self.factory.assert_called_once()
        self.assertFalse(self.searches)
        self.assertTrue(self.external.calls and self.local.calls)

    def test_missing_source_selection_is_rejected_even_after_repair(self):
        self.approve()

        def incomplete(**options):
            reply = json.loads(self.select(**options))
            reply["claims"] = reply["claims"][:1]
            return json.dumps(reply)

        self.model.complete_json.side_effect = incomplete
        result = self.run_stream(expected="failed")
        self.assertEqual(result["reasonCode"], "invalid_citation")
        self.assertEqual([stage for stage, _ in self.calls], ["selection", "repair"])
        repair = self.model.complete_json.call_args.kwargs
        self.assertEqual(repair["user_payload"]["requiredIndicatorRoles"], {"e1": "indicator", "e2": "table"})
        self.assertNotIn("至少需要", repair["system_prompt"])
        self.assertFalse(result["citations"] or result["candidates"])

    def test_missing_approval_and_failed_factory_do_not_change_providers(self):
        self.factory.return_value = None
        self.run_stream(expected="failed")
        self.factory.side_effect = RuntimeError("private setup diagnostic")
        self.run_stream(expected="failed")
        self.assertNotIn("private setup diagnostic", json.dumps(self.frames))
        self.assertFalse(self.calls or self.local.calls or self.external.calls)

    def test_revoked_export_permission_refuses_before_external_request(self):
        self.approve()
        self._sql("DELETE FROM dwp.p_role_permission WHERE permission_code='metadata:read'")
        self.assertEqual(self.run_stream(expected="failed")["status"], "retrieval_unavailable")
        self.assertFalse(self.searches or self.calls or self.external.calls or self.local.calls)

    def test_revocation_during_generation_suppresses_candidates_and_citations(self):
        self.approve()

        def revoke(**options):
            response = self.select(**options)
            self._sql("DELETE FROM dwp.p_role_permission WHERE permission_code='metadata:read'")
            return response

        self.model.complete_json.side_effect = revoke
        result = self.run_stream(expected="failed")
        self.assertEqual(result["status"], "retrieval_unavailable")
        self.assertNotIn(fixture.ENTITY["name"], json.dumps(self.frames, ensure_ascii=False))
        self.assertFalse(result["citations"] or result["candidates"])

    def test_configuration_switch_before_release_invalidates_typed_evidence(self):
        self.approve()

        def disable(**options):
            response = self.select(**options)
            self.config = self.config.model_copy(update={"retrieval_mode": "hybrid"})
            return response

        self.model.complete_json.side_effect = disable
        with patch.object(self.authority, "_config_getter", lambda: self.config):
            result = self.run_stream(expected="failed")
        self.assertEqual(result["status"], "retrieval_unavailable")
        self.assertFalse(result["citations"] or result["candidates"])

    def test_unreturned_record_drift_before_invalid_selection_repair_stops_retry(self):
        self.approve()

        def drift(**options):
            self.select(**options)
            with fixture.writer(self.database) as db:
                db.execute("UPDATE dwp.p_indicator_item SET caliber_formula='changed' WHERE indicator_pk=2")
            return "{}"

        self.model.complete_json.side_effect = drift
        result = self.run_stream(expected="failed")
        self.assertEqual(result["status"], "retrieval_unavailable")
        self.assertEqual([stage for stage, _ in self.calls], ["selection"])
        self.assertFalse(result["citations"] or result["candidates"])
