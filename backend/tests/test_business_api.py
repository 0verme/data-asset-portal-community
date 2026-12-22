"""API-specific approval and authority, including actual SQLite identities and mTLS."""

import json
from copy import deepcopy
from pathlib import Path
from unittest.mock import Mock, patch

from pydantic import ValidationError

from backend.app.contracts.catalog_snapshot import content_hash
from backend.app.contracts.typed_business import Entity, SearchResult
from backend.app.db.business_identity import enroll_business
from backend.app.db.facade import get_db_profile
from backend.app.services.business_projection import Denied, capture
from backend.tests.test_business_projection import PROFILE, writer
from backend.tests.test_typed_indicator_snapshot import CATALOG, TypedSnapshotFixture

PATH = "/api/v2/knowledge/api"
SYSTEM = "INSERT INTO p_system(system_id,system_code,system_name) VALUES(?,?,?)"
API = """INSERT INTO p_api_asset(
    api_pk,api_code,api_name,method_code,path_text,system_id,description_text,
    owner_dept_name,owner_name,remark_desc
) VALUES(?,?,?,'POST','/private/path',?,?,'private dept','private name','private remark')"""


class ApiFixture(TypedSnapshotFixture):
    def setUp(self):
        super().setUp()
        self.root = (self.database.parent / "business").resolve()
        self.directory = self.root / "api"
        self.root.mkdir(mode=0o700)
        self.directory.mkdir(mode=0o700)
        self.cfg = get_db_profile(PROFILE)
        with writer(self.database) as db:
            db.execute(SYSTEM, (1, "SYS_ORBIT", "private system"))
            db.execute(SYSTEM, (2, "SYS_OTHER", "private other"))
            db.execute(API, (1, "API_ORBIT", "轨道计划查询", 1, "查询获准的卫星绕行计划。"))
            db.execute(API, (2, "API_OTHER", "未开放接口", 2, "private excluded"))
        enroll_business(self.cfg, CATALOG, "api")
        self.policy_data = dict(catalogId=CATALOG, workloadId=self.issuer.user, workloadPk=1,
                                scopeKey="4" * 64, roleCode="maintainer", revision=1, entityType="api",
                                grants=[self.api_grant(1)])
        self.save_policy()

    def api_grant(self, pk):
        row, = self._sql("""SELECT a.entity_id,b.entity_id,api_code,api_name,description_text
            FROM dwp.p_machine_api_id a JOIN dwp.p_api_asset ON a.source_pk=api_pk
            JOIN dwp.p_machine_system_id b ON b.source_pk=system_id WHERE api_pk=?""", (pk,))
        return dict(entityId=row[0], parentId=row[1], codeHash=content_hash(row[2]),
                    nameHash=content_hash(row[3]), summaryHash=content_hash(row[4]) if row[4] else None)

    def save_policy(self):
        path = self.directory / "projection.json"
        path.write_text(json.dumps(self.policy_data))
        path.chmod(0o600)

    def current(self):
        return capture(PROFILE, self.directory, self.issuer, "api", catalog=CATALOG)

    def business_port(self, ttl=300):
        return self._start_listener(
            ttl=ttl, catalog=CATALOG, extra=("--business-directory", str(self.root), "--business-type", "api"),
        )[0]


