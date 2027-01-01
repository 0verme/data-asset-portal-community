"""The synthetic three-entity partition exercises the actual typed authority."""
import hashlib
import os
import tempfile
from pathlib import Path
from unittest.mock import patch

from backend.app.contracts.typed_indicator_search import Publication
from backend.app.services.catalog_snapshot_service import SnapshotError
from backend.app.services import indicator_admission as admission
from backend.app.services import indicator_retrieval as retrieval
from backend.tests import test_typed_indicator_search as wire
from backend.tests import test_typed_indicator_snapshot as fixture


class OnlineAdmissionTests(fixture.TypedSnapshotFixture):
    def setUp(self):
        super().setUp()
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.dict(os.environ, {"DAP_INDICATOR_SEARCH_DIR": str(self.root)}))
        self.enterContext(patch.object(retrieval, "_config", return_value=wire.CONFIG))
        # Reuse the frozen test catalog, never real registrations or approvals.
        self.enterContext(patch.object(admission, "verify_demo_projection"))
        self.enterContext(patch.object(admission, "read_review", return_value={
            "catalogId": fixture.CATALOG, "workloadId": self.issuer.user, "profile": wire.PROFILE,
            "modelRevision": wire.GOLDEN["publication"]["modelRevision"],
        }))
        for name, data in (("projection.json", self.policy.read_bytes()), ("reviewed-admission.json", b"{}")):
            path = self.root / name
            path.write_bytes(data)
            path.chmod(0o600)
        self._sql("UPDATE dwp.p_admin_user SET role='maintainer' WHERE username='snapshot-viewer'")
        self.user = admission.Identity("maintainer", "snapshot-viewer")
        self.config = fixture.get_db_profile(wire.PROFILE)
        projection = fixture.TypedIndicatorProjection(self.config, catalog_id=fixture.CATALOG, policy_file=self.policy)
        self.service = fixture.TypedIndicatorSnapshotService(
            self.assets, self.authorization, projection=projection, workload_id=self.issuer.user, config=self.config,
        )
        self.service.managed = True

    def approve(self, *purposes):
        return admission.decide(dict(preview=admission.preview()["preview"],
                                     users=[self.user.user] if purposes else [],
                                     purposes=list(purposes)), actor="operator")

    def export(self):
        revision = admission.current(published=False)[2]
        lease = self.service.issue(issuer=self.issuer, identity=self.issuer, workload_id=self.issuer.user)
        admission.bind_export(lease, revision)
        page = self.service.read_page(**self._credentials(lease))
        receipt = Publication.model_validate(wire.receipt_for(
            binding=lease.binding, entityCount=len(page["items"]), chunkCount=3 * len(page["items"]),
            coverageByType={"indicator": "complete"},
        ))
        return receipt, lease

    def publish(self):
        self.approve("ask")
        receipt, lease = self.export()
        status = admission.accept(self.service, receipt, lease.proof)
        self.assertEqual(admission.publication_status(), status)
        with self.assertRaises(admission.Denied):
            admission.accept(self.service, receipt, lease.proof)
        return status

    def challenge(self, status):
        body = b"synthetic request"
        ticket = admission.ticket(self.user, "ask", status["indexGeneration"], body)
        return admission.Challenge(**status, ticket=ticket, phase="recall",
                                   requestDigest=hashlib.sha256(body).hexdigest())

    def test_scope_and_ticket_replay(self):
        status = self.publish()
        for identity, use in ((self.issuer, "ask"), (self.user, "development"), (self.viewer, "ask")):
            with self.assertRaises(admission.Denied):
                admission.authorized(identity, use)
        first = self.challenge(status)
        for change in ({"requestDigest": "0" * 64}, {"indexGeneration": "0" * 64}, {"phase": "deliver"}):
            with self.assertRaises(admission.Denied):
                admission.challenge(first.model_copy(update=change))
        for phase in ("recall", "rank", "deliver"):
            step = first.model_copy(update={"phase": phase})
            self.assertEqual(admission.challenge(step), step.wire())
            with self.assertRaises(admission.Denied):
                admission.challenge(step)

    def test_revoke_during_rank_cannot_restore_generation(self):
        request = self.challenge(self.publish())
        admission.challenge(request)
        old = admission.preview()
        self.approve()
        with self.assertRaises(admission.Stale):
            admission.decide(dict(preview=old["preview"], users=old["users"], purposes=["ask"]), actor="operator")
        self.approve("ask")
        with self.assertRaises(admission.Denied):
            admission.challenge(request.model_copy(update={"phase": "rank"}))
        with self.assertRaises(FileNotFoundError):
            admission.publication_status()

    def test_subject_change_cannot_revive_on_restore(self):
        self.publish()
        self._sql("UPDATE dwp.p_admin_user SET status='disabled' WHERE username='snapshot-viewer'")
        with self.assertRaises(admission.Denied):
            admission.authorized(self.user, "ask")
        self._sql("UPDATE dwp.p_admin_user SET status='enabled' WHERE username='snapshot-viewer'")
        with self.assertRaises(admission.Denied):
            admission.authorized(self.user, "ask")

    def test_receipt_must_match_live_export_and_revision(self):
        self.approve("development")
        receipt, lease = self.export()
        wrong = Publication.model_validate(wire.receipt_for(**dict(receipt.wire(), entityCount=4)))
        with self.assertRaises(admission.Stale):
            admission.accept(self.service, wrong, lease.proof)
        with self.assertRaises(SnapshotError):
            admission.accept(self.service, receipt, "invalid")
        self.approve("ask")
        with self.assertRaises(admission.Denied):
            admission.accept(self.service, receipt, lease.proof)

    def test_new_publication_with_same_scope_invalidates_previous_ticket(self):
        old = self.publish()
        request = self.challenge(old)
        receipt, lease = self.export()
        new = admission.accept(self.service, receipt, lease.proof)
        self.assertNotEqual(new["indexGeneration"], old["indexGeneration"])
        self.assertEqual(new["authorizationRevision"], old["authorizationRevision"])
        with self.assertRaises(admission.Denied):
            admission.challenge(request)

    def test_replaced_control_database_does_not_undo_revocation(self):
        self.publish()
        path = self.root / "admission.sqlite3"
        prior = path.read_bytes()
        self.approve()
        path.write_bytes(prior)
        with self.assertRaises(admission.Stale):
            admission.publication_status()

    def test_references_bind_session_purpose_and_generation(self):
        self.publish()
        with patch.dict(os.environ, {"APP_SECRET_KEY": "synthetic-session"}):
            binding = admission.delivery_binding()
            refs = admission.references(self.user, "ask", "one", binding)
            code, ref = next(iter(refs.items()))
            self.assertNotEqual(ref, admission.references(self.user, "ask", "two")[code])
            with self.assertRaises(admission.Denied):
                admission.references(self.user, "development", "one")
            item = dict(source="dap_catalog", assetType="indicator", assetId=code)
            answer = {"data": {"response": {"candidates": [item]}}}
            for identity, session in ((self.user, None), (None, "one"), (None, None)):
                self.assertFalse(admission.validate_delivery(answer, identity, "ask", binding, session))
                self.assertNotIn("indicatorReference", item)
            self.assertTrue(admission.validate_delivery(answer, self.user, "ask", binding, "one"))
            self.assertEqual(item["indicatorReference"], ref)
            self.approve()
            self.assertFalse(admission.validate_delivery(answer, self.user, "ask", binding, "one"))

    def test_account_role_change_and_restore_retire_enrollment(self):
        self.publish()
        self._sql("UPDATE dwp.p_admin_user SET role='viewer' WHERE username='snapshot-viewer'")
        with self.assertRaises(admission.Denied):
            admission.authorized(self.user, "ask")
        self._sql("UPDATE dwp.p_admin_user SET role='maintainer' WHERE username='snapshot-viewer'")
        with self.assertRaises(admission.Denied):
            admission.authorized(self.user, "ask")

    def test_heartbeat_is_read_only_and_orphan_markers_block_legacy(self):
        status = self.publish()
        path = self.root / "admission.sqlite3"
        before = path.read_bytes()
        self.assertEqual(admission.publication_status(read_only=True), status)
        with patch.object(admission.Partition, "read", side_effect=admission.Stale):
            with self.assertRaises(admission.Stale):
                admission.publication_status(read_only=True)
        self.assertEqual(path.read_bytes(), before)
        path.rename(self.root / "disconnected")
        (self.root / "reviewed-admission.json").unlink()
        self.assertTrue(admission.managed(self.root))
        with self.assertRaises(FileNotFoundError):
            admission.publication_status(read_only=True)

    def test_managed_partition_appearing_in_flight_rejects_delivery(self):
        self.publish()
        data = {"data": {"response": {"development": {}}}}
        self.assertFalse(admission.validate_delivery(data, self.user, "development", None, "one"))

    def test_account_disabled_and_restored_without_an_intervening_query(self):
        from backend.app.services.system_management_service import system_management_service
        self.publish()
        system_management_service._update_user_status(self.user.user, "disabled")
        system_management_service._update_user_status(self.user.user, "enabled")
        with self.assertRaises(admission.Denied):
            admission.authorized(self.user, "ask")

    def test_role_changed_and_restored_without_an_intervening_query(self):
        from backend.app.services.system_management_service import system_management_service
        old = self.challenge(self.publish())
        for role in ("viewer", "maintainer"):
            system_management_service._update_user_role(self.user.user, {"role": role})
        with self.assertRaises(admission.Denied):
            admission.challenge(old)

    def test_offline_preview_grants_only_revocation_before_first_publication(self):
        self.approve("ask")
        with patch.object(admission.Partition, "read", side_effect=OSError):
            unavailable = admission.preview()
            self.assertEqual(unavailable["status"], "unavailable")
            self.assertEqual(unavailable["users"], [self.user.user])
        token = unavailable["preview"]
        with self.assertRaises(admission.Stale):
            admission.decide(dict(preview=token, users=[self.user.user], purposes=["ask"]), actor="operator")
        with patch.object(admission.Partition, "read", side_effect=OSError):
            admission.decide(dict(preview=token, users=[], purposes=[]), actor="operator")
        self.assertEqual(admission.preview()["status"], "pending")
        self.approve("ask")
        with self.assertRaises(admission.Stale):
            admission.decide(dict(preview=token, users=[], purposes=[]), actor="operator")

    def _client(self, permissions):
        from fastapi.testclient import TestClient
        from unittest.mock import MagicMock
        from backend.app.authorization.core import AuthorizationService, AuthorizationSubject
        from backend.app.fastapi_app import create_fastapi_app
        repository = MagicMock()
        repository.get_subject.return_value = AuthorizationSubject(self.user.user, self.user.role)
        repository.get_permissions.return_value = set(permissions)
        ask = MagicMock()
        ask.enabled.return_value = True
        return self.enterContext(TestClient(create_fastapi_app(
            identity_resolver=lambda _request: self.user,
            authorization_service_instance=AuthorizationService(repository),
            ai_ask_service_instance=ask,
        )))

    def test_api_scope_requires_readable_dependencies_write_permission_and_fresh_preview(self):
        path = "/api/system/indicator-authorization"
        permissions = {"system:param:read", "indicator:read", "asset:read", "metadata:read"}
        from backend.app.authorization.permissions import PUBLIC_PERMISSION_CODES
        for missing in permissions - set(PUBLIC_PERMISSION_CODES):
            self.assertEqual(self._client(permissions - {missing}).get(path).status_code, 403)
        reader = self._client(permissions)
        info = reader.get(path)
        self.assertEqual(info.status_code, 200)
        self.assertIn("no-store", info.headers["cache-control"])
        decision = dict(preview=info.json()["data"]["preview"], users=[self.user.user], purposes=["ask"])
        self.assertEqual(reader.put(path, json=decision).status_code, 403)
        admin = self._client(permissions | {"system:param:write"})
        self.assertEqual(admin.put(path, json=dict(decision, users=[self.issuer.user])).status_code, 422)
        approved = admin.put(path, json=decision)
        self.assertEqual(approved.status_code, 200)
        self.assertEqual(approved.json()["data"]["status"], "authorized")
        self.assertEqual(admin.put(path, json=decision).status_code, 409)
        revoked = admin.put(path, json=dict(preview=approved.json()["data"]["preview"], users=[], purposes=[]))
        self.assertEqual(revoked.json()["data"]["status"], "pending")

    def test_management_distinguishes_grant_publication_live_probe_and_model(self):
        from types import SimpleNamespace

        path = "/api/system/indicator-authorization"
        client = self._client({"system:param:read", "indicator:read", "asset:read", "metadata:read"})
        config = SimpleNamespace(enabled=True, configured=True, indicator_development_enabled=True)
        settings = SimpleNamespace(availability="enabled", runtime=config)
        with patch("backend.app.services.ai_llm_settings.resolve_llm_settings", return_value=settings), \
                patch.object(retrieval.IndicatorChannel, "capability", return_value="configured") as probe:
            self.approve("ask")
            waiting = client.get(path).json()["data"]
            self.assertTrue(waiting["accountListed"])
            self.assertEqual(waiting["purposeStatus"], {"ask": "not_published", "development": "unauthorized"})
            self.assertNotIn("publishedAt", waiting)
            probe.assert_not_called()
            self.publish()
            live = client.get(path).json()["data"]
            self.assertEqual(live["entityCount"], len(live["metrics"]))
            self.assertGreaterEqual(live["chunkCount"], live["entityCount"])
            self.assertEqual(live["purposeStatus"], {"ask": "configured", "development": "unauthorized"})
            self.assertEqual(live["availability"], {"ask": True, "development": False})
            self.assertEqual(probe.call_count, 1)
            probe.return_value = "unavailable"
            failed = client.get(path).json()["data"]
            self.assertEqual(failed["publishedAt"], live["publishedAt"])
            self.assertEqual(failed["purposeStatus"]["ask"], "unavailable")
            self.assertFalse(failed["availability"]["ask"])
            probe.return_value = "configured"
            config.configured = False
            self.assertEqual(client.get(path).json()["data"]["purposeStatus"]["ask"], "model_unavailable")
            self.approve()
            self.assertFalse(client.get(path).json()["data"]["accountListed"])

    def test_reference_route_revalidates_logged_in_session_and_revocation(self):
        from backend.app.application import SESSION_COOKIE_NAME
        self.publish()
        with patch.dict(os.environ, {"APP_SECRET_KEY": "synthetic-session"}):
            client = self._client({"indicator:read", "metadata:read", "asset:read"})
            code, ref = next(iter(admission.references(self.user, "ask", "one").items()))
            path = "/api/ai/indicator-evidence/ask/" + ref
            client.cookies.set(SESSION_COOKIE_NAME, "one")
            response = client.get(path, follow_redirects=False)
            self.assertEqual(response.status_code, 303)
            self.assertEqual(response.headers["location"], "/indicator-maintenance/" + code)
            self.assertIn("no-store", response.headers["cache-control"])
            client.cookies.set(SESSION_COOKIE_NAME, "other")
            self.assertEqual(client.get(path, follow_redirects=False).status_code, 404)
            client.cookies.set(SESSION_COOKIE_NAME, "one")
            self.approve()
            blocked = client.get(path, follow_redirects=False, headers={"Accept": "text/html"})
            self.assertEqual(blocked.status_code, 404)
            self.assertNotIn(code, blocked.text)
            self.assertNotIn(ref, blocked.text)

    def test_stream_delivery_and_evidence_recheck_session_and_revocation(self):
        import json
        from types import SimpleNamespace
        from urllib.parse import unquote

        from fastapi import FastAPI
        from fastapi.testclient import TestClient

        from backend.app.fastapi.routers import ai_ask as route

        self.publish()
        app = FastAPI()
        revoked = False
        code = admission.current()[0].observations[0].entity.code

        def responder(payload, **kwargs):
            # Simulate an administrator withdrawing authorization during generation.
            if revoked:
                self.approve()
            return route.AiAskResponse(
                status="answered", answer="synthetic-answer-unique",
                citations=[dict(assetId=code, assetType="indicator")],
                candidates=[dict(
                    assetType="indicator", assetId=code, name=code, displayName=code,
                    matchReason="exact", relevance="direct",
                )],
                retrievalStatus="available", generationStatus="completed",
            )

        route._register_ai_ask_routes(app, SimpleNamespace(enabled=lambda: True, ask=responder))
        context = route.RequestContext(identity=self.user)
        app.dependency_overrides[route.require_public_catalog_access] = lambda: True
        app.dependency_overrides[route.get_request_context] = lambda: context
        app.dependency_overrides[route.require_authenticated] = lambda: context
        app.dependency_overrides[route.get_authorization_service] = lambda: self.authorization
        with (
            patch.dict(os.environ, {"APP_SECRET_KEY": "synthetic-session"}),
            TestClient(app, follow_redirects=False) as client,
        ):
            client.cookies.set("session", "one")

            def post():
                response = client.post("/api/ai/ask/stream", json={"query": "订单成交率是什么"})
                self.assertEqual(response.status_code, 200)
                self.assertIn("no-store", response.headers["cache-control"])
                return response.text

            body = post()
            self.assertIn("synthetic-answer-unique", body)
            answers = [
                json.loads(line[5:])["data"]["response"]
                for line in body.splitlines() if line.startswith("data:") and '"response"' in line
            ]
            self.assertEqual(len(answers), 1)
            reference = answers[0]["candidates"][0]["indicatorReference"]
            self.assertEqual(reference, answers[0]["citations"][0]["indicatorReference"])
            path = "/api/ai/indicator-evidence/ask/" + reference
            response = client.get(path)
            self.assertEqual(response.status_code, 303)
            self.assertIn("no-store", response.headers["cache-control"])
            self.assertEqual(unquote(response.headers["location"]), "/indicator-maintenance/" + code)
            client.cookies.set("session", "two")
            self.assertEqual(client.get(path).status_code, 404)
            client.cookies.set("session", "one")
            revoked = True
            denied = post()
            self.assertNotIn("synthetic-answer-unique", denied)
            self.assertNotIn("indicatorReference", denied)
            self.assertEqual(client.get(path).status_code, 404)

    def test_status_bounds_each_purpose_probe_even_with_long_search_timeout(self):
        from backend.app.services.rag_search_http_client import RagSearchHttpClient
        config = wire.CONFIG.model_copy(update={"timeout_ms": 10000})
        with patch.object(RagSearchHttpClient, "_request") as send:
            client = RagSearchHttpClient()
            self.addCleanup(client.close)
            for _ in ("ask", "development"):
                client.probe_indicators(config, token="synthetic", generation="a" * 64)
            self.assertEqual(send.call_count, 2)
            self.assertLessEqual(sum(call.kwargs["timeout_ms"] for call in send.call_args_list), 3000)

    def test_ask_scope_tracks_publication_and_revocation_with_development_disabled(self):
        from types import SimpleNamespace
        from backend.app.application import SESSION_COOKIE_NAME
        from backend.app.fastapi.routers import ai_ask as route
        self.publish()
        client = self._client({"indicator:read", "metadata:read", "asset:read"})
        path = "/api/ai/status"
        headers = {"Prefer": "indicator-development-state"}

        def status():
            response = client.get(path, headers=headers)
            self.assertEqual(response.status_code, 200)
            data = response.json()
            self.assertEqual(data["indicatorDevelopmentState"], "disabled")
            self.assertNotIn("indicatorDevelopmentScope", data)
            return data.get("indicatorAskScope")

        pref = SimpleNamespace(enabled=True, indicator_development_enabled=False)
        with patch.dict(os.environ, {"APP_SECRET_KEY": "synthetic-session"}), patch.object(
            route, "resolve_llm_settings", return_value=SimpleNamespace(preferences=pref),
        ):
            self.assertIsNone(status())
            client.cookies.set(SESSION_COOKIE_NAME, "one")
            first = status()
            self.assertRegex(first, r"^signed_in:[0-9a-f]{64}$")
            self.assertEqual(first, status())
            self.assertNotIn("indicatorAskScope", client.get(path).json())
            client.cookies.set(SESSION_COOKIE_NAME, "two")
            second = status()
            self.assertNotEqual(second, first)
            receipt, lease = self.export()
            admission.accept(self.service, receipt, lease.proof)
            self.assertNotEqual(status(), second)
            self.approve()
            self.assertIsNone(status())
