"""Application admission, returned proof binding and literal materialization over SQLite."""

from __future__ import annotations

import json
import os
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from unittest.mock import Mock, patch

import httpx

from backend.app.authorization.core import AuthorizationSubject
from backend.app.contracts.ai_ask import AiAskRequest, AiAskStreamRequest
from backend.app.contracts.catalog_snapshot import canonical_bytes, content_hash
from backend.app.contracts.rag_search import RagSearchConfig
from backend.app.contracts.typed_business import PROTOCOL, TEMPLATE
from backend.app.services import business_search
from backend.app.services.ai_ask_execution_service import AIAskExecutionService
from backend.app.services.ai_ask_service import AIAskService
from backend.app.services.business_projection import Denied
from backend.app.services.rag_search_http_client import RagSearchHttpClient
from backend.app.services.retrieval_provider import ModeAwareRetrievalProvider
from backend.tests.test_business_projection import BusinessFixture, INSERT, PROFILE, writer

OWNER = AuthorizationSubject("snapshot-owner", "maintainer")
QUESTION = "报表 月面观测日报 的用途是什么？"
SERVICE = RagSearchConfig(enabled=True, retrievalMode="external", serviceUrl="http://127.0.0.1:15400")
SELECTION = '{"questionType":"general","claims":[{"candidateKey":"e1","relevance":"direct"}]}'


def external_plan(provider, subject=OWNER):
    router = ModeAwareRetrievalProvider(
        Mock(), provider, lambda: SERVICE.model_dump(by_alias=True),
    )
    return router.for_question("internal", subject)


