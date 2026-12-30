"""Native composition, private approvals and isolated-worker boundaries."""

import json
import os
import pickle
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend.app.authorization.core import AuthorizationSubject
from backend.app.services import indicator_retrieval as retrieval
from backend.app.services.indicator_answer import indicator_question
from backend.app.services.indicator_development_execution import development_intent
from backend.app.services.indicator_retrieval import IndicatorChannel, IndicatorUnavailable, discovery_state
from backend.app.services.typed_indicator_search import IndicatorDiscovery
from backend.tests import test_typed_indicator_search as wire
from backend.tests import test_typed_indicator_snapshot as fixture


class IndicatorRoutingTests(unittest.TestCase):
    def test_original_queries_and_non_metric_controls(self):
        self.assertEqual(indicator_question("销售额怎么算？").subject, "销售额")
        request = indicator_question("有效订单数口径是什么？")
        self.assertEqual(request.subject, "有效订单数")
        self.assertIn("caliber", request.roles)
        self.assertTrue(development_intent("客单价等于销售额除以有效订单数。"))
        self.assertTrue(development_intent("甲=乙/丙"))
        for ordinary in ("有效订单数口径是什么？", "销售额怎么算？", "共有多少张表？", "请解释客单价等于销售额除以订单数"):
            self.assertFalse(development_intent(ordinary), ordinary)
        for query in ("订单字段口径是什么？", "销售报表口径是什么？", "DATASET.PRICE口径是什么？"):
            self.assertIsNone(indicator_question(query), query)

    def test_conflicting_formula_requires_both_authoritative_operand_ids(self):
        from backend.app.services.indicator_development import Comparison, RoleLookup
        from backend.tests.test_indicator_development import review

        catalog = {
            key: {"id": key, "name": name, "status": "enabled", "caliberFormula": formula}
            for key, name, formula in (
                ("A", "销售额", "SUM(amount)"), ("B", "有效订单数", "COUNT(id)"),
                ("C", "客单价", "A * B"),
            )
        }
        with patch.dict(os.environ, {"PUBLIC_CATALOG_PROFILE": "strict"}):
            question = review(
                "客单价等于销售额除以有效订单数。",
                {"a": "销售额", "b": "有效订单数"}, target="客单价", expressions=("a/b",), read=catalog.get,
            )
            for formula, second, coverage, literal, expected in (
                ("A * B", ("B",), "complete", None, "avoid_direct_reuse"),
                ("A / B", ("B",), "complete", None, "confirm_conditions"),
                ("A * B", (), "complete", None, "confirm_conditions"),
                ("A * BB", ("B",), "complete", None, "confirm_conditions"),
                ("A * B", ("B",), "candidates_truncated", None, "confirm_conditions"),
                ("A * B", ("B",), "insufficient_evidence", None, "confirm_conditions"),
                ("A * B", ("B",), "candidates_truncated", "B", "avoid_direct_reuse"),
            ):
                catalog["C"]["caliberFormula"] = formula
                lookup = question.lookup(
                    "catalog_incomplete", {
                        "a": RoleLookup("complete", ("A",)),
                        "b": RoleLookup(coverage, second, verified_literal=literal),
                    },
                    {"a/b": RoleLookup("complete", ("C",))},
                )
                advice = question.publish(lookup, Comparison()).branches[0].target.candidates[0].advice
                self.assertEqual(advice.kind, expected)
                if expected == "avoid_direct_reuse":
                    self.assertEqual(advice.evidence.quote, formula)

            catalog["C"]["caliberFormula"] = "A / B"
            wrong_plan = review(
                "客单价等于销售额除以有效订单数。",
                {"a": "销售额", "b": "有效订单数"}, target="客单价", expressions=("a*b",), read=catalog.get,
            )
            lookup = wrong_plan.lookup(
                "complete", {"a": RoleLookup("complete", ("A",)), "b": RoleLookup("complete", ("B",))},
                {"a*b": RoleLookup("complete", ("C",))},
            )
            advice = wrong_plan.publish(lookup, Comparison()).branches[0].target.candidates[0].advice
            self.assertEqual(advice.kind, "confirm_conditions")

    def test_only_healthy_zero_can_be_empty(self):
        for status, reason, state in (
            ("ok", None, "empty"), ("truncated", None, "partial"), ("partial", "incomplete", "partial"),
            ("unsupported", "unsupported_type", "unsupported"),
            ("unavailable", "missing", "not_configured"), ("unavailable", "forbidden", "unauthorized"),
            ("unavailable", "generation_conflict", "stale"), ("unavailable", "timeout", "unavailable"),
        ):
            self.assertEqual(discovery_state(IndicatorDiscovery(status, reason)), state)
        self.assertEqual(discovery_state(IndicatorDiscovery("ok", candidates=(object(),)), sufficient=False),
                         "insufficient_evidence")


