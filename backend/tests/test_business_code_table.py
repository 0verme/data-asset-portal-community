"""Exercise actual registration, header-only reads, conflicts and hard deletion."""

import json
from pathlib import Path

from pydantic import ValidationError

from backend.app.contracts.ai_ask import AiAskCandidate, AiAskCitation
from backend.app.contracts.catalog_snapshot import content_hash
from backend.app.contracts.typed_business import Entity, SearchResult
from backend.app.db.business_identity import enroll_business
from backend.app.db.facade import get_db_profile
from backend.app.services.business_projection import Denied, Policy, capture
from backend.tests.test_business_projection import PROFILE, writer
from backend.tests.test_typed_indicator_snapshot import CATALOG, TypedSnapshotFixture

PATH = "/api/v2/knowledge/code_table"
HEADER = """INSERT INTO p_manual_code_table(
    table_id,table_code,table_name,table_style,owner_name,remark
) VALUES(?,?,?,'enum','private owner','private remark')"""


class CodeTableFixture(TypedSnapshotFixture):
    def setUp(self):
        super().setUp()
        self.root = (self.database.parent / "business").resolve()
        self.root.mkdir(mode=0o700)
        self.directory = self.root / "code_table"
        self.directory.mkdir(mode=0o700)
        self.cfg = get_db_profile(PROFILE)
        with writer(self.database) as db:
            db.execute(HEADER, (1, "CT_PHASE", "月相分类"))
            db.execute(HEADER, (2, "CT_HIDDEN", "未开放码值表"))
            db.execute("""INSERT INTO p_code_item(item_id,category_code,item_code,item_name,item_value)
                          VALUES(91001,'CT_PHASE','X','private label','private value')""")
        enroll_business(self.cfg, CATALOG, "code_table")
        self.policy_data = dict(catalogId=CATALOG, workloadId=self.issuer.user, workloadPk=1,
                                scopeKey="4" * 64, roleCode="maintainer", revision=1, entityType="code_table",
                                grants=[self.code_table_grant(1)])
        self.save_policy()

    def code_table_grant(self, pk):
        row, = self._sql("""SELECT entity_id,table_code,table_name
            FROM dwp.p_machine_code_table_id JOIN dwp.p_manual_code_table ON source_pk=table_id
            WHERE source_pk=?""", (pk,))
        return dict(entityId=row[0], codeHash=content_hash(row[1]), nameHash=content_hash(row[2]), summaryHash=None)

    def save_policy(self):
        path = self.directory / "projection.json"
        path.write_text(json.dumps(self.policy_data))
        path.chmod(0o600)

    def current(self):
        return capture(PROFILE, self.directory, self.issuer, "code_table", catalog=CATALOG)

    def business_port(self, ttl=300):
        return self._start_listener(
            ttl=ttl, catalog=CATALOG, extra=("--business-directory", str(self.root), "--business-type", "code_table"),
        )[0]


