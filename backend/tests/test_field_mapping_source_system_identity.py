from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.app.db.sqlite_adapter import connect
from backend.app.fastapi_app import create_fastapi_app
from backend.app.migrations.schema import initialize
from backend.app.services.field_mapping_service import FieldMappingService


class FieldMappingSourceSystemIdentityTests(unittest.TestCase):
    """A display-name collision must not change mapping ownership."""

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory(prefix="field-mapping-source-system-")
        self.addCleanup(self.temp_dir.cleanup)
        root = Path(self.temp_dir.name)
        self.database = root / "mapping.sqlite"
        self.config = root / "database.yaml"
        self.config.write_text(
            "profiles:\n  mapping:\n    type: sqlite\n"
            f"    database: {self.database.as_posix()}\n",
            encoding="utf-8",
        )
        self.environment = patch.dict(
            os.environ,
            {
                "ASSET_DB_CONFIG_PATH": str(self.config),
                "ASSET_DB_PROFILE": "mapping",
                "APP_SECRET_KEY": "field-mapping-test-only",
            },
            clear=False,
        )
        self.environment.start()
        self.addCleanup(self.environment.stop)

        connection = connect({"type": "sqlite", "database": str(self.database)})
        try:
            self.assertTrue(initialize(connection, {"type": "sqlite", "database": str(self.database)}, "sqlite"))
            connection.executescript(
                """
                INSERT INTO p_data_source
                    (source_id, source_code, source_name, source_type, status_code)
                VALUES
                    (1, 'MEM', '会员档案数据源', 'relational', 'enabled'),
                    (2, 'MEM_TEST', '会员档案数据源', 'relational', 'enabled');
                INSERT INTO p_upstream_system
                    (system_pk, data_source_id, system_id, system_abbr, system_name, db_type, host_name, status_code)
                VALUES
                    (101, 1, 'up_member', 'MEM', '会员档案数据源', 'PostgreSQL', 'member.demo.invalid', 'enabled'),
                    (102, 2, 'up_member_test', 'MEM_TEST', '会员档案数据源', 'PostgreSQL', 'member-test.demo.invalid', 'enabled');
                INSERT INTO p_field_mapping_table
                    (table_pk, data_source_id, upstream_system_id, source_table_name, source_table_cn,
                     target_layer_code, target_table_name, field_total_count, mapped_field_count)
                VALUES
                    (201, 1, 101, 'MEMBER_A', '会员 A', 'DWD', 'DWD_A', 1, 1),
                    (202, NULL, 102, 'MEMBER_B', '会员 B', 'DWD', 'DWD_B', 1, 0);
                INSERT INTO p_field_mapping_field
                    (field_pk, table_pk, source_field_name, source_field_type, source_field_comment,
                     target_field_name, mapping_rule, field_order)
                VALUES
                    (301, 201, 'A_ID', 'INTEGER', 'A id', 'a_id', '直接映射', 1),
                    (302, 202, 'B_ID', 'INTEGER', '', '', '待补充', 1);
                """
            )
            connection.commit()
        finally:
            connection.close()
        self.service = FieldMappingService()

    def test_each_same_name_system_has_independent_field_table_stats_and_options(self):
        options = self.service.get_source_systems()
        self.assertEqual([101, 102], [item["id"] for item in options])
        self.assertEqual(["会员档案数据源", "会员档案数据源"], [item["name"] for item in options])
        self.assertEqual(["MEM", "MEM_TEST"], [item["systemCode"] for item in options])

        expected_tables = {"101": "MEMBER_A", "102": "MEMBER_B"}
        for source_system_id, expected_table in expected_tables.items():
            with self.subTest(source_system_id=source_system_id):
                fields = self.service.get_field_mappings(
                    {"sourceSystemId": source_system_id, "pageSize": 20}
                )
                tables = self.service.get_table_mappings(
                    {"sourceSystemId": source_system_id, "pageSize": 20}
                )
                stats = self.service.get_stats({"sourceSystemId": source_system_id})
                self.assertEqual(1, fields["total"])
                self.assertEqual([expected_table], [item["srcTable"] for item in fields["items"]])
                self.assertEqual(1, tables["total"])
                self.assertEqual([expected_table], [item["srcTable"] for item in tables["items"]])
                self.assertEqual(1, stats["sourceSystemCount"])

    def test_option_pages_preserve_legacy_groups_and_search_visible_labels(self):
        connection = connect({"type": "sqlite", "database": str(self.database)})
        try:
            connection.executescript(
                """
                UPDATE p_upstream_system SET status_code='disabled' WHERE system_pk=102;
                INSERT INTO p_field_mapping_table
                    (table_pk, data_source_id, upstream_system_id, source_table_name, target_layer_code)
                VALUES (203, 2, 101, 'MEMBER_C', 'DWD');
                INSERT INTO p_field_mapping_field
                    (field_pk, table_pk, source_field_name, field_order)
                VALUES (303, 203, 'C_ID', 1);
                """
            )
            connection.commit()
        finally:
            connection.close()
        app = create_fastapi_app(
            identity_resolver=lambda _request: None, field_mapping_service_instance=self.service,
        )
        url = "/api/field-mappings/source-systems"
        with TestClient(app) as client:
            legacy = client.get(url).json()["items"]
            self.assertCountEqual([(101, 1, 1), (101, 2, 1), (102, None, 1)], [
                (r["id"], r["dataSourceId"], r["count"]) for r in legacy
            ])
            for query, ids, total in (
                ({}, [101], 2), ({"page": 2}, [102], 2), ({"page": 3}, [], 2),
                ({"keyword": "  源 mem_ "}, [102], 1), ({"keyword": "%"}, [], 0),
                ({"sourceSystemId": " ", "upstreamSystemId": "up_member_test"}, [102], 1),
                ({"sourceSystemId": "0"}, [], 0), ({"sourceSystemId": str(2**63)}, [], 0),
            ):
                page = client.get(url, params={"view": "options", "pageSize": 1, **query}).json()
                self.assertEqual((ids, total), ([r["id"] for r in page["items"]], page["total"]))

    def test_source_keyword_cannot_probe_redacted_text(self):
        connection = connect({"type": "sqlite", "database": str(self.database)})
        try:
            connection.execute(
                "UPDATE p_upstream_system SET system_name='name password=maskedvalue' WHERE system_pk=101"
            )
            connection.commit()
        finally:
            connection.close()
        with patch.dict(os.environ, {"PUBLIC_CATALOG_PROFILE": "strict"}), TestClient(
            create_fastapi_app(identity_resolver=lambda _request: None, field_mapping_service_instance=self.service)
        ) as client:
            url = "/api/field-mappings/source-systems?view=options"
            self.assertEqual(0, client.get(url + "&keyword=maskedvalue").json()["total"])
            result = client.get(url + "&keyword=name")
            self.assertEqual(1, result.json()["total"])
            self.assertNotIn("maskedvalue", result.text)

    def test_name_filter_is_not_an_identity_shortcut(self):
        result = self.service.get_field_mappings(
            {"srcSystem": "会员档案数据源", "pageSize": 20}
        )
        self.assertEqual(2, result["total"])
        self.assertEqual({"MEMBER_A", "MEMBER_B"}, {item["srcTable"] for item in result["items"]})

    def test_fastapi_uses_source_system_id_for_the_wire_filter(self):
        app = create_fastapi_app(
            identity_resolver=lambda _request: None,
            field_mapping_service_instance=self.service,
        )
        response = TestClient(app).get(
            "/api/field-mappings/fields",
            params={"sourceSystemId": "102", "pageSize": "20"},
        )
        self.assertEqual(200, response.status_code, response.text)
        self.assertEqual(["MEMBER_B"], [item["srcTable"] for item in response.json()["items"]])
        self.assertEqual(102, response.json()["items"][0]["sourceSystemId"])
        self.assertEqual("MEM_TEST", response.json()["items"][0]["systemCode"])
        table_pk = response.json()["items"][0]["tablePk"]

        exact_table = TestClient(app).get(
            "/api/field-mappings/fields",
            params={"tablePk": str(table_pk), "pageSize": "20"},
        )
        self.assertEqual(200, exact_table.status_code, exact_table.text)
        self.assertEqual(["MEMBER_B"], [item["srcTable"] for item in exact_table.json()["items"]])

    def test_wire_aliases_keep_scope_even_when_an_earlier_key_is_blank(self):
        app = create_fastapi_app(
            identity_resolver=lambda _request: None,
            field_mapping_service_instance=self.service,
        )
        with TestClient(app) as client:
            for query, expected in (
                ({"sourceSystemId": "  ", "source_system_id": "102", "upstreamSystemId": "101"}, [202]),
                ({"sourceSystemId": "101", "source_system_id": "102"}, [201]),
                ({"sourceSystemId": "up_member_test", "dataSourceId": "1"}, [202]),
                ({"source_system_id": "００１０１"}, [201]),
                ({"tablePk": "201", "upstreamSystemId": "102"}, []),
                ({"dataSourceId": "not-a-number"}, []),
                ({"tablePk": "0"}, []),
            ):
                for endpoint in ("fields", "tables"):
                    with self.subTest(query=query, endpoint=endpoint):
                        resp = client.get(f"/api/field-mappings/{endpoint}", params=query)
                        self.assertEqual(200, resp.status_code, resp.text)
                        self.assertEqual(expected, [item["tablePk"] for item in resp.json()["items"]])
                        self.assertEqual(len(expected), resp.json()["total"])
                        self.assertEqual(50, resp.json()["pageSize"])
            url = "/api/field-mappings/fields"
            page = client.get(url, params={"limit": "1", "page": "2"}).json()
            self.assertEqual((2, 1, 1), (page["total"], page["pageSize"], len(page["items"])))
            page = client.get(url, params={"limit": "1", "pageSize": "2"}).json()
            self.assertEqual((2, 2), (page["pageSize"], len(page["items"])))


if __name__ == "__main__":
    unittest.main()
