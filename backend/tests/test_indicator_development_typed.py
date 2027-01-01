"""Real DAP SQLite + mTLS export, a synthetic search peer and model, and the SSE route."""

import json
import os
from threading import Event
from unittest.mock import Mock, patch

import httpx
from fastapi.testclient import TestClient

from backend.app.application import RequestContext
from backend.app.contracts.catalog_snapshot import content_hash
from backend.app.contracts.indicator_development import IndicatorDevelopmentRequest
from backend.app.contracts.typed_indicator_search import chunk_parts
from backend.app.contracts.typed_indicator_snapshot import Entity
from backend.app.fastapi_app import create_fastapi_app
from backend.app.services.ai_ask_service import AIAskCancelled
from backend.app.services.indicator_development_execution import IndicatorDevelopmentExecution, development_access
from backend.app.services.rag_search_http_client import RagSearchHttpClient
from backend.app.services.typed_indicator_search import TypedIndicatorSearch
from backend.tests import test_typed_indicator_search as wire
from backend.tests import test_typed_indicator_snapshot as fixture
from backend.tests import test_indicator_development_execution as application
from backend.tests.test_indicator_development_execution import STREAM, sse

REQUEST = {"intent": "indicator_development", "query": "研发合成轨道率，用SYN-2除以SYN-3，也可以除以未知数量"}
PLAN = {
    "target": "合成轨道率", "targetTerms": ["untrusted rewrite"],
    "expressions": ["a/b", "a/c"], "operands": {
        key: {"label": label, "sourceQuote": label, "searchTerms": ["untrusted rewrite"]}
        for key, label in zip("abc", ("SYN-2", "SYN-3", "未知数量"))
    },
}
ADVICE = {"advice": {"SYN-A": {
    "kind": "evaluate_reuse", "evidence": {"field": "meaning", "quote": fixture.ENTITY["definition"]},
}}}


def no_approved_authority():
    # A top-level factory can cross the spawn boundary. It carries no secrets.
    return None


def hit(raw):
    entity = Entity.model_validate(raw)
    chunk_id = content_hash(["indicator-chunk/1", raw["ref"], "main", 0])
    return {
        "ref": raw["ref"], "parentRef": None, "sourceVersion": raw["sourceVersion"],
        "matchedChunks": [{
            "chunkId": chunk_id, "chunkType": "main", "ordinal": 0,
            "contentHash": content_hash([chunk_id, entity.sourceVersion, chunk_parts(entity)["main", 0]]),
        }],
        "channels": ["vector"], "rank": 1, "score": 1.0,
    }


