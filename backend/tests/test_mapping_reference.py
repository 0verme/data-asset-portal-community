"""Cross-module P5 lifecycle through authenticated HTTP and the existing importers."""

import copy
import unittest
from uuid import uuid4

from sqlalchemy import delete, update

from backend.app.contracts.metadata_ingestion import LineageMetadataIngestionRequest
from backend.app.db.core import execute_core
from backend.app.db.tables import (
    admin_user, asset_field, asset_table, lineage_edge, lineage_node, lineage_snapshot, mapping_field,
    rbac_role_permission, upstream_system,
)
from backend.app.services.metadata_ingestion_service import MetadataIngestionService
from backend.tests import test_manual_governance as p3
from backend.tests import test_parameter_dictionary_boundary as p2
from backend.tests.test_lineage_impact import retail_fixture
from backend.tests.test_metadata_ingestion import asset_request


class MappingReferenceTests(unittest.TestCase):
    def test_reference_lifecycle(self):
        fix = p2.ParameterDictionaryBoundaryTests()
        self.addCleanup(fix.doCleanups)
        fix.setUp()
        request = fix.request
        def get(path):
            return request("GET", path, 200)

        fix.insert(upstream_system, system_pk=81101, system_id="P5", system_name="演示来源", system_abbr="P5",
                   db_type="postgres", host_name="fixture.invalid", status_code="enabled", unload_count=0, is_deleted="N", created_by="fixture")
        mapping = {"sourceSystemId": 81101, "sourceTable": "orders", "targetTable": "dwd_orders",
                   "fields": [{"sourceField": key, "targetField": key, "fieldOrder": pos}
                              for pos, key in enumerate(("country", "currency"), 1)]}
        imported = request("POST", "/api/field-mappings/import", 200, json={"items": [mapping]})
        self.assertEqual(imported["summary"]["createdFieldCount"], 2)
        fields = get("/api/field-mappings/fields?sourceSystemId=81101")["items"]
        paths = [f"/api/field-mappings/fields/{f['fieldPk']}/references" for f in fields]
        csv_export = "/api/field-mappings/export?sourceSystemId=81101&view=field"
        old_csv = fix.client.get(csv_export).content
        self.assertIn("映射规则", old_csv.decode("utf-8-sig"))
        regs = []
        ingestion = MetadataIngestionService()
        for name, schema in [("instance-a", "ref"), ("instance-b", "ref"), ("instance-a", "ref2")]:
            payload = asset_request(source_name=name, external_id=schema + ".codes", name="codes")
            payload.assets[0].schema_name = schema
            payload.assets[0].qualified_name = schema + ".codes"
            ingestion.ingest_assets(payload)
            asset_id = max(row[0] for row in fix.rows(asset_table))
            item = request("POST", p3.ROOT, 201, json={**p3.DATA, "assetId": asset_id})["data"]
            regs.append((item, get(f"/api/assets/{asset_id}/fields")["items"][0]["fieldId"]))
        first, field_id = regs[0]
        table = p3.ROOT + "/" + str(first["tableId"])
        reverse = table + "/mapping-references"
        edition = {"authority": "示例", "standardCode": "COUNTRY", "edition": "2024", "scheme": "alpha",
                   "evidenceRef": "合成说明", "reason": "合成验收"}
        request("POST", table + "/standards", 200, headers={"If-Match": '"1"'}, json=edition)
        old = get(table + "/standards")["items"][0]["id"]
        self.assertEqual([], get(table + "/lineage-links")["items"])
        facts = retail_fixture()
        facts["source"] = payload.source.model_dump(by_alias=True)
        for node in facts["nodes"]:
            node["attributes"].update(environment=payload.source.namespace, sourceProfile=payload.source.name)
        facts["nodes"][0].update(name="codes", schema="ref")
        facts["nodes"][0]["attributes"]["assetId"] = first["assetId"]
        ingestion.ingest_lineage(LineageMetadataIngestionRequest.model_validate(facts))
        original = [fix.rows(t) for t in (lineage_snapshot, lineage_node, lineage_edge)]
        links = get(table + "/lineage-links")["items"]
        self.assertGreaterEqual(len(links), 2)
        self.assertEqual({"3"}, {l["rootId"] for l in links})
        for item, _ in regs[1:]:
            self.assertEqual([], get(f"{p3.ROOT}/{item['tableId']}/lineage-links")["items"])

        body = dict(tableId=first["tableId"], registrationVersion=2, assetId=first["assetId"], fieldId=field_id,
                    standardVersionId=old, sourceRole="AUX_LOOKUP", joinCondition="orders.code = ref.code",
                    processingNote="CASE WHEN code = '004' THEN name END " * 8, mappingRevision=get(paths[0])["mappingRevision"])
        link = paths[0] + "/" + str(uuid4())
        for override in ({"fieldId": regs[1][1]}, {"standardVersionId": old + 1}):
            request("PUT", link, 422, json={**body, **override})
        request("PUT", link, 409, json={**body, "assetId": regs[1][0]["assetId"]})
        request("PUT", link, 200, json=body)
        request("PUT", link, 200, json=body)
        request("PUT", link, 409, json={**body, "processingNote": "不同请求"})
        request("PUT", paths[0] + "/" + str(uuid4()), 409, json=body)
        for item, other_field in regs[1:]:
            request("PUT", paths[0] + "/" + str(uuid4()), 200, json={
                **body, "tableId": item["tableId"], "assetId": item["assetId"], "registrationVersion": 1,
                "fieldId": other_field, "standardVersionId": None})
        request("PUT", paths[1] + "/" + str(uuid4()), 200, json={
            **body, "mappingRevision": get(paths[1])["mappingRevision"]})
        self.assertEqual(old_csv, fix.client.get(csv_export).content)
        self.assertEqual(3, len(get(paths[0])["items"]))
        self.assertEqual(2, len(get(reverse + f"?fieldId={field_id}&standardVersionId={old}")["items"]))
        self.assertTrue(get(reverse + "?pageSize=1")["hasMore"])
        for path in (paths[0], reverse):
            full = get(path)
            pages = [get(path + f"?page={i}&pageSize=1") for i in range(1, len(full["items"]) + 1)]
            self.assertEqual(full["items"], [page["items"][0] for page in pages])
            self.assertEqual([True] * (len(pages) - 1) + [False], [page["hasMore"] for page in pages])
            self.assertEqual({**full, "items": [], "hasMore": False}, get(path + f"?page={2**72}"))
        request("POST", table + "/standards", 200, headers={"If-Match": '"2"'}, json={**edition, "edition": "2026"})
        request("POST", f"{table}/standards/{old}/retire", 200, headers={"If-Match": '"3"'}, json={"reason": "新版"})
        self.assertTrue(all(r["edition"] == "2024" and r["editionStatus"] == "retired" for r in get(reverse)["items"]))
        changed = copy.deepcopy(mapping)
        changed["fields"][0]["mappingRule"] = "新版说明"
        request("POST", "/api/field-mappings/import", 200, json={"items": [changed]})
        self.assertEqual("REVIEW", get(paths[0])["items"][0]["status"])
        execute_core(fix.profile, update(asset_field).where(asset_field.c.field_id == field_id).values(is_deleted="Y"))
        self.assertTrue(all(r["status"] == "UNAVAILABLE" and not r["assetAvailable"] for r in get(reverse)["items"]))
        execute_core(fix.profile, update(asset_field).where(asset_field.c.field_id == field_id).values(is_deleted="N"))
        execute_core(fix.profile, update(asset_table).where(asset_table.c.asset_id == first["assetId"]).values(is_deleted="Y"))
        self.assertFalse(get(reverse)["items"][0]["assetAvailable"])
        self.assertEqual([], get(table + "/lineage-links")["items"])
        execute_core(fix.profile, update(asset_table).where(asset_table.c.asset_id == first["assetId"]).values(is_deleted="N"))
        request("DELETE", link, 200)
        request("DELETE", link, 200)
        request("POST", table + "/unbind", 200, headers={"If-Match": '"4"'}, json={"reason": "解除登记"})
        request("POST", table + "/bind", 200, headers={"If-Match": '"5"'}, json={**p3.DATA, "assetId": first["assetId"]})
        self.assertEqual({"UNBOUND", "REVOKED"}, {r["status"] for r in get(reverse)["items"]})
        execute_core(fix.profile, update(mapping_field).where(mapping_field.c.field_pk == fields[0]["fieldPk"]).values(is_deleted="Y"))
        self.assertTrue(any(not r["mappingAvailable"] for r in get(reverse)["items"]))
        self.assertEqual(original, [fix.rows(t) for t in (lineage_snapshot, lineage_node, lineage_edge)])
        execute_core(fix.profile, delete(rbac_role_permission).where(
            rbac_role_permission.c.role_code == "admin", rbac_role_permission.c.permission_code == "field_mapping:write"))
        request("DELETE", link, 403)
        request("GET", reverse, 200)
        execute_core(fix.profile, update(admin_user).where(admin_user.c.username == "p2-admin").values(status="DISABLED"))
        request("GET", reverse, 401)
        request("GET", table + "/lineage-links", 401)
        fix.client.headers.pop("x-fixture-role")
        request("GET", reverse, 401)
