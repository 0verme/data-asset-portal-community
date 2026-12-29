"""Only a registered word root plus its individually approved description may be cited."""

import json
from pathlib import Path
from types import SimpleNamespace

from pydantic import ValidationError

from backend.app.contracts.ai_ask import AiAskCandidate, AiAskCitation
from backend.app.contracts.catalog_snapshot import content_hash
from backend.app.contracts.typed_business import Entity, SearchResult
from backend.app.db.business_identity import enroll_business
from backend.app.db.facade import get_db_profile
from backend.app.services.ai_ask_business import _target
from backend.app.services.business_projection import Denied, capture
from backend.tests.test_business_projection import PROFILE, writer
from backend.tests.test_typed_indicator_snapshot import CATALOG, TypedSnapshotFixture

PATH = "/api/v2/knowledge/root"
ROOT = """INSERT INTO p_root_item(
    root_id,root_abbr,root_cn_name,root_desc,root_en_name,root_example,category_name
) VALUES(?,?,?,?,'private full name','private example','private category')"""


class RootFixture(TypedSnapshotFixture):
    def setUp(self):
        super().setUp()
        self.root = (self.database.parent / "business").resolve()
        self.directory = self.root / "root"
        self.root.mkdir(mode=0o700)
        self.directory.mkdir(mode=0o700)
        self.cfg = get_db_profile(PROFILE)
        with writer(self.database) as db:
            db.execute(ROOT, (1, "luna", "月球", "月球观测所使用的天体术语。"))
            db.execute(ROOT, (2, "other", "未开放词根", "private excluded"))
        enroll_business(self.cfg, CATALOG, "root")
        self.policy_data = dict(catalogId=CATALOG, workloadId=self.issuer.user, workloadPk=1,
                                scopeKey="5" * 64, roleCode="maintainer", revision=1, entityType="root",
                                grants=[self.root_grant(1)])
        self.save_policy()

    def root_grant(self, pk):
        row, = self._sql("""SELECT entity_id,root_abbr,root_cn_name,root_desc
            FROM dwp.p_machine_root_id JOIN dwp.p_root_item ON source_pk=root_id
            WHERE source_pk=?""", (pk,))
        return dict(entityId=row[0], codeHash=content_hash(row[1]), nameHash=content_hash(row[2]),
                    summaryHash=content_hash(row[3]) if row[3] else None)

    def save_policy(self):
        path = self.directory / "projection.json"
        path.write_text(json.dumps(self.policy_data))
        path.chmod(0o600)

    def current(self):
        return capture(PROFILE, self.directory, self.issuer, "root", catalog=CATALOG)

    def business_port(self, ttl=300):
        return self._start_listener(
            ttl=ttl, catalog=CATALOG, extra=("--business-directory", str(self.root), "--business-type", "root"),
        )[0]


