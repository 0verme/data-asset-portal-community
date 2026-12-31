"""Synthetic P3 acceptance through the real ingestion service, API, audit and RBAC."""

import csv
import io
import unittest
from datetime import datetime
from unittest.mock import patch
from uuid import UUID

from pydantic import ValidationError
from sqlalchemy import select, update

from backend.app.application import Identity, RequestContext, request_context_scope
from backend.app.authorization.core import AuthorizationSubject
from backend.app.contracts.manual_governance import Binding, Unbind
from backend.app.contracts.mapping_reference import MappingReferenceInput
from backend.app.db.core import execute_core, fetch_all_core
from backend.app.db.manual_governance import standard
from backend.app.db.tables import asset_table, asset_field, lineage_edge, manual_code_table, operation_log
from backend.app.services.manual_governance import GovernanceError, ManualGovernanceService
from backend.app.services.metadata_ingestion_service import MetadataIngestionService
from backend.tests import test_parameter_dictionary_boundary as p2
from backend.tests.test_metadata_ingestion import asset_request, lineage_request

ROOT = "/api/manual-code-tables/registrations"
GROUPS = {
    "area_three": ["province_id", "province_name", "city_id", "city_name", "county_id", "county_name"],
    "area_five": [
        "province_id",
        "province_name",
        "city_id",
        "city_name",
        "county_id",
        "county_name",
        "town_id",
        "town_name",
        "village_id",
        "village_name",
    ],
    "country_codes": ["alpha2", "alpha3", "numeric_code", "country_name"],
    "status_mapping": [
        "source_system",
        "source_status",
        "target_status",
        "effective_from",
        "effective_to",
        "priority",
    ],
}
DATA = {
    "governanceKind": "HIERARCHY",
    "purpose": "公开合成验收",
    "maintainer": "示例维护组",
    "maintenanceSourceKind": "UPSTREAM",
    "maintenanceRef": "公开合成目录",
    "reason": "人工核对资产",
}


def publish(profile, name, columns, source="fixture-a", external=None):
    batch = asset_request(source_name=source, external_id=external or name, name=name)
    batch.assets[0].catalog = "ref_catalog"
    batch.assets[0].database = "warehouse_demo"
    field = batch.assets[0].fields[0]
    batch.assets[0].fields = [
        field.model_copy(
            update={
                "name": col,
                "data_type": "date" if col.startswith("effective_") else "varchar(16)",
                "primary_key": i == 1,
                "description": col,
                "ordinal_position": i,
            }
        )
        for i, col in enumerate(columns, start=1)
    ]
    MetadataIngestionService().ingest_assets(batch)
    return fetch_all_core(
        profile,
        select(asset_table.c.asset_id)
        .where(asset_table.c.table_name == name, asset_table.c.external_id == (external or name))
        .order_by(asset_table.c.asset_id.desc())
        .limit(1),
    )[1][0][0]