class CodeTableProjectionTests(CodeTableFixture):
    def approve(self, pk):
        self.policy_data.update(revision=self.policy_data["revision"] + 1, grants=[self.code_table_grant(pk)])
        self.save_policy()

    def test_header_proposal_never_grants_values_or_summary(self):
        path = Path(__file__).resolve().parents[2] / "examples/typed_business_v1/code_table.json"
        case = json.loads(path.read_bytes())
        raw = case["projection"]["items"][0]
        hit = SearchResult.model_validate(case["result"]).results[0]
        self.assertTrue(hit.matches(Entity.model_validate(raw)))
        for extra in ({"summary": "unapproved"}, {"code": "X"}, {"code": "ABC-DEF"}, {"values": []}):
            changed = dict(raw, **extra)
            changed["sourceVersion"] = content_hash({k: v for k, v in changed.items() if k != "sourceVersion"})
            with self.assertRaises(ValidationError):
                Entity.model_validate(changed)
        self.policy_data["grants"][0]["summaryHash"] = content_hash("private remark")
        with self.assertRaises(ValidationError):
            Policy.model_validate(self.policy_data)

    def test_only_explicit_headers_and_immutable_external_references(self):
        facts = self.current()
        item, = facts.items
        self.assertEqual((item.code, item.name, item.summary, item.parentRef), ("CT_PHASE", "月相分类", None, None))
        self.assertNotIn("private", str(facts))
        with writer(self.database) as db:
            db.execute("UPDATE p_code_item SET item_value='Y' WHERE item_id=91001")
            db.execute("UPDATE p_manual_code_table SET remark='excluded' WHERE table_id=1")
        self.assertEqual(facts, self.current())
        locator = "b1." + item.ref.entityId + "." + "a" * 64
        fields = dict(assetType="code_table", assetId=locator, name=item.code, displayName=item.name,
                      matchReason="登记一致")
        AiAskCandidate(**fields)
        for extra in ({"retrievalSource": "local"}, {"description": "private"}, {"assetId": item.code}):
            with self.assertRaises(ValidationError):
                AiAskCandidate(**dict(fields, **extra))
        with self.assertRaises(ValidationError):
            AiAskCitation(assetType="code_table", assetId=item.code)

    def test_hard_delete_and_recreate_same_pk_and_code_never_restore_a_grant(self):
        original, = self.current().items
        with writer(self.database) as db:
            db.execute("DELETE FROM p_manual_code_table WHERE table_id=1")
            db.execute(HEADER, (1, "CT_PHASE", "月相分类"))
        self.assertNotEqual(self.code_table_grant(1)["entityId"], original.ref.entityId)
        with self.assertRaises(Denied):
            self.current()
        self.approve(1)
        latest, = self.current().items
        self.assertNotEqual(latest.sourceVersion, original.sourceVersion)

    def test_unambiguous_current_enabled_manual_groups_only(self):
        for code in ("ORDER_STATUS", "REPORT_TYPE", "RAG_SEARCH_CONFIG"):
            with self.subTest(code=code):
                with writer(self.database) as db:
                    db.execute("UPDATE p_manual_code_table SET table_code=? WHERE table_id=1", (code,))
                self.approve(1)
                with self.assertRaises(Denied):
                    self.current()
        self.approve(2)
        self.assertEqual(1, len(self.current().items))
        with writer(self.database) as db:
            db.execute("""INSERT INTO p_code_category(category_id,category_code,category_name)
                          VALUES(98001,' ct_hidden ','unapproved group')""")
        with self.assertRaises(Denied):
            self.current()
        with writer(self.database) as db:
            db.execute("DELETE FROM p_code_category WHERE category_id=98001")
        with self.assertRaises(Denied):
            self.current()
        self.approve(2)
        self.assertEqual(1, len(self.current().items))
        with writer(self.database) as db:
            db.execute(HEADER, (3, " ct_hidden ", "重复头"))
        with self.assertRaises(Denied):
            self.current()

    def test_legacy_group_ownership_uses_the_registration_normalization(self):
        for value in ("\u3000ct_phase\u3000", "\u00a0ct_phase\u00a0", "ct_pha\u017fe"):
            self.assertEqual(value.strip().upper(), "CT_PHASE")
            for kind in ("header", "category"):
                with self.subTest(value=value, kind=kind):
                    self.approve(1)
                    self.assertEqual(len(self.current().items), 1)
                    with writer(self.database) as db:
                        if kind == "header":
                            db.execute(HEADER, (8, value, "历史表头"))
                        else:
                            db.execute(
                                "INSERT INTO p_code_category(category_id,category_code,category_name) VALUES(8,?,?)",
                                (value, "历史分类"),
                            )
                    try:
                        with self.assertRaises(Denied):
                            self.current()
                    finally:
                        with writer(self.database) as db:
                            db.execute("DELETE FROM p_manual_code_table WHERE table_id=8")
                            db.execute("DELETE FROM p_code_category WHERE category_id=8")
                    with self.assertRaises(Denied):
                        self.current()

    def test_disable_between_grant_and_confirmation_denies_the_batch(self):
        port = self.business_port()
        status, batch, instance = self.request(port, "POST", PATH)
        self.assertEqual(status, 201, batch)
        self.assertNotIn("private", str(batch))
        self.assertEqual(self.request(port, "POST", "/api/v2/knowledge/report")[0], 422)
        self.assertEqual(self.request(port, "POST", "/api/v2/knowledge/code_value")[0], 422)
        headers = {"X-DAP-Grant": batch["binding"]["grantId"], "X-DAP-Snapshot-Instance": instance}
        with writer(self.database) as db:
            db.execute("UPDATE p_manual_code_table SET status_code='disabled' WHERE table_id=1")
        self.assertEqual(self.request(port, "POST", PATH + "/confirm", headers=headers)[0], 409)
        with writer(self.database) as db:
            db.execute("UPDATE p_manual_code_table SET status_code='enabled' WHERE table_id=1")
        self.assertEqual(self.request(port, "POST", PATH)[0], 409)