class BusinessSearchTests(BusinessFixture):
    def setUp(self):
        super().setUp()
        self.enterContext(patch.dict(os.environ, {"DAP_BUSINESS_SEARCH_DIR": str(self.root)}))
        self.enterContext(patch.object(business_search, "_config", return_value=SERVICE))
        self.enterContext(patch.object(business_search, "RagSearchHttpClient", side_effect=self.client))
        self.token = "test-business-" + "b" * 32
        token = self.directory / "service.token"
        token.write_text(self.token)
        token.chmod(0o600)
        self.release()
        self.transport = []
        self.change = None
        self.model = Mock()
        self.model.complete_json.return_value = SELECTION
        self.execution = AIAskExecutionService(AIAskService(Mock(), self.model), self.assets)
        self.steps = []

    def release(self, *, ttl=180):
        issued = datetime.now(UTC).replace(microsecond=0)
        self.facts = self.current()
        binding = dict(
            self.facts.binding, grantId="a" * 32, issuedAt=issued.strftime("%Y-%m-%dT%H:%M:%SZ"),
            expiresAt=(issued + timedelta(seconds=ttl)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        )
        publication = dict(
            kind="publication", protocol=PROTOCOL, binding=binding, templateVersion=TEMPLATE,
            modelRevision="1" * 64, artifactDigest="2" * 64, entityCount=len(self.facts.items),
            coverageByType=self.facts.coverage,
            chunkCount=sum(1 + int(i.summary is not None) for i in self.facts.items),
        )
        self.generation = content_hash(publication)
        self.approval = self.directory / "approval.json"
        self.approval.write_text(json.dumps(dict(
            profile=PROFILE, serviceUrl=SERVICE.service_url,
            publication=dict(publication, indexGeneration=self.generation),
        )))
        self.approval.chmod(0o600)

    def client(self):
        def handle(request):
            self.assertEqual(request.url.path, "/api/v2/search")
            self.assertEqual(request.headers["Authorization"], "Bearer " + self.token)
            self.assertEqual(request.headers["If-Index-Generation"], self.generation)
            body = json.loads(request.content)
            self.transport.append(body)
            self.assertEqual(set(body), {"kind", "protocol", "entityTypes", "query", "topK"})
            self.assertEqual(body["entityTypes"], ["report"])
            source = next(i for i in self.facts.items if i.code == "RPT_MOON")
            ref = source.ref.wire()
            cid = content_hash([TEMPLATE, ref, "main", 0])
            text = canonical_bytes(dict(name=source.name, code=source.code)).decode()
            proof = dict(chunkId=cid, ordinal=0, chunkType="main",
                         contentHash=content_hash([cid, source.sourceVersion, text]))
            hit = dict(ref=ref, parentRef=None, rank=1, sourceVersion=source.sourceVersion,
                       score=0.1, channels=["exact"], matchedChunks=[proof])
            result = dict(kind="result", protocol=PROTOCOL, indexGeneration=self.generation,
                          coverageByType=self.facts.coverage, results=[hit], truncated=False)
            headers = {"Index-Generation": self.generation, "Cache-Control": "no-store"}
            if self.change:
                self.change(result, headers)
            return httpx.Response(200, json=result, headers=headers)

        return RagSearchHttpClient(client=httpx.Client(transport=httpx.MockTransport(handle)))

    def ask(self, query=QUESTION, subject=OWNER, *, target=None):
        self.steps = []
        provider = Mock()
        plan = external_plan(provider, subject)
        result = self.execution.ask(
            AiAskStreamRequest(query=query, topK=1, target=target) if target else AiAskRequest(query=query, topK=1),
            profile="internal", subject=subject, request_id="test",
            retrieval=plan, event_callback=lambda event, data: self.steps.append(data),
        )
        provider.recommend.assert_not_called()
        return result

    def test_natural_name_and_suffix_resolve_without_confirmation(self):
        for query in ("请问月面观测日报的用途是什么？", "RPT_MOON 报表的名称是什么？"):
            result = self.ask(query)
            self.assertEqual("answered", result.status, result)
            self.assertEqual(["RPT_MOON"], [c.name for c in result.candidates])
        self.assertEqual(2, len(self.transport))
        self.assertEqual(2, self.model.complete_json.call_count)

    def test_discovery_is_opt_in_and_confirmation_rechecks_current_identity(self):
        query = "监控观测时长该看哪份日报？"
        self.assertFalse(self.ask(query).citations)
        self.assertNotIn("choices", str(self.steps))
        response = self.ask(query, target="offer")
        self.assertEqual(response.generation_status, "not_run")
        self.assertFalse(response.candidates or response.citations)
        self.model.complete_json.assert_not_called()
        choices, = [s["data"]["choices"] for s in self.steps if "choices" in s.get("data", {})]
        option, = choices
        self.assertEqual({"kind", "code", "name", "locator"}, set(option))
        self.assertEqual("RPT_MOON", option["code"])
        target = dict(kind="report", locator=option["locator"])
        locator = option["locator"]
        altered = locator[:-1] + ("a" if locator[-1] != "a" else "b")
        for wrong in (dict(target, kind="api"), dict(target, locator=altered)):
            self.assertFalse(self.ask(query, target=wrong).citations)
        self.assertFalse(self.ask(query, subject=None, target=target).citations)
        self.assertFalse(self.ask("未指明对象", target=target).citations)
        self.assertNotIn("choices", str(self.steps))
        self.assertEqual([query, query], [row["query"] for row in self.transport])
        result = self.ask(query, target=target)
        self.assertEqual(("partial_answer", target["locator"]), (result.status, result.citations[0].asset_id))
        self.assertEqual([query, query, "RPT_MOON"], [row["query"] for row in self.transport])
        self.model.complete_json.assert_called_once()
        self.assertNotIn(target["locator"], str(self.model.complete_json.call_args))
        self.approval.unlink()
        self.assertFalse(self.ask(query, target=target).citations)
        self.assertEqual(3, len(self.transport))

    def test_bare_code_requires_confirmation_and_confirmed_target_must_be_returned(self):
        self.assertEqual("answered", self.ask("RPT_MOON", target={"kind": "report"}).status)
        self.assertFalse(self.ask("MISSING", target={"kind": "report"}).citations)
        self.assertFalse(self.ask("RPT_MOON.field", target={"kind": "report"}).citations)
        blocked = self.ask("需要哪份报表？/private/path", target="offer")
        self.assertFalse(blocked.citations or blocked.candidates)
        self.assertEqual(("not_run", "not_run"), (blocked.retrieval_status, blocked.generation_status))
        self.assertNotIn("private", blocked.answer)
        self.assertEqual(["RPT_MOON", "MISSING"], [row["query"] for row in self.transport])
        self.model.complete_json.assert_called_once()

    def test_report_in_a_field_name_does_not_change_the_requested_type(self):
        from backend.tests.test_ai_ask_execution_service import (
            FIELD_7, StubAssetsService, StubLLMProvider, StubRagService, search_response,
        )

        for query, parent, name, intent in (
            ("在 AUTHORITATIVE_TABLE_7 中，哪个字段表示报表编码？", None, "报表编码", "field_explanation"),
            ("报表编号字段在哪个表？", None, "报表编号", "asset_location"),
            ("报表 明细表中，哪个字段表示报表编码？", "报表 明细", "报表编码", "field_explanation"),
        ):
            with self.subTest(query=query):
                assets = StubAssetsService()
                if parent:
                    assets.details[7]["cn"] = parent
                assets.details[7]["fields"][0]["cn"] = name
                provider = StubRagService({query: search_response(query, [FIELD_7])})
                model = StubLLMProvider(
                    plan={"queryType": "exact_identifier", "keyConcepts": [], "queries": [query]},
                    answer={"questionType": intent, "claims": [{"candidateKey": "e1", "relevance": "direct"}]},
                )
                executor = AIAskExecutionService(AIAskService(provider, model), assets)
                plan = external_plan(provider)
                result = executor.ask(AiAskRequest(query=query), profile="internal", subject=OWNER,
                                      request_id="test", retrieval=plan)
                self.assertEqual(result.status, "answered", result.answer)
                self.assertEqual([(c.asset_id, c.field_id) for c in result.citations], [(7, 11)])
                self.assertEqual([call[0] for call in provider.calls], [query])
        self.assertFalse(self.transport)

    def test_shared_approval_root_is_unavailable_before_contact(self):
        self.root.chmod(0o755)
        self.addCleanup(self.root.chmod, 0o700)
        response = self.ask()
        self.assertEqual(response.status, "retrieval_unavailable")
        self.assertFalse(response.citations)
        self.assertFalse(self.transport)
        self.model.complete_json.assert_not_called()

    def test_stored_mode_is_rechecked_even_with_an_external_plan_and_approval(self):
        for mode, enabled in (("hybrid", True), ("local", True), ("external", False)):
            current = SERVICE.model_copy(update={"retrieval_mode": mode, "enabled": enabled})
            with self.subTest(mode=mode, enabled=enabled), patch.object(business_search, "_config", return_value=current):
                result = self.ask()
                self.assertEqual("retrieval_unavailable", result.status)
                self.assertFalse(result.citations or result.candidates or self.transport)
                self.model.complete_json.assert_not_called()
        # A missing mode still follows the original switch with a valid approval.
        with patch.object(business_search, "_config", return_value=SERVICE.model_copy(update={"retrieval_mode": None})):
            self.assertEqual("answered", self.ask().status)
            self.assertEqual(1, len(self.transport))

    def test_verified_ask_and_scoped_link(self):
        answer = self.ask()
        self.assertEqual(answer.status, "answered", self.steps)
        self.assertEqual(answer.candidates[0].retrieval_source, "external")
        locator = answer.citations[0].asset_id
        self.assertTrue(locator.startswith("b1."))
        self.assertEqual(self.transport[0]["query"], QUESTION)
        self.assertEqual(self.transport[0]["topK"], 1)
        self.assertEqual(business_search.resolve_evidence("report", locator, "internal", OWNER),
                         answer.candidates[0])
        for kind, key, user in (("api", locator, OWNER), ("report", locator + "0", OWNER),
                                 ("report", locator, None)):
            with self.assertRaises(Denied):
                business_search.resolve_evidence(kind, key, "internal", user)
        payload = self.model.complete_json.call_args.kwargs["user_payload"]
        for text in ("private", "assetId", self.token, locator, self.facts.items[0].ref.entityId):
            self.assertNotIn(text, str(payload))
        self.assertNotIn("private", str(answer))

    def test_old_link_cannot_resolve_reused_code(self):
        old = self.ask().citations[0].asset_id
        with writer(self.database) as db:
            db.execute("DELETE FROM p_report_asset WHERE report_pk=1")
            db.execute(INSERT, (1, "RPT_MOON", "月面观测日报", "新说明"))
        self.policy_data.update(revision=2, grants=[self.report_grant(1)])
        self.save_policy()
        self.release()
        with self.assertRaises(Denied):
            business_search.resolve_evidence("report", old, "internal", OWNER)
        self.assertNotEqual(old, self.ask().citations[0].asset_id)

    def test_unauthorized_wrong_profile_and_expiry_before_dispatch(self):
        self._sql("UPDATE dwp.p_admin_user SET role='maintainer' WHERE username='snapshot-viewer'")
        for user in (None, AuthorizationSubject("snapshot-viewer", "maintainer")):
            self.assertFalse(self.ask(subject=user).citations)
        self.release(ttl=0)
        self.assertEqual(self.ask().status, "retrieval_unavailable")
        self.assertFalse(self.transport)
        self.model.complete_json.assert_not_called()

    def test_current_receipt_can_prove_unchanged_facts_after_rotation(self):
        locator = self.ask().citations[0].asset_id
        first = self.generation
        self.release(ttl=270)
        self.assertNotEqual(self.generation, first)
        self.assertEqual(business_search.resolve_evidence("report", locator, "internal", OWNER).asset_id, locator)

    def test_unavailable_and_missing_evidence_return_distinct_codes_without_caching(self):
        from backend.tests.test_ai_ask_api import AiAskApiTests

        api = AiAskApiTests()
        self.addCleanup(api.doCleanups)
        api.setUp()
        client, _ = api._client(identity=self.issuer, authorization=self.authorization)
        self.addCleanup(client.close)
        for reason, status in (("unavailable", 503), ("stale", 404), ("unauthorized", 404)):
            with patch("backend.app.fastapi.routers.ai_ask.resolve_evidence", side_effect=Denied(reason)):
                response = client.get("/api/ai/business-evidence/report/unavailable")
                self.assertEqual(response.status_code, status)
                self.assertIn("no-store", response.headers["Cache-Control"])

    def test_withdrawn_approval_does_not_revive(self):
        self.assertEqual(self.ask().status, "answered")
        data = self.approval.read_bytes()
        self.approval.unlink()
        self.assertEqual(self.ask().status, "retrieval_unavailable")
        self.approval.write_bytes(data)
        self.approval.chmod(0o600)
        self.assertEqual(self.ask().status, "retrieval_unavailable")
        self.assertEqual(len(self.transport), 1)

    def test_evidence_failure_rejects_whole_response(self):
        for change in (
            lambda result, headers: headers.clear(),
            lambda result, headers: headers.update({"Index-Generation": "b" * 64}),
            lambda result, _: result.update(indexGeneration="b" * 64),
            lambda result, _: result["results"][0].update(sourceVersion="d" * 64),
            lambda result, _: result["results"][0]["ref"].update(catalogId="different"),
            lambda result, _: result["results"][0]["matchedChunks"][0].update(chunkType="summary"),
            lambda result, _: result["results"].append(deepcopy(result["results"][0])),
        ):
            self.change = change
            self.assertEqual(self.ask().status, "retrieval_unavailable")
        self.model.complete_json.assert_not_called()

    def test_empty_unknown_and_unapproved_attribute_are_not_answers(self):
        self.change = lambda result, _: result.update(results=[])
        self.assertEqual(self.ask().status, "insufficient_evidence")
        self.assertTrue(any(s.get("data", {}).get("status") == "empty" for s in self.steps))
        self.change = None
        for question in ("报表 未登记 的用途是什么？", "报表 月面观测日报 的过滤条件是什么？"):
            self.assertEqual(self.ask(question).status, "insufficient_evidence")
        self.model.complete_json.assert_not_called()

    def test_namesake_outside_top_k_blocks_ambiguous_citation(self):
        with writer(self.database) as db:
            db.execute(INSERT, (3, "RPT_TWIN", "月面观测日报", "另一项登记"))
        self.policy_data.update(revision=2, grants=[self.report_grant(1), self.report_grant(3)])
        self.save_policy()
        self.release()
        self.assertEqual(self.ask().status, "insufficient_evidence")
        self.model.complete_json.assert_not_called()
        self.assertEqual(self.ask("报表 RPT_MOON 的用途是什么？").status, "answered")

    def test_business_steps_only_describe_work_that_ran(self):
        def steps():
            return [row["step_id"] for row in self.steps if row["step_id"] in ("retrieving", "generating")]

        self.ask(subject=None)
        self.assertEqual([], steps())
        self.assertEqual("not_run", self.ask("报表 未登记的观测月报 的用途是什么？").generation_status)
        self.assertEqual(["retrieving", "retrieving"], steps())
        self.model.complete_json.assert_not_called()
        self.assertEqual("completed", self.ask().generation_status)
        self.assertEqual(["retrieving", "retrieving", "generating", "generating"], steps())
        self.model.complete_json.assert_called_once()

    def test_inflight_withdrawal_suppresses_model_and_output(self):
        self.change = lambda *_: self.approval.unlink()
        self.assertEqual(self.ask().status, "retrieval_unavailable")
        self.model.complete_json.assert_not_called()

    def test_selection_does_not_confer_authority(self):
        def revoke(**kwargs):
            self.approval.unlink()
            return SELECTION

        self.model.complete_json.side_effect = revoke
        result = self.ask()
        self.assertFalse(result.citations or result.candidates)
        self.assertNotIn("月面", result.answer)
        self.assertEqual(self.model.complete_json.call_count, 1)
        self.assertEqual("generating", self.steps[-3]["step_id"])
        self.assertIn("status", self.steps[-3]["data"])

    def test_invalid_model_key_never_becomes_a_citation(self):
        self.model.complete_json.return_value = SELECTION.replace("e1", "e2")
        answer = self.ask()
        self.assertFalse(answer.candidates or answer.citations)
        self.assertEqual(answer.reason_code, "invalid_citation")