class TypedDevelopmentTests(fixture.TypedSnapshotFixture):
    def setUp(self):
        super().setUp()
        self.enterContext(patch.dict(os.environ, {"APP_SECRET_KEY": "synthetic-development-test"}))
        self.enterContext(patch(
            "backend.app.services.indicator_development_execution.get_effective_ai_llm_config",
            return_value=Mock(enabled=True, configured=True, indicator_development_enabled=True),
        ))
        self.searches = []
        self.comparisons = []
        self.failures = {}
        self.truncated = set()
        self.compare = lambda: {"targets": {"a/b": ADVICE}}
        self.ask = Mock()
        self.ask.enabled.return_value = True
        self.ask._llm_provider.complete_json.side_effect = self.model
        self.catalog = Mock()
        self.identity = self.issuer
        self.factory = Mock()
        self.client = self.enterContext(TestClient(create_fastapi_app(
            ai_ask_service_instance=self.ask, authorization_service_instance=self.authorization,
            identity_resolver=lambda _: self.identity, indicator_service_instance=self.catalog,
            typed_indicator_search_factory=self.factory,
        )))

    def model(self, *, stage, user_payload, **kwargs):
        if stage == "development_plan":
            return json.dumps(PLAN)
        self.comparisons.append(user_payload)
        return json.dumps(self.compare())

    def enroll(self):
        self.bind_authority(*self.receive(self.start()))

    def bind_authority(self, grant, pages, manifest):
        items = [item for page in pages for item in page["items"]]
        self.hits = {query: hit(item) for query, item in zip(("合成轨道率", "SYN-2", "SYN-3"), items)}
        receipt = wire.receipt_for(
            binding=grant["binding"], entityCount=len(items), coverageByType=manifest["coverageByType"],
            chunkCount=sum(len(chunk_parts(Entity.model_validate(item))) for item in items),
        )
        self.generation = receipt["indexGeneration"]
        client = RagSearchHttpClient(client=httpx.Client(transport=httpx.MockTransport(self.remote)))
        self.addCleanup(client.close)
        self.authority = TypedIndicatorSearch(
            profile=wire.PROFILE, catalog_id=fixture.CATALOG, workload_id=self.issuer.user, policy_file=self.policy,
            publication=receipt, config_getter=lambda: wire.CONFIG,
            token_getter=lambda: "synthetic-token", http_client=client,
        )
        self.factory.return_value = self.authority

    def remote(self, request):
        query = json.loads(request.content)["query"]
        self.searches.append((query, request.url.path, request.headers["If-Index-Generation"]))
        if query in self.failures:
            status, code = self.failures[query]
            return httpx.Response(status, json=dict(fixture.GOLDEN["error"], code=code))
        return httpx.Response(200, json=dict(
            fixture.GOLDEN["result"], indexGeneration=self.generation, truncated=query in self.truncated,
            results=[self.hits[query]] if query in self.hits else [],
        ))

    def run_stream(self, expected="completed"):
        frames = sse(self.client.post(STREAM, json=REQUEST))
        self.assertEqual([event for event, _ in frames][-2:], ["answer", "done"])
        self.assertEqual(frames[-1][1]["data"]["status"], expected, frames[-2:])
        self.assertEqual(sum(event == "answer" for event, _ in frames), 1)
        self.catalog.get_indicator_page.assert_not_called()
        self.catalog.get_indicator_detail.assert_not_called()
        return frames[-2][1]["data"]["response"]

    def test_target_then_each_operand_once_preserves_independent_pools_and_authority(self):
        self.enroll()
        self.truncated.add("SYN-3")
        result = self.run_stream()
        self.factory.assert_called_once_with()
        self.assertEqual(self.searches, [(q, "/api/v2/search", self.generation)
                                         for q in ("合成轨道率", "SYN-2", "SYN-3", "未知数量")])
        payload, = self.comparisons
        self.assertEqual(payload["targetPool"], ["SYN-A"])
        self.assertEqual(payload["operandPools"], {"a": ["SYN-2"], "b": ["SYN-3"], "c": []})
        self.assertFalse(payload["coverage"]["directoryComplete"])
        self.assertEqual(result["status"], "partial_answer")
        first, second = result["development"]["branches"]
        target, = first["target"]["candidates"]
        self.assertEqual(target["registration"]["citation"]["assetId"], "SYN-A")
        self.assertEqual(target["registration"]["caliberFormula"], "A / B")
        self.assertEqual(target["advice"]["kind"], "confirm_conditions")
        self.assertEqual(first["target"]["search"]["role"], "insufficient_evidence")  # same-name twin
        self.assertEqual(first["operands"]["a"]["match"]["status"], "REGISTERED")
        self.assertEqual(first["operands"]["b"]["match"]["coverage"], "candidates_truncated")
        miss = second["operands"]["c"]["match"]
        self.assertEqual((miss["status"], miss["suggestion"]), ("UNKNOWN", None))
        for forbidden in ("synthetic_hidden", "private_table", "SYN-4", self.generation, fixture.metric_id(1)):
            self.assertNotIn(forbidden, json.dumps([result, payload]))

    def test_qualified_operand_names_bind_only_inside_their_verified_role(self):
        self.enroll()
        name = fixture.ENTITY["name"]
        labels = {"a": f"{name}（代码：SYN-2）", "b": f"{name}(编码 SYN-3)", "c": f"{name}（编号 SYN-3）"}
        # All three registrations have the same name and ratio formula. The third
        # role cannot borrow SYN-3 from the second or use its own SYN-2 namesake.
        self.hits[labels["a"]] = self.hits[labels["c"]] = self.hits["SYN-2"]
        self.hits[labels["b"]] = self.hits["SYN-3"]
        self.truncated.add(labels["b"])
        query = f"研发合成轨道率，用{labels['a']}除以{labels['b']}，也可以除以{labels['c']}"
        operands = {k: {"label": s, "sourceQuote": s} for k, s in labels.items()}
        with patch.dict(REQUEST, query=query), patch.dict(PLAN, operands=operands):
            result = self.run_stream()
        self.assertEqual([q for q, _, _ in self.searches], ["合成轨道率", *labels.values()])
        payload, = self.comparisons
        self.assertEqual(payload["operandPools"], {"a": ["SYN-2"], "b": ["SYN-3"], "c": ["SYN-2"]})
        first, second = result["development"]["branches"]
        for branch, key, code in ((first, "a", "SYN-2"), (second, "a", "SYN-2"), (first, "b", "SYN-3")):
            leaf = branch["operands"][key]
            self.assertEqual(leaf["formula_reference"], [])
            self.assertEqual(leaf["match"]["status"], "REGISTERED")
            row, = leaf["match"]["candidates"]
            self.assertEqual(row["registration"]["citation"]["assetId"], code)
            self.assertEqual(row["advice"]["kind"], "confirm_conditions")
        self.assertTrue(first["operands"]["b"]["match"]["search"]["truncated"])
        other = second["operands"]["c"]["match"]
        self.assertEqual((other["status"], other["candidates"], other["suggestion"]), ("UNKNOWN", [], None))

    def paired_target(self, written, *, planned=None, advise=False):
        """The peer returns a real, same-name registration for each role."""
        label = planned or written
        query = f"研发{written}，用当日记录数除以当日样本数"
        operands = {k: {"label": v, "sourceQuote": v} for k, v in (("a", "当日记录数"), ("b", "当日样本数"))}
        self.hits[label] = self.hits["SYN-2"]
        for operand in operands.values():
            self.hits[operand["label"]] = self.hits["SYN-3"]
        self.truncated.add(label)
        if advise:
            self.compare = lambda: {"targets": {"a/b": {"advice": {
                "SYN-2": ADVICE["advice"]["SYN-A"],
            }}}}
        else:
            self.compare = lambda: {}
        with patch.dict(REQUEST, query=query), patch.dict(
            PLAN, target=label, operands=operands, expressions=["a/b"],
        ):
            frames = sse(self.client.post(STREAM, json=REQUEST))
        self.assertEqual(frames[-1][1]["data"]["status"], "completed")
        self.assertEqual([q for q, _, _ in self.searches[-3:]], [label, "当日记录数", "当日样本数"])
        self.catalog.get_indicator_page.assert_not_called()
        self.catalog.get_indicator_detail.assert_not_called()
        stages = [p["data"]["status"] for _, p in frames if p.get("step_id") == "indicator-evidence"]
        answer = frames[-2][1]["data"]["response"]
        self.assertEqual(answer["status"], "partial_answer")
        branch, = answer["development"]["branches"]
        return stages, branch["target"]

    def test_target_name_and_code_bind_the_same_returned_registration_without_model_advice(self):
        self.enroll()
        for suffix in ("（SYN-2）", " ( SYN-2 )", "（编号 SYN-2）", "(编码: SYN-2)"):
            with self.subTest(suffix=suffix):
                states, target = self.paired_target(fixture.ENTITY["name"] + suffix)
                self.assertEqual(states, ["partial"])
                self.assertEqual(target["status"], "REGISTERED")
                self.assertTrue(target["search"]["truncated"])
                self.assertEqual(target["search"]["directory"], "catalog_incomplete")
                row, = target["candidates"]
                self.assertEqual(row["registration"]["citation"]["assetId"], "SYN-2")
                self.assertEqual(row["registration"]["caliberFormula"], fixture.ENTITY["formula"])
                self.assertEqual(row["advice"]["kind"], "confirm_conditions")

    def test_a_qualified_target_cannot_discard_a_chinese_name_prefix(self):
        self.enroll()
        for suffix in ("（SYN-2）", "（编码 SYN-2）"):
            label = fixture.ENTITY["name"] + suffix
            for advise in (False, True):
                with self.subTest(label=label, advise=advise):
                    states, target = self.paired_target("净" + label, planned=label, advise=advise)
                    self.assertEqual(states, ["insufficient_evidence"])
                    self.assertEqual((target["status"], target["candidates"], target["suggestion"]), ("UNKNOWN", [], None))
            # 目标 can itself be part of a registered name, even at a clause boundary.
            states, target = self.paired_target("一个指标，目标" + label, planned=label)
            self.assertEqual((states, target["status"]), (["insufficient_evidence"], "UNKNOWN"))
            states, target = self.paired_target("一个指标，计算" + label, planned=label)
            self.assertEqual((states, target["status"]), (["partial"], "REGISTERED"))

    def test_a_name_outside_top_k_can_make_the_code_ambiguous(self):
        # SYN-2 is also an approved name outside this role's returned hits.
        with fixture.writer(self.database) as db:
            db.execute("UPDATE dwp.p_indicator_item SET indicator_name='SYN-2' WHERE indicator_pk=1")
        self.registered["metrics"][0]["attributes"]["name"] = fixture.approval("SYN-2")
        self.install_policy()
        self.enroll()
        states, target = self.paired_target(fixture.ENTITY["name"] + "（SYN-2）", advise=True)
        self.assertEqual(states, ["insufficient_evidence"])
        self.assertTrue(target["search"]["truncated"])
        self.assertEqual((target["status"], target["candidates"], target["suggestion"]), ("UNKNOWN", [], None))

    def test_conflicting_or_clipped_target_cannot_be_restored_by_a_supported_quote(self):
        self.enroll()
        name = fixture.ENTITY["name"]
        for written, planned in (
            (f"{name}（SYN-3）", None), ("不同指标（SYN-2）", None),
            (f"{name}（SYN-20）", None), (f"{name}（SYN-3）（SYN-2）", None),
            (f"{name}（SYN-2 或 SYN-3）", None), (f"{name}（SYN-2、SYN-3）", name),
            (f"{name}（编码 SYN-2 或编号 SYN-3）", "SYN-2"),
            (f"{name}（SYN-2）（SYN-3）", f"{name}（SYN-2）"),
            (f"{name}（SYN-3）", name), ("不同指标（SYN-2）", "SYN-2"),
        ):
            with self.subTest(written=written, planned=planned):
                _, target = self.paired_target(written, planned=planned, advise=True)
                self.assertEqual(target["status"], "UNKNOWN")
                self.assertFalse(target["candidates"])
                self.assertIsNone(target["suggestion"])

    def test_code_only_label_cannot_discard_conflicting_name_from_the_operand(self):
        del self.registered["metrics"][1]["attributes"]["formula"]
        self.install_policy()
        self.enroll()
        source = "另一笔数（代码 SYN-2）"
        with patch.dict(PLAN["operands"]["a"], sourceQuote=source), patch.dict(
            REQUEST, query=REQUEST["query"].replace("SYN-2", source)
        ):
            result = self.run_stream()
        self.assertEqual(self.comparisons[0]["operandPools"]["a"], ["SYN-2"])
        for branch in result["development"]["branches"]:
            match = branch["operands"]["a"]["match"]
            self.assertEqual((match["status"], match["candidates"], match["suggestion"]), ("UNKNOWN", [], None))

    def test_verified_code_for_another_operand_cannot_replace_the_quoted_code(self):
        # Project SYN-3 as an independent operand without the fixture's shared ratio formula.
        del self.registered["metrics"][2]["attributes"]["formula"]
        self.install_policy()
        self.enroll()
        with patch.dict(PLAN["operands"]["a"], label="SYN-3"):
            result = self.run_stream()
        self.assertEqual([q for q, _, _ in self.searches], ["合成轨道率", "SYN-3", "SYN-3", "未知数量"])
        first, second = result["development"]["branches"]
        for branch in (first, second):
            leaf = branch["operands"]["a"]
            self.assertEqual((leaf["label"], leaf["match"]["status"]), ("SYN-2", "UNKNOWN"))
            self.assertEqual(leaf["match"]["candidates"], [])
        other, = first["operands"]["b"]["match"]["candidates"]
        self.assertEqual(other["registration"]["citation"]["assetId"], "SYN-3")

    def test_empty_partial_unsupported_and_unavailable_never_backfill_or_prove_absence(self):
        self.enroll()
        self.hits.clear()
        self.failures = {"SYN-2": (503, "incomplete"), "SYN-3": (422, "unsupported_type"),
                         "未知数量": (503, "unavailable")}
        result = self.run_stream()
        first, second = result["development"]["branches"]
        self.assertEqual(first["target"]["status"], "UNKNOWN")
        self.assertEqual(first["operands"]["a"]["match"]["coverage"], "catalog_incomplete")
        self.assertTrue(first["operands"]["b"]["match"]["search"]["queryFailed"])
        self.assertEqual(second["operands"]["c"]["match"]["coverage"], "retrieval_failed")
        self.assertNotIn("NOT_FOUND", json.dumps(result))
        self.assertFalse(self.comparisons)
        self.assertEqual(result["reasonCode"], "retrieval_unavailable")
        self.failures = {"SYN-2": (422, "unsupported_type")}
        self.assertEqual(self.run_stream()["reasonCode"], "retrieval_disabled")

    def test_only_all_healthy_empty_roles_are_empty_and_all_503_incomplete_fail(self):
        self.enroll()
        for expected_state in ("partial", "empty", "unavailable"):
            if expected_state == "empty":
                self.hits.clear()
            if expected_state == "unavailable":
                self.failures = {k: (503, "incomplete") for k in ("合成轨道率", "SYN-2", "SYN-3", "未知数量")}
            frames = sse(self.client.post(STREAM, json=REQUEST))
            states = [p["data"]["status"] for _, p in frames if p.get("step_id") == "indicator-evidence"]
            self.assertEqual(states, [expected_state])
            if expected_state == "unavailable":
                self.assertEqual(frames[-1][1]["data"]["status"], "failed")
                response = frames[-2][1]["data"]["response"]
                self.assertEqual(response["status"], "retrieval_unavailable")
                self.assertFalse(response["citations"])
        self.catalog.get_indicator_page.assert_not_called()

    def test_comparison_cannot_expand_the_approved_pool_or_rebind_an_operand(self):
        self.enroll()
        self.compare = lambda: {"operands": {"c": ADVICE, "a": {"advice": {"SYN-4": ADVICE["advice"]["SYN-A"]}}}}
        result = self.run_stream()
        self.assertNotIn("SYN-4", json.dumps(result))
        second = result["development"]["branches"][1]
        self.assertEqual(second["operands"]["c"]["match"]["candidates"], [])
        self.assertEqual(second["operands"]["c"]["match"]["status"], "UNKNOWN")

    def test_revocation_during_comparison_blocks_release_and_fences_receipt(self):
        self.enroll()

        def revoke():
            self._sql("DELETE FROM dwp.p_role_permission WHERE permission_code='metadata:read'")
            return {"targets": {"a/b": ADVICE}}

        self.compare = revoke
        self.assertNotIn("development", self.run_stream("failed"))
        self._sql("INSERT INTO dwp.p_role_permission VALUES ('maintainer','metadata:read')")
        retired = self.run_stream("failed")
        self.assertEqual(retired["reasonCode"], "retrieval_unavailable")
        self.assertNotIn("development", retired)
        self.assertFalse(retired["citations"] or retired["candidates"])
        self.assertEqual(len(self.searches), 4)
        self.assertEqual(len(self.comparisons), 1)

    def test_formula_drift_before_invalid_model_retry_withholds_old_evidence(self):
        self.enroll()

        def drift():
            with fixture.writer(self.database) as db:
                db.execute("UPDATE dwp.p_indicator_item SET caliber_formula='changed' WHERE indicator_pk=2")
            return {"unexpected": "invalid comparison"}

        self.compare = drift
        result = self.run_stream("failed")
        self.assertNotIn("development", result)
        self.assertEqual(result["reasonCode"], "asset_verification_unavailable")
        self.assertEqual(len(self.comparisons), 1)

    def test_cancellation_stops_further_roles(self):
        self.enroll()
        context = RequestContext(identity=self.issuer)
        execution = IndicatorDevelopmentExecution(
            self.ask._llm_provider, context, self.authorization, self.catalog,
            access=development_access(context, self.authorization), ask_enabled=self.ask.enabled,
            typed_search_factory=self.factory,
        )
        cancelled = Event()
        discover = self.authority.discover

        def stop(*args, **kwargs):
            result = discover(*args, **kwargs)
            cancelled.set()
            return result

        with patch.object(self.authority, "discover", side_effect=stop), self.assertRaises(AIAskCancelled):
            execution.ask(IndicatorDevelopmentRequest.model_validate(REQUEST), request_id="test",
                          event_callback=lambda *_: None, cancel_event=cancelled)
        self.assertEqual(len(self.searches), 1)
        self.assertFalse(self.comparisons)

    def test_unapproved_factory_and_anonymous_sessions_do_not_use_the_directory(self):
        self.factory.side_effect = RuntimeError("private setup error")
        self.assertNotIn("private setup error", json.dumps(self.run_stream("failed")))
        self.identity = None
        self.assertNotIn("indicatorDevelopment", self.client.get("/api/ai/status").json())
        self.assertEqual(self.client.post(STREAM, json=REQUEST).status_code, 403)
        self.factory.assert_called_once_with()
        self.ask._llm_provider.complete_json.assert_not_called()

    def test_default_isolated_worker_keeps_the_opt_in_route_when_approval_is_missing(self):
        application.DevelopmentExecutionTests.seed_settings_row(self)
        with TestClient(create_fastapi_app(
            authorization_service_instance=self.authorization, identity_resolver=lambda _: self.issuer,
            typed_indicator_search_factory=no_approved_authority,
        )) as client:
            frames = sse(client.post(STREAM, json=REQUEST))
        self.assertEqual([event for event, _ in frames], ["answer", "done"])
        self.assertEqual(frames[-1][1]["data"]["status"], "failed")
        self.assertEqual(frames[-2][1]["data"]["response"]["reasonCode"], "asset_verification_unavailable")