class RootProjectionTests(RootFixture):
    def test_profile_checks_abbreviation_without_widening_report_or_api_codes(self):
        for name in ("root", "root-minimal", "api", "report"):
            path = Path(__file__).resolve().parents[2] / f"examples/typed_business_v1/{name}.json"
            data = json.loads(path.read_bytes())
            raw = data["projection"]["items"][0]
            item = Entity.model_validate(raw)
            hit = SearchResult.model_validate(data["result"]).results[0]
            self.assertTrue(hit.matches(item))
            for code in (("LUNA", "a_b", "a" * 65) if item.ref.entityType == "root" else ("luna", "A")):
                raw["code"] = code
                raw["sourceVersion"] = content_hash({k: v for k, v in raw.items() if k != "sourceVersion"})
                with self.assertRaises(ValidationError):
                    Entity.model_validate(raw)

    def test_enrolled_root_unique_trigger_preserves_identity_on_a_lost_insert(self):
        from unittest.mock import patch
        from backend.app.services.operation_log_service import OperationLogService
        from backend.app.services.root_service import RootAlreadyExistsError, RootService
        from backend.app.services.write_conflicts import ConcurrentWriteError

        service = RootService()
        existing = self.root_grant(1)
        row = {"abbr": "third", "cn": "新", "cat": "业务"}
        with patch("backend.app.services.root_service.operation_log_service", OperationLogService()):
            # Use the live registered trigger, including the case where the
            # requested abbreviation remains free but the allocated PK is stale.
            with patch.object(service, "_next_id", side_effect=[1, 1]), self.assertRaises(ConcurrentWriteError):
                service.create_root(row)
            with patch.object(service, "_next_id", side_effect=[1, 1]), self.assertRaises(ConcurrentWriteError):
                service.import_roots({"items": [row]}, summary=True)
            # A late code collision must still use the domain error after rollback.
            check = service._ensure_available
            calls = []

            def miss_once(abbr):
                calls.append(abbr)
                if len(calls) > 1:
                    check(abbr)

            with patch.object(service, "_ensure_available", side_effect=miss_once), self.assertRaises(
                RootAlreadyExistsError,
            ):
                service.create_root(dict(row, abbr="luna"))
            self.assertEqual(["luna", "luna"], calls)
        self.assertEqual(existing, self.root_grant(1))
        self.assertEqual({1, 2}, {n for n, in self._sql("SELECT source_pk FROM p_machine_root_id")})

    def test_abbreviation_rename_and_delete_reuse(self):
        original, = self.current().items
        with writer(self.database) as db:
            db.execute("UPDATE p_root_item SET root_abbr='categories' WHERE root_id=1")
        with self.assertRaises(Denied):
            self.current()
        self.policy_data.update(revision=2, grants=[self.root_grant(1)])
        self.save_policy()
        renamed, = self.current().items
        self.assertEqual(renamed.ref, original.ref)
        self.assertNotEqual(renamed.sourceVersion, original.sourceVersion)
        with writer(self.database) as db:
            db.execute("DELETE FROM p_root_item WHERE root_id=1")
            db.execute(ROOT, (1, renamed.code, renamed.name, renamed.summary))
        self.assertNotEqual(self.root_grant(1)["entityId"], original.ref.entityId)
        with self.assertRaises(Denied):
            self.current()

    def test_no_category_parent_or_inferred_term(self):
        self.policy_data["grants"][0]["parentId"] = self.root_grant(1)["entityId"]
        self.save_policy()
        with self.assertRaises(ValidationError):
            self.current()
        self.policy_data.update(revision=2, entityType="term", grants=[self.root_grant(1)])
        self.save_policy()
        with self.assertRaises(ValidationError):
            self.current()

    def test_mtls_export_cannot_include_extra_attributes_or_unapproved_description(self):
        self.policy_data["grants"][0]["summaryHash"] = None
        self.save_policy()
        port = self.business_port()
        for kind in ("api", "report", "term"):
            self.assertEqual(self.request(port, "POST", f"/api/v2/knowledge/{kind}")[0], 422)
        status, batch, instance = self.request(port, "POST", PATH)
        self.assertEqual(status, 201, batch)
        item, = batch["items"]
        self.assertEqual(item["code"], "luna")
        self.assertIsNone(item["parentRef"])
        self.assertIsNone(item["summary"])
        self.assertNotIn("private", json.dumps(batch))
        headers = {"X-DAP-Grant": batch["binding"]["grantId"], "X-DAP-Snapshot-Instance": instance}
        self._sql("DELETE FROM dwp.p_role_permission WHERE permission_code='metadata:read'")
        self.assertEqual(self.request(port, "POST", PATH + "/confirm", headers=headers)[0], 403)
        self._sql("INSERT INTO dwp.p_role_permission VALUES('maintainer','metadata:read')")
        self.assertEqual(self.request(port, "POST", PATH)[0], 409)

    def test_registered_root_field_labels_only_select_an_already_returned_item(self):
        evidence = SimpleNamespace(facts=self.current())
        item, = evidence.facts.items
        for question, role in (("词根 月球 的缩写是什么？", "编码"), ("词根 luna 的中文含义是什么？", "名称")):
            with self.subTest(question=question):
                self.assertEqual(_target("root", question, evidence, [item]), (item, role))
                self.assertEqual(_target("root", question, evidence, []), (None, None))
        self.assertEqual(_target("root", "词根 luna 的英文全称是什么？", evidence, [item]), (None, None))
        self.assertEqual(_target("report", "报表 月球 的缩写是什么？", evidence, [item]), (None, None))

    def test_registered_chinese_name_needs_no_optional_definition(self):
        from unittest.mock import Mock, patch

        from backend.app.contracts.ai_ask import AiAskRequest
        from backend.app.services.ai_ask_execution_service import AIAskExecutionService
        from backend.app.services.ai_ask_service import AIAskService
        from backend.app.services.answer_evidence import AnswerScope, _description_gap
        from backend.app.services.business_search import Evidence
        from backend.tests.test_business_search import OWNER, SELECTION, SERVICE, external_plan

        self.policy_data["grants"][0]["summaryHash"] = None
        self.save_policy()
        facts = self.current()
        item, = facts.items
        evidence = Evidence(self.directory, "test", Mock(), SERVICE, facts, "test")
        llm = Mock()
        llm.complete_json.return_value = SELECTION
        service = AIAskExecutionService(AIAskService(Mock(), llm), Mock())
        plan = external_plan(Mock())

        def ask(query):
            return service.ask(AiAskRequest(query=query), profile="internal", subject=OWNER,
                               retrieval=plan, request_id="test")

        original = "词根 luna 的中文含义是什么？"
        with patch("backend.app.services.ai_ask_business.authorized", return_value=evidence), patch(
            "backend.app.services.ai_ask_business.discover", return_value=([item], False)
        ) as discover:
            response = ask(original)
            self.assertEqual(response.status, "answered")
            self.assertEqual(len(response.citations), 1)
            self.assertIn("月球", response.answer)
            self.assertFalse(response.candidates[0].description)
            self.assertEqual(discover.call_count, 1)
            self.assertEqual(llm.complete_json.call_args.kwargs["user_payload"]["query"], original)
            self.assertFalse(ask("词根 luna 的释义是什么？").citations)
            self.assertEqual(llm.complete_json.call_count, 1)
        generic = AnswerScope("general", [evidence.candidate(item)])
        self.assertTrue(_description_gap(original, [(generic.allowed[0], "direct")], generic))

    def test_only_external_bound_ask_root_identity(self):
        locator = "b1." + self.root_grant(1)["entityId"] + "." + "a" * 64
        fields = dict(name="luna", displayName="月球", matchReason="登记一致")
        valid = dict(assetType="root", assetId=locator)
        AiAskCandidate(**valid, **fields)
        AiAskCitation(**valid)
        with self.assertRaises(ValidationError):
            AiAskCandidate(**valid, **fields, retrievalSource="local")
        for bad in ("luna", "categories", locator[:-1], 1):
            with self.assertRaises(ValidationError):
                AiAskCitation(assetType="root", assetId=bad)
            with self.assertRaises(ValidationError):
                AiAskCandidate(assetType="root", assetId=bad, **fields)
