"""Release scenario linking a reviewed static source to a versioned field reference."""

import unittest
from uuid import uuid4

from sqlalchemy import select

from backend.app.contracts.metadata_ingestion import AssetMetadataIngestionRequest, LineageMetadataIngestionRequest
from backend.app.contracts.reconciliation import digest
from backend.app.db.core import fetch_all_core
from backend.app.db.manual_governance import registration
from backend.app.db.reconciliation_v1 import batch, row, target
from backend.app.db.tables import (
    asset_table, lineage_edge, lineage_node, lineage_snapshot, upstream_system,
)
from backend.app.services.metadata_ingestion_service import MetadataIngestionService
from backend.tests import test_manual_governance as manual
from backend.tests import test_parameter_dictionary_boundary as dictionary
from backend.tests import test_reference_candidates as candidates


SOURCE = "DEMO.CHECKOUT_STATUS_MAP"
TARGETS = ("DEMO.FACT_ORDERS", "DEMO.ORDER_CHECKS")
SOURCE_COLUMNS = ("source_status", "target_status")
GOVERNANCE = {
    "governanceKind": "MAPPING",
    "purpose": "合成订单状态对照",
    "maintainer": "合成订单数据组",
    "maintenanceSourceKind": "WAREHOUSE_MANAGED",
    "maintenanceRef": "合成数仓 fixture_db.DEMO.CHECKOUT_STATUS_MAP",
    "reason": "验证物理资产及字段映射引用",
}
EDITION = {
    "authority": "合成订单数据组",
    "standardCode": "DEMO-ORDER-STATUS",
    "scheme": "checkout-to-warehouse",
    "edition": "fixture-2026-01",
    "evidenceRef": "合成订单状态规范",
    "reason": "验证按版次引用",
}
JOIN_CONDITION = "orders.status = checkout_status_map.source_status"


def publish_status_facts(profile):
    # Reuse the Toolkit contract fixture and its same-batch program evidence.
    names = dict(zip((candidates.SOURCE, *candidates.TARGETS), (SOURCE, *TARGETS), strict=True))
    lineage = candidates.lineage_payload()
    assets = [{
        "externalId": name, "qualifiedName": name, "name": name.split(".")[1],
        "database": "fixture_db", "schema": "DEMO",
        "fields": [{"name": field, "dataType": "varchar(16)", "ordinalPosition": index}
                   for index, field in enumerate(SOURCE_COLUMNS if name == SOURCE else ("id",), 1)],
    } for name in names.values()]
    ingestion = MetadataIngestionService()
    ingestion.ingest_assets(AssetMetadataIngestionRequest.model_validate({
        "contractVersion": "1.0", "source": lineage["source"], "collector": lineage["collector"], "assets": assets,
    }))
    source_key = digest({**lineage["source"], "instance": ""})
    _, rows = fetch_all_core(profile, select(asset_table.c.external_id, asset_table.c.asset_id).where(
        asset_table.c.source_key == source_key, asset_table.c.external_id.in_(names.values()),
    ))
    bindings = dict(rows)
    node_ids = {f"table:DEMO:{old}": f"table:DEMO:{new}" for old, new in names.items()}
    for node in lineage["nodes"]:
        old_id = node["externalId"]
        if old_id in node_ids:
            node["externalId"] = node_ids[old_id]
            node["name"] = names[f"DEMO.{node['name']}"].split(".")[1]
            node["attributes"]["assetId"] = bindings[f"DEMO.{node['name']}"]
    for edge in lineage["edges"]:
        for endpoint in ("sourceId", "targetId"):
            edge[endpoint] = node_ids.get(edge[endpoint], edge[endpoint])
    ingestion.ingest_lineage(LineageMetadataIngestionRequest.model_validate(lineage))

    comparison = candidates.comparison(pairs=[(SOURCE, table) for table in TARGETS])
    comparison["catalog_bindings"] = bindings
    scope = {
        "environment": "DEMO", "sqlProfile": "fixture", "scheduleProfile": "schedule-fixture",
        "sourceKey": source_key,
        "catalog": None, "database": "fixture_db", "schemas": ["DEMO"],
        "maxAgeHours": 48,
    }
    return bindings[SOURCE], scope, comparison