class ManualGovernanceTests(unittest.TestCase):
    def test_unbind_retry_preserves_full_session_key_and_legacy_audit_width(self):
        fixture = p2.ParameterDictionaryBoundaryTests()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        table = publish(fixture.profile, "test_area", GROUPS["area_three"])
        created = fixture.request("POST", ROOT, 201, json={**DATA, "assetId": table})["data"]
        body = Unbind(reason="核对原回执")
        service = ManualGovernanceService()
        previous = "à" * 33 + "\u0300" * 33
        current = Identity("admin", "à" * 33)

        def unbind(context, payload=body):
            with request_context_scope(context):
                return service.change("unbind", payload, created["tableId"], 1, request_key="retry")

        original = unbind(RequestContext(identity=Identity("admin", previous)))
        rows = fetch_all_core(fixture.profile, select(operation_log.c.user_id).order_by(operation_log.c.id.desc()).limit(1))
        self.assertEqual(previous[:64], rows[1][0][0])
        verified = RequestContext(identity=current, previous_session_user=previous)
        self.assertEqual(original, unbind(verified))
        with self.assertRaises(GovernanceError) as conflict:
            unbind(verified, Unbind(reason="变更理由"))
        self.assertEqual("IDEMPOTENCY_CONFLICT", conflict.exception.code)
        # A shared stored prefix is insufficient to replay a different key.
        for other in (previous[:-1], None):
            with self.assertRaises(GovernanceError) as conflict:
                unbind(RequestContext(identity=current, previous_session_user=other))
            self.assertEqual("VERSION_CONFLICT", conflict.exception.code)

    def test_verified_session_retries_preserve_registration_receipts(self):
        fixture = p2.ParameterDictionaryBoundaryTests()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        first, second = [publish(fixture.profile, name, columns) for name, columns in list(GROUPS.items())[:2]]
        headers = {"Idempotency-Key": "original"}
        body = {**DATA, "assetId": first}
        created = fixture.request("POST", ROOT, 201, json=body, headers=headers)
        repository = fixture.client.app.state.authorization_service.repository
        with patch.object(repository, "get_subject", return_value=AuthorizationSubject("P2-ADMIN", "admin")):
            self.assertEqual(created, fixture.request("POST", ROOT, 201, json=body, headers=headers))
            result = fixture.request("POST", ROOT, 409, json={**body, "purpose": "更新用途"}, headers=headers)
            self.assertEqual("IDEMPOTENCY_CONFLICT", result["error"]["code"])
            other = {**body, "assetId": second}
            saved = fixture.request("POST", ROOT, 201, json=other, headers=headers)
            self.assertEqual(saved, fixture.request("POST", ROOT, 201, json=other, headers=headers))
        self.assertNotEqual(saved, created)

    def test_registration_keys_keep_adjacent_bigints_and_reject_lossy_inputs(self):
        fixture = p2.ParameterDictionaryBoundaryTests()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        request = fixture.request
        high = 2**53 + 1
        for key in (high - 1, high):
            fixture.insert(asset_table, asset_id=key, source_key="fixture", external_id=str(key),
                           asset_type="TABLE", table_name=f"ref_{key}", schema_name="app")
        for invalid in ("12", True, 1.0, f"0{high}", f"+{high}", f"{high} ", "９００７１９９２５４７４０９９３", 2**63):
            request("POST", ROOT, 422, json={**DATA, "assetId": invalid})
        for path in (f"/{2**63}", f"/{2**63}/mapping-references", f"/42/mapping-references?fieldId={2**63}"):
            request("GET", ROOT + path, 422)
        request("GET", f"/api/field-mappings/fields/{2**63}/references", 422)
        old_logs = len(fixture.rows(operation_log))
        stamp = UUID(int=33)
        fixture.insert(manual_code_table, table_id=991231, table_code="\tref_" + stamp.hex + " ",
                       table_name="别名", table_style="enum")
        body = {**DATA, "assetId": str(high)}
        with patch("backend.app.services.manual_governance.uuid4", return_value=stamp):
            conflict = request("POST", ROOT, 409, json=body)
        self.assertEqual("REGISTRATION_CONFLICT", conflict["error"]["code"])
        self.assertEqual(old_logs, len(fixture.rows(operation_log)))
        headers = {"Idempotency-Key": "wide-registration"}
        first = request("POST", ROOT, 201, headers=headers, json=body)
        replay = request("POST", ROOT, 201, headers=headers, json={**DATA, "assetId": high})
        self.assertEqual(first, replay)
        self.assertEqual(high, first["data"]["identity"]["assetId"])
        self.assertEqual(old_logs + 1, len(fixture.rows(operation_log)))
        request("POST", ROOT, 201, json={**DATA, "assetId": high - 1})

    def test_registration_key_schema_advertises_both_inputs_and_serializes_numbers(self):
        for model, keys in (
            (Binding, ("assetId",)),
            (MappingReferenceInput, ("assetId", "tableId", "fieldId", "standardVersionId")),
        ):
            properties = model.model_json_schema(mode="validation")["properties"]
            serialized = model.model_json_schema(mode="serialization")["properties"]
            for key in keys:
                with self.subTest(model=model.__name__, key=key):
                    kinds = {item["type"]: item for item in properties[key]["anyOf"]}
                    nullable = key in ("fieldId", "standardVersionId")
                    self.assertEqual({"integer", "string"} | ({"null"} if nullable else set()), set(kinds))
                    self.assertEqual(2**63 - 1, kinds["integer"]["maximum"])
                    self.assertEqual(0, kinds["integer"]["exclusiveMinimum"])
                    self.assertIn("9007199254740992", kinds["string"]["description"])
                    self.assertIn("9223372036854775807", kinds["string"]["description"])
                    self.assertRegex(str(2**53 + 1), kinds["string"]["pattern"])
                    output = serialized[key]
                    self.assertEqual({"integer", "null"} if nullable else {"integer"},
                                     {v["type"] for v in output.get("anyOf", [output])})
        version = MappingReferenceInput.model_json_schema(mode="validation")["properties"]["registrationVersion"]
        self.assertEqual("integer", version["type"])

    def test_reference_keys_allow_only_precise_wide_decimal_strings(self):
        high = 2**53 + 1
        payload = dict(tableId=1, registrationVersion=1, assetId=2, fieldId=3, standardVersionId=4,
                       sourceRole="AUX_LOOKUP", processingNote="引用", mappingRevision="a" * 64)
        for name in ("tableId", "assetId", "fieldId", "standardVersionId"):
            for key in (high - 1, high, 2**63 - 1):
                parsed = MappingReferenceInput.model_validate({**payload, name: str(key)})
                self.assertEqual(key, getattr(parsed, name))
            for invalid in ("2", True, 1.0, "9e18", str(2**53 - 1), str(2**63), 2**63):
                with self.assertRaises(ValidationError):
                    MappingReferenceInput.model_validate({**payload, name: invalid})
        with self.assertRaises(ValidationError):
            MappingReferenceInput.model_validate({**payload, "registrationVersion": str(high)})

    def test_standard_pages_keep_signed_ids_filters_and_legacy_list(self):
        fixture = p2.ParameterDictionaryBoundaryTests()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        get = fixture.request
        root = ROOT + "/910001/standards"
        keys = [2**53 + 1, 2**53, 1, 0, -1]
        for pk in [*keys, 91]:
            fixture.insert(
                standard, table_id=910002 if pk == 91 else 910001,
                standard_version_id=pk, authority="示例", standard_code="COUNTRY", scheme="alpha",
                edition=str(pk), edition_key=str(pk), evidence_ref="说明" * 100,
                status="retired" if pk == 2**53 else "active", created_at=datetime(2026, 1, 1),
            )
        full = get("GET", root, 200)
        self.assertEqual({"items"}, set(full))
        self.assertEqual(keys, [x["id"] for x in full["items"]])
        self.assertTrue(all(x["evidenceRef"] and "effectiveFrom" in x for x in full["items"]))
        with patch("backend.app.settings.PAGE_SIZE_MAX", 2):
            for page in range(1, 5):
                body = get("GET", root, 200, params={"page": page, "pageSize": 50})
                self.assertEqual(body, dict(items=full["items"][(page - 1) * 2:page * 2],
                                            page=page, pageSize=2, hasMore=page < 3))
        active = get("GET", root + "?pageSize=2&status=active&summary=true&page=2", 200)
        self.assertEqual([0, -1], [row["id"] for row in active["items"]])
        self.assertFalse(active["hasMore"])
        self.assertEqual({"id", "status", "authority", "scheme", "edition", "standardCode"},
                         set(active["items"][0]))
        self.assertEqual([full["items"][1]], get("GET", root + "?status=retired", 200)["items"])
        for query in ("?pageSize=101", "?page=0", "?status=unknown"):
            get("GET", root + query, 422)
        huge = str(2**72)
        for uri in (root, ROOT + "/910001/history", ROOT + "/assets", ROOT):
            self.assertEqual([], get("GET", uri + "?page=" + huge, 200)["items"])
        self.assertEqual(4, get("GET", ROOT + "?page=" + huge, 200)["total"])
        for uri in ("/-904/standards", "/-904/history"):
            get("GET", ROOT + uri + "?page=" + huge, 404)
        fixture.client.headers.pop("x-fixture-role")
        get("GET", root + "?page=1&summary=true", 401)

    def test_physical_registrations_claim_and_lifecycle(self):
        fixture = p2.ParameterDictionaryBoundaryTests()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        request = fixture.request

        def version(n):
            return {"If-Match": f'"{n}"'}

        def fields(asset_id):
            return request("GET", f"/api/assets/{asset_id}/fields", 200)["items"]

        def detail(id):
            return request("GET", f"{ROOT}/{id}", 200)["data"]

        MetadataIngestionService().ingest_lineage(lineage_request())
        edges = fixture.rows(lineage_edge)
        self.assertTrue(edges)
        registered = {}
        for name, columns in GROUPS.items():
            asset_id = publish(fixture.profile, name, columns)
            body = {**DATA, "assetId": asset_id}
            keyed = {"Idempotency-Key": "fixture-register"}
            saved = request("POST", ROOT, 201, headers=keyed, json=body)["data"]
            self.assertEqual(saved, request("POST", ROOT, 201, headers=keyed, json=body)["data"])
            request("POST", ROOT, 409, headers=keyed, json={**body, "purpose": "不同载荷"})
            self.assertEqual(asset_id, saved["identity"]["assetId"])
            self.assertEqual(name, saved["identity"]["tableName"])
            columns_read = fields(asset_id)
            self.assertEqual(columns, [r["name"] for r in columns_read])
            self.assertTrue(all(r["fieldId"] for r in columns_read))
            registered[name] = saved
        filtered = request("GET", ROOT + "/page?style=HIERARCHY&keyword=area&pageSize=1", 200)
        self.assertEqual((2, 1), (filtered["total"], len(filtered["items"])))
        for filters in (
            {"style": "HIERARCHY", "keyword": "area"},
            {"keyword": "示例维护组"},
            {"style": "LEGACY", "status": "enabled"},
            {"keyword": "公开合成验收"},
        ):
            page = fixture.client.get(ROOT + "/page", params=filters).json()
            exported = fixture.client.get(ROOT + "/export", params=filters)
            self.assertEqual(200, exported.status_code)
            rows = list(csv.DictReader(io.StringIO(exported.content.decode("utf-8-sig"))))
            self.assertEqual([r["id"] for r in page["items"]], [r["登记 ID"] for r in rows])
        self.assertEqual(4, filtered["stats"]["bound"])
        self.assertEqual(4, filtered["stats"]["legacy"])
        request("POST", p2.MANUAL, 422, json={"tableCode": "NO_ASSET", "tableName": "未绑定"})
        original = registered["area_three"]
        asset_id = original["assetId"]
        request("POST", ROOT, 409, json={**DATA, "assetId": asset_id})
        request("POST", ROOT, 422, json={**DATA, "tableName": "area_three"})
        other = publish(fixture.profile, "area_three", GROUPS["area_three"], source="fixture-b")
        self.assertNotEqual(asset_id, other)
        self.assertEqual(2, len(request("GET", ROOT + "/assets?q=area_three", 200)["items"]))
        shared = "/api/manual-code-tables/910001"
        original_rows = request("GET", shared + "/items/page", 200)["items"]
        self.assertEqual("UNBOUND", detail(910001)["bindingState"])
        request("POST", ROOT + "/910001/bind", 409, headers=version(0), json={**DATA, "assetId": asset_id})
        claim = request(
            "POST", ROOT + "/910001/bind", 200, headers=version(0), json={**DATA, "assetId": other}
        )["data"]
        self.assertEqual((910001, other, 1), (claim["tableId"], claim["assetId"], claim["version"]))
        self.assertEqual(original_rows, request("GET", shared + "/items/page", 200)["items"])
        request("POST", shared + "/items", 422, json={"code": "FIXTURE", "label": "例", "status": "enabled"})
        request("DELETE", shared, 422)
        request("PATCH", shared + "/status", 422, json={"status": "disabled"})
        path = ROOT + "/" + str(original["tableId"])
        request("PATCH", path, 409, headers=version(0), json=DATA)
        edition = {
            "authority": "公开示例",
            "standardCode": "FIXTURE",
            "edition": "2026",
            "scheme": "地区编码",
            "evidenceRef": "合成说明",
            "reason": "核对版次",
        }
        request("POST", path + "/standards", 200, headers=version(1), json=edition)
        request("POST", path + "/standards", 200, headers=version(2), json=edition)
        request(
            "POST", path + "/standards", 409, headers=version(2), json={**edition, "evidenceRef": "其他说明"}
        )
        self.assertEqual(1, len(request("GET", path + "/standards", 200)["items"]))
        before_fields = fields(asset_id)
        renamed = publish(
            fixture.profile, "area_renamed", GROUPS["area_three"] + ["alias"], external="area_three"
        )
        self.assertEqual(asset_id, renamed)
        self.assertEqual("area_renamed", detail(original["tableId"])["identity"]["tableName"])
        self.assertEqual([f["fieldId"] for f in before_fields], [f["fieldId"] for f in fields(asset_id)[:6]])
        execute_core(
            fixture.profile,
            update(asset_table).where(asset_table.c.asset_id == asset_id).values(is_deleted="Y"),
        )
        self.assertEqual("UNAVAILABLE", detail(original["tableId"])["bindingState"])
        request("POST", ROOT, 404, json={**DATA, "assetId": asset_id})
        publish(fixture.profile, "area_renamed", GROUPS["area_three"] + ["alias"], external="area_three")
        self.assertEqual("BOUND", detail(original["tableId"])["bindingState"])
        before = fixture.rows(asset_table), fixture.rows(asset_field)
        request("POST", path + "/unbind", 200, headers=version(2), json={"reason": "合成解除验证"})
        self.assertEqual("UNBOUND", detail(original["tableId"])["bindingState"])
        self.assertEqual(before, (fixture.rows(asset_table), fixture.rows(asset_field)))
        self.assertEqual(edges, fixture.rows(lineage_edge))
        self.assertEqual("解除治理关联", request("GET", path + "/history", 200)["items"][0]["summary"])
        versions = request("GET", path + "/standards", 200)["items"]
        retire = path + "/standards/" + str(versions[0]["id"]) + "/retire"
        request("POST", retire, 200, headers=version(3), json={"reason": "来源更新"})
        self.assertEqual("retired", request("GET", path + "/standards", 200)["items"][0]["status"])
        # Rebinding and status edits retain the original header and edition ID.
        request("POST", path + "/bind", 200, headers=version(4), json={**DATA, "assetId": asset_id})
        updated = request("PATCH", path, 200, headers=version(5), json={**DATA, "status": "disabled"})["data"]
        self.assertEqual(("disabled", 6), (updated["status"], updated["version"]))
        request("POST", ROOT, 409, json={**DATA, "assetId": asset_id})
        fixture.client.headers.pop("x-fixture-role")
        request("GET", path, 401)
        request("GET", path + "/history", 401)
        request("GET", ROOT + "/export", 401)
        request("POST", ROOT, 401, json={**DATA, "assetId": asset_id})
