"""Configurable anonymous catalog profiles and export policy tests."""

from __future__ import annotations

import os
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from backend.app.application import Identity
from backend.app.authorization.core import AuthorizationService, AuthorizationSubject
from backend.app.fastapi.routers import field_mappings
from backend.app.services.field_mapping_service import FieldMappingDataSourceError
from backend.app.fastapi_app import create_fastapi_app
from backend.app.settings import (
    get_public_catalog_config,
    get_public_catalog_export_enabled,
    get_public_catalog_profile,
)


class MappingDownloadTests(unittest.IsolatedAsyncioTestCase):
    async def test_disconnect_closes_the_file_including_before_the_first_chunk(self):
        for fail_at in ("http.response.start", "http.response.body"):
            with self.subTest(fail_at=fail_at):
                spool = tempfile.SpooledTemporaryFile(max_size=1, mode="w+", encoding="utf-8")
                self.addCleanup(spool.close)
                spool.write("two lines\nsecond\n")
                spool.seek(0)

                async def send(message):
                    if message["type"] == fail_at:
                        raise RuntimeError("send interrupted")

                response = field_mappings._CsvDownload(spool, "field")
                with self.assertRaisesRegex(RuntimeError, "send interrupted"):
                    await response({"type": "http", "asgi": {"spec_version": "2.4"}}, None, send)
                self.assertTrue(spool.closed)