class ReferenceGovernanceFlowTests(unittest.TestCase):
    def test_review_register_reference_and_trace_same_physical_asset(self):
        fixture = dictionary.ParameterDictionaryBoundaryTests()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        request = fixture.request
        legacy_path = f"{dictionary.MANUAL}/910001/items"
        legacy_values = request("GET", legacy_path + "/page", 200)["items"]
        self.assertEqual("004", legacy_values[0]["code"])
        request("POST", legacy_path, 422, json={"code": "P7", "label": "合成隔离验证", "status": "enabled"})
        portal = request("GET", f"{dictionary.SYSTEM}/categories?portalOnly=true", 200)["items"]
        self.assertNotIn("ORDER_STATUS", {item["code"] for item in portal})

        asset_id, scope, comparison = publish_status_facts(fixture.profile)
        candidate_api = candidates.API
        staff = {"x-fixture-role": "maintainer"}
        request("GET", candidate_api, 401, headers={"x-fixture-role": ""})
        request("GET", candidate_api, 403, headers=staff)
        request("PUT", candidate_api + "/scope", 200, json=scope)
        request("POST", candidates.INGEST, 200, json=comparison)
        item = request("GET", candidate_api, 200)["data"]["items"][0]
        self.assertEqual((SOURCE, asset_id, 2), (item["sourceTable"], item["sourceAssetId"], item["relationCount"]))
        candidate_path = f"{candidate_api}/{item['key']}"
        evidence = request("GET", candidate_path, 200)["data"]["evidence"]
        self.assertEqual(set(TARGETS), {relation["targetTable"] for relation in evidence})
        self.assertTrue(all(relation["programs"] for relation in evidence))

        fact_tables = (batch, row, target, asset_table, lineage_snapshot, lineage_node, lineage_edge)
        facts_before = [fixture.rows(table) for table in fact_tables]
        registrations_before = fixture.rows(registration)
        decision_path = candidate_path + "/decision"
        decision = {"action": "confirm", "classification": "MANUAL_TABLE", "reason": "确认参考数据用途",
                    "expectedVersion": item["version"], "evidenceRevision": item["evidenceRevision"]}
        request("PUT", decision_path, 200, headers={"Idempotency-Key": "p7-review"}, json=decision)
        self.assertEqual(registrations_before, fixture.rows(registration))

        saved = request("POST", manual.ROOT, 201, json={**GOVERNANCE, "assetId": asset_id})["data"]
        table_path = f"{manual.ROOT}/{saved['tableId']}"
        request("POST", table_path + "/standards", 200, headers={"If-Match": '"1"'}, json=EDITION)
        version = request("GET", table_path + "/standards", 200)["items"][0]
        self.assertEqual(EDITION["edition"], version["edition"])
        fields = request("GET", f"/api/assets/{asset_id}/fields", 200)["items"]
        self.assertEqual(list(SOURCE_COLUMNS), [field["name"] for field in fields])

        fixture.insert(upstream_system, system_pk=76007, system_id="P7_CHECKOUT", system_name="合成订单源",
                       system_abbr="P7", db_type="postgres", host_name="fixture.invalid",
                       status_code="enabled", unload_count=0, is_deleted="N", created_by="fixture")
        request("POST", "/api/field-mappings/import", 200, json={"items": [{
            "sourceSystemId": 76007, "sourceTable": "orders", "targetTable": "fact_orders",
            "fields": [{"sourceField": "status", "targetField": "order_status", "fieldOrder": 1}],
        }]})
        mapping = request("GET", "/api/field-mappings/fields?sourceSystemId=76007", 200)["items"][0]
        mapping_path = f"/api/field-mappings/fields/{mapping['fieldPk']}/references"
        reference_path = f"{mapping_path}/{uuid4()}"
        request("PUT", reference_path, 200, json={
            "mappingRevision": request("GET", mapping_path, 200)["mappingRevision"],
            "tableId": saved["tableId"], "registrationVersion": 2, "assetId": asset_id,
            "fieldId": fields[0]["fieldId"], "standardVersionId": version["id"],
            "sourceRole": "AUX_LOOKUP", "joinCondition": JOIN_CONDITION,
            "processingNote": "通过合成对照表查找数仓状态",
        })
        reverse_path = table_path + "/mapping-references"
        request("GET", reverse_path, 401, headers={"x-fixture-role": ""})
        [reference] = request("GET", reverse_path, 200)["items"]
        self.assertEqual((asset_id, fields[0]["fieldId"], version["id"], JOIN_CONDITION),
                         tuple(reference[key] for key in ("assetId", "fieldId", "standardVersionId", "joinCondition")))
        lineage = request("GET", table_path + "/lineage-links", 200)["items"]
        self.assertEqual(2, len(lineage))
        self.assertTrue(all(link["program"] == "JOB" for link in lineage))
        request("DELETE", reference_path, 200)
        self.assertEqual("REVOKED", request("GET", reverse_path, 200)["items"][0]["status"])
        current = request("GET", candidate_path, 200)["data"]
        request("PUT", decision_path, 200, headers={"Idempotency-Key": "p7-revoke"}, json={
            "action": "revoke", "reason": "验收后撤销候选决策", "expectedVersion": current["version"],
        })
        self.assertEqual(2, request("GET", candidate_path + "/history", 200)["data"]["total"])
        self.assertEqual(legacy_values, request("GET", legacy_path + "/page", 200)["items"])
        self.assertEqual(facts_before, [fixture.rows(table) for table in fact_tables])