class ChannelTests(fixture.TypedSnapshotFixture):
    def setUp(self):
        super().setUp()
        self.directory = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.dict(os.environ, {
            "DAP_INDICATOR_SEARCH_DIR": str(self.directory),
        }))
        self.enterContext(patch.object(retrieval, "matches_rag_token", side_effect=lambda value: value == "v1-only"))
        self.config = self.enterContext(patch.object(retrieval, "_config", return_value=wire.CONFIG))
        self.subject = self.authorization.authenticate(self.issuer).subject
        self.ask = IndicatorChannel("ask")
        self.dev = IndicatorChannel("development")
        config = fixture.get_db_profile(wire.PROFILE)
        projection = fixture.TypedIndicatorProjection(config, catalog_id=fixture.CATALOG, policy_file=self.policy)
        service = fixture.TypedIndicatorSnapshotService(
            self.assets, self.authorization, projection=projection, workload_id=self.issuer.user, config=config,
        )
        lease = service.issue(issuer=self.issuer, identity=self.issuer, workload_id=self.issuer.user)
        page = service.read_page(**self._credentials(lease))
        from backend.app.contracts.typed_indicator_search import chunk_parts
        from backend.app.contracts.typed_indicator_snapshot import Entity

        self.receipt = wire.receipt_for(
            binding=lease.binding, entityCount=len(page["items"]),
            chunkCount=sum(len(chunk_parts(Entity.model_validate(item))) for item in page["items"]),
            coverageByType={"indicator": "complete"},
        )
        self.write("service.token", b"synthetic-distinct-indicator")
        self.write("projection.json", self.policy.read_bytes())

    def write(self, name, payload):
        path = self.directory / name
        path.write_bytes(payload)
        path.chmod(0o600)
        return path

    def approve(self, *purposes, **overrides):
        data = dict(profile=wire.PROFILE, serviceUrl=wire.CONFIG.service_url,
                    purposes=purposes, publication=self.receipt)
        self.write("approval.json", json.dumps({**data, **overrides}).encode())

    def state(self, channel):
        return channel.capability("internal", self.subject)

    def test_approval_is_per_use_and_spawns_carry_no_material(self):
        self.assertEqual(self.state(self.ask), "not_configured")
        for purpose, digest in (("development", "1"), ("ask", "2")):
            self.receipt = wire.receipt_for(**dict(self.receipt, artifactDigest=digest * 64))
            self.approve(purpose)
            for channel in (self.ask, self.dev):
                self.assertEqual(self.state(channel), "configured" if channel.purpose == purpose else "unauthorized")
        self.approve("ask", "development")
        blob = pickle.dumps(self.ask)
        for secret in (str(self.directory), self.receipt["indexGeneration"], "synthetic-distinct-indicator"):
            self.assertNotIn(secret.encode(), blob)
        self.assertEqual(self.state(pickle.loads(blob)), "configured")
        self.assertEqual(self.state(self.dev), "configured")

    def test_wrong_subject_never_fences_the_approved_workload(self):
        self.approve("ask")
        other = AuthorizationSubject(username=self.viewer.user, role_code=self.subject.role_code)
        for scope, subject in (("strict", None), ("internal", other), ("strict", self.subject)):
            self.assertEqual(self.ask.capability(scope, subject), "unauthorized")
        self.assertEqual(self.state(self.ask), "configured")

    def test_disabled_changed_or_unsafe_service_never_dispatches(self):
        self.approve("ask")
        self.config.return_value = wire.CONFIG.model_copy(update={"retrieval_mode": "local"})
        self.assertFalse(retrieval.signed_channel(self.ask))
        self.assertEqual(self.state(self.ask), "not_configured")
        self.config.return_value = wire.CONFIG.model_copy(update={"service_url": "https://different.invalid"})
        self.assertEqual(self.state(self.ask), "unauthorized")
        self.config.return_value = wire.CONFIG
        self.approve("ask", profile="different")
        self.assertEqual(self.state(self.ask), "unauthorized")
        self.approve("ask")
        self.write("service.token", b"v1-only")
        self.assertEqual(self.state(self.ask), "not_configured")
        self.write("service.token", b"private").chmod(0o644)
        self.assertEqual(self.state(self.ask), "unavailable")
        with patch.object(retrieval, "get_db_profile", return_value={"type": "postgres"}):
            self.assertEqual(self.state(self.ask), "unsupported")

    def test_reapproval_during_request(self):
        self.approve("ask", "development")
        old = self.ask.for_subject("internal", self.subject)
        self.approve("development")
        with patch.object(retrieval._RequestHTTP, "search_indicators") as dispatch:
            denied = old.discover("test", identity=self.issuer, profile=wire.PROFILE)
            self.assertEqual(denied.reason_code, "stale")
            dispatch.assert_not_called()
        # Once the previous approval is observed to be revoked in flight,
        # republishing is required before the same generation can serve again.
        self.assertEqual(self.state(self.dev), "stale")

    def test_in_flight_approval_observes_the_same_purposes_as_a_new_worker(self):
        self.approve("ask")
        old = self.ask.for_subject("internal", self.subject)
        self.assertEqual(self.state(self.dev), "unauthorized")
        raw = json.loads((self.directory / "approval.json").read_bytes())
        self.write("approval.json", json.dumps(raw, indent=2).encode())
        self.assertIsNone(old.check_enrollment(self.issuer))
        self.assertEqual(self.state(self.dev), "unauthorized")
        self.approve("development", "ask")
        self.assertIsNone(old.check_enrollment(self.issuer))
        self.assertEqual(self.state(self.dev), "configured")
        self.assertEqual(self.state(self.ask), "configured")

    def test_withdrawal_between_workers_requires_fresh_generation(self):
        for case in ("missing", "removed-purpose", "malformed"):
            self.receipt = wire.receipt_for(**dict(self.receipt, artifactDigest=wire.content_hash(case)))
            self.approve("ask", "development")
            self.assertEqual(self.state(self.ask), "configured")
            if case == "removed-purpose":
                self.approve("development")
                self.assertEqual(self.state(self.ask), "unauthorized")
            elif case == "malformed":
                self.write("approval.json", b"{")
                self.assertEqual(self.state(self.ask), "unavailable")
            else:
                (self.directory / "approval.json").unlink()
                self.assertEqual(self.state(self.ask), "not_configured")
            self.approve("ask", "development")
            self.assertEqual(self.state(IndicatorChannel("ask")), "stale")
            self.assertEqual(self.state(IndicatorChannel("development")), "stale")

    def test_post_model_recheck_durably_retires_the_previous_generation(self):
        from backend.app.contracts.typed_indicator_search import SearchResult

        for case in ("missing", "removed-purpose", "changed-url"):
            self.receipt = wire.receipt_for(**dict(self.receipt, artifactDigest=wire.content_hash(case)))
            self.approve("ask", "development")
            search = self.ask.for_subject("internal", self.subject)
            result = SearchResult.model_validate(dict(
                wire.GOLDEN["result"], indexGeneration=self.receipt["indexGeneration"],
            ))
            with patch.object(retrieval._RequestHTTP, "search_indicators", return_value=result) as dispatch:
                args = dict(identity=self.issuer, profile=wire.PROFILE)
                found = search.discover("SYN-A", **args)
                self.assertTrue(found.candidates)
                if case == "removed-purpose":
                    self.approve("development")
                elif case == "missing":
                    (self.directory / "approval.json").unlink()
                else:
                    self.config.return_value = wire.CONFIG.model_copy(update={"service_url": "https://other.invalid"})
                self.assertFalse(search.revalidate(found.candidates, **args))
                self.config.return_value = wire.CONFIG
                self.approve("ask", "development")
                self.assertEqual(self.state(IndicatorChannel("ask")), "stale")
                self.assertEqual(search.discover("SYN-A", **args).reason_code, "stale")
                self.assertEqual(dispatch.call_count, 1)

    def test_revocation_survives_a_new_request_and_new_factory(self):
        self.approve("ask", "development")
        self._sql("DELETE FROM dwp.p_role_permission WHERE permission_code='metadata:read'")
        self.assertEqual(self.state(self.dev), "unauthorized")
        self._sql("INSERT INTO dwp.p_role_permission VALUES ('maintainer','metadata:read')")
        self.approve("ask", "development")
        self.assertEqual(self.state(IndicatorChannel("ask")), "stale")
        with self.assertRaises(IndicatorUnavailable):
            self.dev.for_subject("internal", self.subject)