class PublicCatalogProfileSettingsTests(unittest.TestCase):
    def test_defaults_and_case_normalization(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual("internal", get_public_catalog_profile())
            self.assertFalse(get_public_catalog_export_enabled())
            self.assertEqual(
                {"profile": "internal", "exportEnabled": False},
                get_public_catalog_config(),
            )

        with patch.dict(
            os.environ,
            {"PUBLIC_CATALOG_PROFILE": "STRICT", "PUBLIC_CATALOG_EXPORT_ENABLED": "yes"},
            clear=True,
        ):
            self.assertEqual("strict", get_public_catalog_profile())
            self.assertTrue(get_public_catalog_export_enabled())

    def test_invalid_profile_fails_instead_of_widening_public_access(self):
        with patch.dict(os.environ, {"PUBLIC_CATALOG_PROFILE": "open"}, clear=True):
            with self.assertRaisesRegex(RuntimeError, "PUBLIC_CATALOG_PROFILE"):
                get_public_catalog_profile()
            with self.assertRaisesRegex(RuntimeError, "PUBLIC_CATALOG_PROFILE"):
                create_fastapi_app(identity_resolver=lambda _request: None)

    def test_disabled_profile_blocks_guest_reads_but_allows_authenticated_catalog_reads(self):
        assets = MagicMock()
        assets.get_asset_tables.return_value = []
        system = MagicMock()
        system.get_menus.return_value = [{"code": "dwm", "status": "enabled"}]
        with patch.dict(
            os.environ,
            {"PUBLIC_CATALOG_PROFILE": "disabled", "PUBLIC_CATALOG_EXPORT_ENABLED": "true"},
            clear=True,
        ):
            guest_client = TestClient(
                create_fastapi_app(
                    identity_resolver=lambda _request: None,
                    assets_service_instance=assets,
                    system_management_service_instance=system,
                    authorization_service_instance=AuthorizationService(),
                )
            )
            guest_read = guest_client.get("/api/assets/tables")
            self.assertEqual(401, guest_read.status_code)
            assets.get_asset_tables.assert_not_called()

            self.assertEqual([], guest_client.get("/api/system/menus").json()["items"])
            system.get_menus.assert_not_called()
            self.assertEqual(
                {"profile": "disabled", "exportEnabled": True},
                guest_client.get("/api/public-catalog/config").json(),
            )

            admin_client = TestClient(
                create_fastapi_app(
                    identity_resolver=lambda _request: Identity("admin", "admin", "Admin"),
                    assets_service_instance=assets,
                    authorization_service_instance=AuthorizationService(),
                )
            )
            self.assertEqual(200, admin_client.get("/api/assets/tables").status_code)
            assets.get_asset_tables.assert_called_once()

    def test_disabled_profile_rejects_each_anonymous_business_read_family(self):
        paths = (
            "/api/portal/stats",
            "/api/search?q=customer",
            "/api/search/recommendations?q=customer",
            "/api/assets/tables",
            "/api/field-mappings/source-systems",
            "/api/field-mappings/export?view=field",
            "/api/lineage/bootstrap",
            "/api/roots",
            "/api/indicators",
            "/api/reports",
            "/api/api-assets",
            "/api/manual-code-tables",
            "/api/upstreams/systems",
            "/api/push/systems",
        )
        with patch.dict(os.environ, {"PUBLIC_CATALOG_PROFILE": "disabled"}, clear=True):
            client = TestClient(
                create_fastapi_app(
                    identity_resolver=lambda _request: None,
                    authorization_service_instance=AuthorizationService(),
                )
            )
            for path in paths:
                with self.subTest(path=path):
                    response = client.get(path)
                    self.assertEqual(401, response.status_code, response.text)
            self.assertEqual(200, client.get("/api/capabilities").status_code)
            self.assertEqual(200, client.get("/api/public-catalog/config").status_code)
            self.assertEqual([], client.get("/api/system/menus").json()["items"])

    def test_field_mapping_export_has_backend_gate_and_uses_public_data(self):
        for profile, export_enabled in (
            ("internal", "false"),
            ("internal", "true"),
            ("strict", "true"),
            ("disabled", "true"),
        ):
            with self.subTest(profile=profile, enabled=export_enabled):
                service = MagicMock()
                service.get_field_mappings.return_value = {
                    "items": [{
                        "systemName": "订单源",
                        "systemCode": "ORD",
                        "srcTable": "SOURCE_ORDERS",
                        "srcField": "ORDER_ID",
                        "srcType": "varchar",
                        "srcComment": "业务订单号",
                        "targetTable": "DWF_ORDER",
                        "targetField": "ORDER_ID",
                        "mappingRule": "直接映射",
                        "password": "should-never-export",
                    }],
                    "total": 1,
                    "page": 1,
                    "pageSize": 50,
                }
                service.iter_field_mapping_export_batches.return_value = iter(
                    [service.get_field_mappings.return_value["items"]]
                )
                with patch.dict(
                    os.environ,
                    {
                        "PUBLIC_CATALOG_PROFILE": profile,
                        "PUBLIC_CATALOG_EXPORT_ENABLED": export_enabled,
                    },
                    clear=True,
                ):
                    client = TestClient(
                        create_fastapi_app(
                            identity_resolver=lambda _request: None,
                            field_mapping_service_instance=service,
                            authorization_service_instance=AuthorizationService(),
                        )
                    )
                    response = client.get("/api/field-mappings/export?view=field")

                if profile == "disabled" or export_enabled == "false":
                    self.assertEqual(401, response.status_code, response.text)
                    service.iter_field_mapping_export_batches.assert_not_called()
                else:
                    self.assertEqual(200, response.status_code, response.text)
                    self.assertTrue(response.headers["content-type"].startswith("text/csv"))
                    self.assertIn("源系统", response.text)
                    self.assertIn("订单源 · ORD", response.text)
                    self.assertNotIn("should-never-export", response.text)
                    service.iter_field_mapping_export_batches.assert_called_once_with({
                        "keyword": None,
                        "sourceSystemId": None,
                        "upstreamSystemId": None,
                        "dataSourceId": None,
                        "srcSystem": None,
                        "srcTable": None,
                        "srcField": None,
                        "emptyComment": None,
                        "targetTable": None,
                        "targetField": None,
                        "tablePk": None,
                        "sortKey": None,
                        "sortDirection": None,
                    })

    def test_mapping_export_rechecks_access_after_releasing_the_cursor(self):
        identity = Identity("reader", "Alice", "Alice", session_version=7)
        for change, expected in (
            ("allowed", 200), ("user", 401), ("role", 403), ("session", 401),
            ("guest-policy", 401), ("guest-profile", 403), ("close-error", 500),
        ):
            with self.subTest(change=change), patch.dict(os.environ, {
                "PUBLIC_CATALOG_PROFILE": "strict",
                "PUBLIC_CATALOG_EXPORT_ENABLED": "true",
            }):
                # A revoked account must not fall back to the enabled guest export.
                guest = change.startswith("guest-")
                events = []
                repository = MagicMock()

                def subject(actor):
                    events.append(("user", actor.user))
                    finished = "closed" in events
                    self.assertEqual(7, actor.session_version)
                    if finished and change == "session":
                        # The user's current session version no longer matches.
                        return None
                    return AuthorizationSubject(
                        "alice", "reader",
                        user_enabled=not (finished and change == "user"),
                        role_enabled=not (finished and change == "role"),
                    )

                repository.get_subject.side_effect = subject
                repository.get_permissions.return_value = {"field_mapping:read"}

                def batches():
                    for _ in range(4):
                        events.append("batch")
                        yield [{
                            "systemName": "source", "systemCode": "SRC",
                            "srcTable": "ORDERS", "srcField": "ID", "srcType": "int",
                            "srcComment": "private marker", "targetTable": "DWF",
                            "targetField": "ID", "mappingRule": "copy",
                        }]
                    if change == "guest-policy":
                        os.environ["PUBLIC_CATALOG_EXPORT_ENABLED"] = "false"
                    if change == "guest-profile":
                        os.environ["PUBLIC_CATALOG_PROFILE"] = "internal"

                def close():
                    events.append("closed")
                    if change == "close-error":
                        raise FieldMappingDataSourceError("导出失败")

                service = MagicMock()
                iterator = MagicMock()
                iterator.__iter__.return_value = batches()
                iterator.close.side_effect = close
                service.iter_field_mapping_export_batches.return_value = iterator
                app = create_fastapi_app(
                    identity_resolver=lambda _request: None if guest else identity,
                    field_mapping_service_instance=service,
                    authorization_service_instance=AuthorizationService(repository),
                )
                with patch.object(field_mappings, "tempfile") as temp:
                    spool = tempfile.SpooledTemporaryFile(mode="w+", encoding="utf-8", newline="")
                    self.addCleanup(spool.close)
                    temp.SpooledTemporaryFile.return_value = spool
                    response = TestClient(app).get("/api/field-mappings/export")

                self.assertTrue(spool.closed)
                iterator.close.assert_called_once()
                self.assertEqual(expected, response.status_code, response.text)
                if expected != 200:
                    self.assertNotIn("text/csv", response.headers["content-type"])
                    self.assertNotIn("private marker", response.text)
                else:
                    self.assertEqual(4, response.text.count("private marker"))
                    self.assertEqual(2, repository.get_permissions.call_count)
                if guest:
                    repository.get_subject.assert_not_called()
                elif change != "close-error":
                    self.assertEqual(
                        [("user", "Alice"), *(["batch"] * 4), "closed", ("user", "alice")], events
                    )

    def test_field_mapping_table_export_formats_labels_and_neutralizes_formulas(self):
        service = MagicMock()
        service.get_table_mappings.return_value = {
            "items": [{
                "systemName": "订单源",
                "systemCode": "ORD",
                "srcTable": "=CMD()",
                "srcTableCn": "订单表",
                "targetTable": "DWF_ORDER",
                "loadMode": "full",
                "fieldCount": 2,
                "mappedCount": 2,
                "emptyCommentCount": 0,
                "emptyCommentRate": 0,
                "updatedAt": "2026-06-09",
            }],
            "total": 1,
            "page": 1,
            "pageSize": 50,
        }
        service.iter_table_mapping_export_batches.return_value = iter(
            [service.get_table_mappings.return_value["items"]]
        )
        with patch.dict(
            os.environ,
            {"PUBLIC_CATALOG_PROFILE": "internal", "PUBLIC_CATALOG_EXPORT_ENABLED": "true"},
            clear=True,
        ):
            client = TestClient(
                create_fastapi_app(
                    identity_resolver=lambda _request: None,
                    field_mapping_service_instance=service,
                    authorization_service_instance=AuthorizationService(),
                )
            )
            response = client.get("/api/field-mappings/export?view=table")

        self.assertEqual(200, response.status_code, response.text)
        self.assertIn("订单源 · ORD", response.text)
        self.assertIn("'=CMD()", response.text)
        self.assertIn("全量", response.text)
        service.iter_table_mapping_export_batches.assert_called_once()

    def test_anonymous_export_is_independently_gated_and_uses_profile_projection(self):
        for profile, export_enabled, expected_owner in (
            ("internal", "false", False),
            ("internal", "true", True),
            ("strict", "true", False),
            ("disabled", "true", False),
        ):
            with self.subTest(profile=profile, enabled=export_enabled):
                service = MagicMock()
                service.get_tables.return_value = [{
                    "id": "1",
                    "tableCode": "DIM_ORDER",
                    "tableName": "=CMD()",
                    "style": "dim",
                    "owner": "Alice",
                    "status": "enabled",
                    "remark": "业务字典",
                    "updatedAt": "2026-06-09",
                }]
                with patch.dict(
                    os.environ,
                    {
                        "PUBLIC_CATALOG_PROFILE": profile,
                        "PUBLIC_CATALOG_EXPORT_ENABLED": export_enabled,
                    },
                    clear=True,
                ):
                    client = TestClient(
                        create_fastapi_app(
                            identity_resolver=lambda _request: None,
                            manual_code_table_service_instance=service,
                            authorization_service_instance=AuthorizationService(),
                        )
                    )
                    response = client.get("/api/manual-code-tables/export")

                if profile == "disabled" or export_enabled == "false":
                    self.assertEqual(401, response.status_code, response.text)
                    service.get_tables.assert_not_called()
                else:
                    self.assertEqual(200, response.status_code, response.text)
                    self.assertEqual(expected_owner, "Alice" in response.text)
                    self.assertIn("'=CMD()", response.text)
                    service.get_tables.assert_called_once()


if __name__ == "__main__":
    unittest.main()
