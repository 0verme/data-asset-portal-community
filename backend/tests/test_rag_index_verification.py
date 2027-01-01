"""Authenticated HTTP contract doubles with real DAP SQLite content and current RBAC."""

import copy
import json
import os
import shutil
from unittest.mock import Mock, patch

import httpx
from fastapi.testclient import TestClient

from backend.app.application import RequestContext
from backend.app.fastapi.public_catalog import catalog_access_for_request
from backend.app.fastapi_app import create_fastapi_app
from backend.app.services.rag_index_verification import current_catalog_access
from backend.app.services.rag_search_http_client import RagSearchHttpClient
from backend.app.services.rag_search_service import RagSearchService
from backend.app.services.retrieval_provider import ModeAwareRetrievalProvider
from backend.tests.test_catalog_snapshot import CatalogSnapshotFixture

GEN = "gen-" + "b" * 24
NEXT = "gen-" + "c" * 24


class IndexVerificationTests(CatalogSnapshotFixture):
    def setUp(self):
        super().setUp()
        self.enterContext(patch.dict(os.environ, {
            "DAP_SNAPSHOT_CATALOG_ID": "synthetic-catalog", "DAP_SNAPSHOT_WORKLOAD_ID": self.issuer.user,
        }))
        lease = self._lease(workload_id=self.issuer.user)
        # Reuse the fixture clock for projection and SQLite budget checks.
        # Host scheduling must not turn a generation or RBAC test into a timeout.
        for module in ("services.catalog_snapshot_service", "db.catalog_capture"):
            self.enterContext(patch(f"backend.app.{module}.monotonic", lambda: self.clock))
        self.binding = lease.binding
        self.status = {
            "contractVersion": "rag-index-status/v1", "indexGeneration": GEN, "errorCode": None,
            "serviceStatus": "ready", "releaseState": "published", "consistency": "consistent",
            "lastVerifiedAt": self.now.isoformat(), "comparedBinding": None,
            "embedding": {"backend": "hashing", "model_id": "hashing-feature-v1",
                          "dimension": 64, "fingerprint": "hashing:feature-v1"},
            "source": {
                "binding": self.binding, "manifestHash": self.binding["dataRevision"], "documentCount": 3,
                "capturedAt": self.now.isoformat(), "verifiedAt": self.now.isoformat(),
                "coverage": {"status": "complete", "source": {"table": 1, "field": 2},
                             "indexed": {"table": 1, "field": 2}, "difference": 0,
                             "indexedDocumentCount": 3, "zeroFieldTables": 0, "skippedZeroFieldTables": 0},
            },
            "indexedCounts": {"tables": 1, "fields": 2, "documents": 3, "vectors": 3},
        }
        self.requests = []
        self.search_generation = GEN
        self.search_code = self.status_code = 200
        self.during_search = lambda: None
        self.http = RagSearchHttpClient(client=httpx.Client(transport=httpx.MockTransport(self.handle)))
        self.addCleanup(self.http.close)
        self.config = {"enabled": True, "retrievalMode": "external", "requireIndexProof": True, "serviceUrl": "https://rag.invalid"}
        self.remote = RagSearchService(self.assets, lambda: self.config, lambda: "fixture-only", http_client=self.http)
        self.subject = self.authorization.current_subject(self.viewer)
        self.router = ModeAwareRetrievalProvider(Mock(), self.remote, lambda: self.config, current_catalog_access)

    def handle(self, request):
        self.requests.append(request)
        self.assertEqual("Bearer fixture-only", request.headers["Authorization"])
        if request.url.path == "/api/v1/index-status":
            self.assertEqual(b"", request.content)
            if self.status_code == 504:
                raise httpx.ReadTimeout("private upstream diagnostic")
            return httpx.Response(self.status_code, json=self.status)
        if request.url.path == "/api/v1/search":
            self.during_search()
            body = {"status": "ok", "indexGeneration": self.search_generation, "results": [],
                    "retrieval": {"requestedMode": "auto", "effectiveMode": "vector", "channelsUsed": ["vector"]}}
            return httpx.Response(self.search_code, json=body)
        return httpx.Response(200, json={"ready": True})

    def plan(self):
        return self.router.for_question("internal", self.subject)

    def search(self, plan):
        return plan.provider.recommend("orders", profile=plan.profile)

    def test_snapshot_renewal_and_generation_pin(self):
        self.status["comparedBinding"] = self._lease(workload_id=self.issuer.user).binding
        self.assertNotEqual(self.binding["snapshotId"], self.status["comparedBinding"]["snapshotId"])
        plan = self.plan()
        self.assertIsNone(plan.external_block_reason)
        self.assertEqual("available", self.search(plan).status)
        self.assertEqual(["GET", "POST"], [r.method for r in self.requests])
        self.assertEqual(GEN, self.requests[-1].headers["If-Index-Generation"])

    def test_local_zero_http_and_legacy_external_direct_post(self):
        self.config["retrievalMode"] = "local"
        self.assertEqual("local", self.plan().mode)
        self.remote.diagnostics(self.config)
        self.assertEqual([], self.requests)
        del self.config["requireIndexProof"]
        del self.config["retrievalMode"]
        self.assertEqual("available", self.search(self.plan()).status)
        self.assertEqual(["POST"], [r.method for r in self.requests])
        self.assertNotIn("If-Index-Generation", self.requests[0].headers)

    def test_enabled_retired_setting_requires_proof_without_an_explicit_flag(self):
        self.config["retrievalMode"] = "hybrid"
        del self.config["requireIndexProof"]
        original = self.config.copy()
        for failure, reason in (("content_stale", "index_content_stale"),
                                ("unverified", "index_review_required")):
            self.status["consistency"] = failure
            plan = self.plan()
            self.assertEqual(("external", reason, True),
                             (plan.mode, plan.external_block_reason, plan.require_index_proof))
            self.assertIsNone(plan.provider)
            self.assertEqual([], plan.searches("orders", ["orders"]))
        self.status["consistency"] = "consistent"
        plan = self.plan()
        self.assertEqual("available", self.search(plan).status)
        self.assertEqual(["GET", "GET", "GET", "POST"], [r.method for r in self.requests])
        self.assertEqual(GEN, self.requests[-1].headers["If-Index-Generation"])
        self.assertEqual(original, self.config)

    def test_disabled_retired_setting_is_local_and_preserves_config(self):
        self.config.update(retrievalMode="hybrid", enabled=False)
        del self.config["requireIndexProof"]
        plan = self.plan()
        self.assertEqual("local", plan.mode)
        self.assertTrue(plan.require_index_proof)
        self.assertEqual("hybrid", self.config["retrievalMode"])
        self.assertEqual([], self.requests)

    def test_bad_status_and_partial_coverage_never_dispatch(self):
        cases = [
            ("contractVersion", "future", "index_source_unverified"),
            ("source", None, "index_source_unverified"),
            ("source.binding.catalogId", "elsewhere", "scope_policy_mismatch"),
            ("source.binding.workloadId", "other-workload", "scope_policy_mismatch"),
            ("source.binding.scopeId", "0" * 64, "scope_policy_mismatch"),
            ("source.binding.projectionVersion", "other", "scope_policy_mismatch"),
            ("source.binding.policyRevision", "0" * 64, "scope_policy_mismatch"),
            ("source.manifestHash", "0" * 64, "index_source_unverified"),
            ("source.coverage.status", "partial", "index_coverage_incomplete"),
            ("source.coverage.indexed.field", 1, "index_coverage_incomplete"),
            ("indexedCounts.vectors", 1, "index_coverage_incomplete"),
            ("indexedCounts.tables", True, "index_source_unverified"),
            ("indexGeneration", "unexpected", "index_source_unverified"),
            ("embedding.fingerprint", "", "index_source_unverified"),
            ("embedding.model_id", "mismatch", "model_mismatch"),
            ("consistency", "confirmed_at_build", "index_review_required"),
            ("releaseState", "awaiting_runtime", "index_review_required"),
        ]
        original = self.status
        for path, value, expected in cases:
            with self.subTest(path=path):
                self.status = copy.deepcopy(original)
                node = self.status
                keys = path.split(".")
                for key in keys[:-1]:
                    node = node[key]
                node[keys[-1]] = value
                plan = self.plan()
                self.assertEqual(expected, plan.external_block_reason)
                self.assertIsNone(plan.provider)
                self.assertEqual([], plan.searches("orders", ["orders"]))
        self.assertFalse(any(r.method == "POST" for r in self.requests))

    def test_old_service_timeout_and_unavailable(self):
        for code, reason in [(404, "index_source_unverified"), (504, "timeout"),
                             (503, "service_unavailable"), (401, "service_unauthorized")]:
            self.status_code = code
            self.assertEqual(reason, self.plan().external_block_reason)
        self.assertFalse(any(r.method == "POST" for r in self.requests))

    def test_reset_and_same_id_change_during_planning(self):
        plan = self.plan()
        self._sql("UPDATE dwp.p_asset_field SET field_desc='same ID, new meaning'")
        self.assertEqual("index_content_stale", self.search(plan).reason_code)
        self._sql("DELETE FROM dwp.p_asset_field")
        self.assertEqual("index_content_stale", self.plan().external_block_reason)
        self.assertFalse(any(r.method == "POST" for r in self.requests))

    def test_atomic_file_reset_fences_inflight_plan_even_when_content_matches(self):
        plan = self.plan()
        replacement = self.database.with_suffix(".replacement")
        shutil.copyfile(self.database, replacement)
        replacement.replace(self.database)
        self.assertEqual("index_review_required", self.search(plan).reason_code)
        self.assertFalse(any(r.method == "POST" for r in self.requests))
        self.assertIsNone(self.plan().external_block_reason)

    def test_guest_cohort_export_policy_and_revocation(self):
        self.status["source"]["binding"] = self._lease(identity=None, workload_id=self.issuer.user).binding
        self.status["source"]["manifestHash"] = self.status["source"]["binding"]["dataRevision"]
        plan = self.router.for_question("strict", None)
        self.assertIsNone(plan.external_block_reason)
        self.assertEqual("scope_policy_mismatch", self.plan().external_block_reason)
        with patch.dict(os.environ, {"PUBLIC_CATALOG_EXPORT_ENABLED": "false"}):
            self.assertEqual("scope_policy_mismatch", self.search(plan).reason_code)
        self._sql("DELETE FROM dwp.p_role_permission WHERE permission_code='metadata:read'")
        self.assertEqual("scope_policy_mismatch", self.search(plan).reason_code)
        self.assertFalse(any(r.method == "POST" for r in self.requests))

    def test_revoked_session_never_inherits_guest_index_even_for_public_internal(self):
        with patch.dict(os.environ, {"PUBLIC_CATALOG_PROFILE": "internal"}):
            public = self._lease(identity=None, workload_id=self.issuer.user).binding
            self.status["source"].update(binding=public, manifestHash=public["dataRevision"])
            self.assertIsNone(self.router.for_question("internal", None).external_block_reason)
            self._sql("UPDATE dwp.p_admin_user SET status='disabled' WHERE username=?", (self.viewer.user,))
            profile, subject = catalog_access_for_request(RequestContext(identity=self.viewer), self.authorization)
            plan = self.router.for_question(profile, subject)
            self.assertEqual("scope_policy_mismatch", plan.external_block_reason)
            self.assertTrue(current_catalog_access(profile, subject))  # ordinary public Local only
            self.assertFalse(any(r.method == "POST" for r in self.requests))

    def test_revoked_user_and_policy_change_after_planning(self):
        plan = self.plan()
        with patch.dict(os.environ, {"PUBLIC_CATALOG_PROFILE": "disabled"}):
            self.assertEqual("scope_policy_mismatch", self.search(plan).reason_code)
        self._sql("UPDATE dwp.p_admin_user SET status='disabled' WHERE username=?", (self.viewer.user,))
        self.assertFalse(plan.access_check())
        self.assertEqual("scope_policy_mismatch", self.search(plan).reason_code)
        self.assertFalse(any(r.method == "POST" for r in self.requests))

    def test_reject_inflight_switch_conflict_and_inflight_dap_change(self):
        plan = self.plan()
        self.status["indexGeneration"] = self.search_generation = NEXT
        result = self.search(plan)
        self.assertEqual(("index_generation_conflict", 0), (result.reason_code, result.count))
        self.search_code = 409
        self.assertEqual("index_generation_conflict", self.search(plan).reason_code)
        self.search_code, self.search_generation = 200, GEN
        self.during_search = lambda: self._sql("UPDATE dwp.p_asset_table SET table_desc='new'")
        self.assertEqual("index_content_stale", self.search(plan).reason_code)
        self.assertEqual({GEN}, {r.headers["If-Index-Generation"] for r in self.requests if r.method == "POST"})

    def test_diagnostic_is_permission_scoped_no_store_and_allowlisted(self):
        system = Mock()
        system.get_rag_search_config.return_value = self.config
        self.status["secretExtra"] = "raw-private-diagnostic"
        self.status["builtAt"] = self.now.isoformat()
        self._sql("INSERT INTO dwp.p_role_permission VALUES ('maintainer', 'system:param:read')")
        path = "/api/system/rag-search-config/diagnostics"
        for identity, code in [(None, 401), (self.viewer, 403), (self.issuer, 200)]:
            with TestClient(create_fastapi_app(
                identity_resolver=lambda _, who=identity: who, authorization_service_instance=self.authorization,
                system_management_service_instance=system, rag_search_service_instance=self.remote,
            )) as client:
                response = client.get(path)
            self.assertEqual(code, response.status_code)
            if code != 200:
                self.assertFalse(self.requests)
        self.assertEqual("no-store", response.headers["cache-control"])
        data = response.json()["data"]
        self.assertEqual(["external"], data["eligibleBranches"])
        self.assertEqual(GEN, data["indexConsistency"]["indexGeneration"])
        self.assertIsNotNone(data["indexConsistency"]["verifiedAt"])
        self.assertTrue(data["indexConsistency"]["published"])
        self.assertTrue(data["indexConsistency"]["modelVerified"])
        self.assertEqual(data["indexConsistency"]["builtAt"], self.now.isoformat())
        self.assertEqual((data["indexConsistency"]["indexedTables"], data["indexConsistency"]["indexedFields"]), (1, 2))
        self.assertNotEqual(data["catalogAsk"], "configured")
        self.assertNotEqual(data["modelStatus"], "configured")
        self.assertFalse(any(r.method == "POST" for r in self.requests))
        for secret in [self.issuer.user, "raw-private-diagnostic", "fixture-only", "rag.invalid", "synthetic-catalog"]:
            self.assertNotIn(secret, json.dumps(data))
        guest = self.router.for_question("strict", None)
        self.assertEqual("scope_policy_mismatch", guest.external_block_reason)

    def test_retired_admin_diagnostics_explain_failed_proof_without_search(self):
        system = Mock()
        self.config["retrievalMode"] = "hybrid"
        del self.config["requireIndexProof"]
        system.get_rag_search_config.return_value = self.config
        self._sql("INSERT INTO dwp.p_role_permission VALUES ('maintainer', 'system:param:read')")
        self.status["source"]["coverage"]["status"] = "partial"
        with TestClient(create_fastapi_app(
            identity_resolver=lambda _: self.issuer, authorization_service_instance=self.authorization,
            system_management_service_instance=system, rag_search_service_instance=self.remote,
        )) as client:
            data = client.get("/api/system/rag-search-config/diagnostics").json()["data"]
        self.assertEqual("external", data["dapMode"])
        self.assertEqual([], data["eligibleBranches"])
        self.assertEqual("index_coverage_incomplete", data["externalBlockReason"])
        self.assertFalse(any(r.method == "POST" for r in self.requests))
        system.update_rag_search_config.assert_not_called()

    def test_expired_capture_never_dispatches_external_search(self):
        for module in ("services.catalog_snapshot_service", "db.catalog_capture"):
            with self.subTest(clock=module):
                self.requests.clear()
                # The deadline is inclusive. Step only the selected clock,
                # leaving the other layer inside its own budget.
                start = self.clock
                ticks = iter((start,))
                with patch(f"backend.app.{module}.monotonic", lambda: next(ticks, start + 1.5)):
                    plan = self.plan()
                self.assertEqual("index_review_required", plan.external_block_reason)
                self.assertIsNone(plan.provider)
                self.assertEqual([], plan.searches("orders", ["orders"]))
                self.assertEqual(["GET"], [r.method for r in self.requests])

    def test_unsupported_deployment_and_bounded_capture(self):
        with patch("backend.app.services.rag_index_verification.get_db_profile",
                   return_value={"type": "postgresql", "database": "elsewhere"}):
            self.assertEqual("index_review_required", self.plan().external_block_reason)
        with patch.object(self.assets, "capture_catalog_rows", wraps=self.assets.capture_catalog_rows) as capture:
            self.plan()
            options = capture.call_args.kwargs
            self.assertEqual((2048, 4194304, 1.5), (options["max_documents"], options["max_bytes"], options["timeout_seconds"]))