class ApiProjectionTests(ApiFixture):
    def test_fixture_and_result_reference_the_approved_parent(self):
        raw = Path(__file__).resolve().parents[2] / "examples/typed_business_v1/api.json"
        data = json.loads(raw.read_bytes())
        record = data["projection"]["items"][0]
        item = Entity.model_validate(record)
        proof = SearchResult.model_validate(data["result"]).results[0]
        self.assertTrue(proof.matches(item))
        for field, value in (("catalogId", "wrong"), ("entityType", "api"), ("name", "extra")):
            wrong = deepcopy(record)
            wrong["parentRef"][field] = value
            wrong["sourceVersion"] = content_hash({k: v for k, v in wrong.items() if k != "sourceVersion"})
            with self.assertRaises(ValidationError):
                Entity.model_validate(wrong)
        wrong = proof.parentRef.model_copy(update={"entityId": item.ref.entityId})
        self.assertFalse(proof.model_copy(update={"parentRef": wrong}).matches(item))

    def test_only_the_returned_unique_identity_is_eligible_for_selection(self):
        from backend.app.contracts.ai_ask import AiAskRequest
        from backend.app.services.ai_ask_execution_service import AIAskExecutionService
        from backend.app.services.ai_ask_service import AIAskService
        from backend.app.services.business_search import Evidence
        from backend.app.services.retrieval_provider import QuestionRetrieval
        from backend.tests.test_business_search import OWNER, SELECTION, SERVICE

        with writer(self.database) as db:
            db.execute(API, (3, "API_ALT", "轨道计划查询", 1, "另一种计划登记。"))
        self.policy_data.update(revision=2, grants=[self.api_grant(1), self.api_grant(3)])
        self.save_policy()
        facts = self.current()
        original, other = sorted(facts.items, key=lambda x: x.code, reverse=True)
        evidence = Evidence(self.directory, "test", Mock(), SERVICE, facts, "test")
        llm = Mock()
        llm.is_enabled.return_value = True
        llm.complete_json.return_value = SELECTION
        service = AIAskExecutionService(AIAskService(Mock(), llm), Mock())
        plan = QuestionRetrieval("external", "internal", OWNER, (("external", Mock()),))

        def ask(query):
            return service.ask(AiAskRequest(query=query), profile="internal", subject=OWNER,
                               retrieval=plan, request_id="test")

        with patch("backend.app.services.ai_ask_business.authorized", return_value=evidence), patch(
            "backend.app.services.ai_ask_business.discover", return_value=([other, original], False)
        ) as discovery:
            self.assertFalse(ask("API 轨道计划查询 的描述是什么？").citations)
            llm.complete_json.assert_not_called()
            query = "API API_ORBIT 的描述是什么？"
            response = ask(query)
            self.assertEqual(response.status, "answered")
            self.assertEqual(response.citations[0].asset_id, evidence.candidate(original).asset_id)
            payload = llm.complete_json.call_args.kwargs["user_payload"]
            self.assertEqual([v["name"] for v in payload["candidates"]], ["API_ORBIT"])
            self.assertNotIn(other.summary, str(payload))
            self.assertNotIn(original.parentRef.entityId, str(payload))
            discovery.return_value = ([other], False)
            self.assertFalse(ask(query).citations)
            llm.complete_json.assert_called_once()

    def test_parent_rotation_cannot_reuse_an_approved_identity(self):
        original, = self.current().items
        with writer(self.database) as db:
            db.execute("UPDATE p_system SET is_deleted='Y' WHERE system_id=1")
            db.execute("UPDATE p_system SET is_deleted='N' WHERE system_id=1")
        with self.assertRaises(Denied):
            self.current()
        self.policy_data.update(revision=2, grants=[self.api_grant(1)])
        self.save_policy()
        new, = self.current().items
        self.assertEqual(original.ref, new.ref)
        self.assertNotEqual(original.parentRef, new.parentRef)
        self.assertNotEqual(original.sourceVersion, new.sourceVersion)

    def test_no_approval_inheritance_from_legacy_or_reassigned_system(self):
        for n, parent in enumerate((None, 2), 1):
            with writer(self.database) as db:
                db.execute("UPDATE p_api_asset SET downstream_system_id=1,system_id=? WHERE api_pk=1", (parent,))
            self.policy_data.update(revision=n)
            self.save_policy()
            with self.assertRaises(Denied):
                self.current()

    def test_recreate_does_not_restore_either_identity(self):
        old, = self.current().items
        with writer(self.database) as db:
            db.execute("DELETE FROM p_api_asset WHERE api_pk=1")
            db.execute("DELETE FROM p_system WHERE system_id=1")
            db.execute(SYSTEM, (1, "SYS_ORBIT", "private replacement"))
            db.execute(API, (1, "API_ORBIT", old.name, 1, old.summary))
        self.assertNotEqual(self.api_grant(1)["entityId"], old.ref.entityId)
        self.assertNotEqual(self.api_grant(1)["parentId"], old.parentRef.entityId)
        with self.assertRaises(Denied):
            self.current()

    def test_both_read_permissions_and_per_item_parent_are_required(self):
        # Public catalog codes are inherited, not individually assignable to roles.
        # Check the effective set and separately revoke an actual role-controlled grant.
        for n, missing in enumerate(("api_asset:read", "asset:read"), 1):
            self.policy_data.update(revision=n)
            self.save_policy()
            permissions = {"metadata:read", "api_asset:read", "asset:read"} - {missing}
            with patch("backend.app.services.business_projection.AuthorizationService.get_permissions",
                       return_value=tuple(permissions)), self.assertRaises(Denied):
                self.current()
        self.policy_data.update(revision=3)
        self.save_policy()
        self._sql("DELETE FROM dwp.p_role_permission WHERE permission_code='metadata:read'")
        with self.assertRaises(Denied):
            self.current()
        del self.policy_data["grants"][0]["parentId"]
        self.policy_data.update(revision=3)
        self.save_policy()
        with self.assertRaises(ValidationError):
            self.current()

    def test_mtls_only_one_type_and_parent_disable_retires_the_batch(self):
        port = self.business_port()
        for kind in ("report", "system"):
            self.assertEqual(self.request(port, "POST", f"/api/v2/knowledge/{kind}")[0], 422)
        status, batch, instance = self.request(port, "POST", PATH)
        self.assertEqual(status, 201, batch)
        self.assertEqual(batch["items"], [self.current().items[0].wire()])
        self.assertNotIn("private", json.dumps(batch))
        self.assertNotIn("API_OTHER", json.dumps(batch))
        headers = {"X-DAP-Grant": batch["binding"]["grantId"], "X-DAP-Snapshot-Instance": instance}
        with writer(self.database) as db:
            db.execute("UPDATE p_system SET status_code='disabled' WHERE system_id=1")
        self.assertEqual(self.request(port, "POST", PATH + "/confirm", headers=headers)[0], 409)
        with writer(self.database) as db:
            db.execute("UPDATE p_system SET status_code='enabled' WHERE system_id=1")
        self.assertEqual(self.request(port, "POST", PATH)[0], 409)
