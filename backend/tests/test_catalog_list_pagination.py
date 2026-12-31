"""#464 Phase2: real, isolated SQLite/PostgreSQL/MySQL pagination contracts.

The MySQL class lives in test_mysql_integration, the CI entry point for that
provider. External providers require dedicated TEST_* profiles. Only uniquely named
synthetic objects owned by this test are written or deleted. SQL evidence is
recorded after successful driver execution, not merely dialect compilation.
"""
from __future__ import annotations

import json
import os
import tempfile
import unittest
import uuid
from pathlib import Path
from time import perf_counter
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import delete, event, insert, literal, select, update

from backend.app.authorization.core import AuthorizationService
from backend.app.db.core import execute_statements_core, fetch_all_core, next_pk
from backend.app.db.facade import clear_engine_cache, connect_with_profile, database_transaction, get_db_profile, get_engine
from backend.app.db.tables import asset_field, asset_table, indicator_item, indicator_source, report_asset, root_item
from backend.app.fastapi_app import create_fastapi_app
from backend.app.migrations.schema import initialize
from backend.app.services.assets_service import AssetsService
from backend.app.services.indicator_service import IndicatorNotFoundError, IndicatorService
from backend.app.services.readiness import incomplete, present
from backend.app.services.report_service import (
    ReportDataSourceError, ReportNotFoundError, ReportService, ReportValidationError,
)
from backend.app.services.root_service import RootService, RootValidationError
from backend.tests.asset_drilldown_contract import AssetDrilldownContract
from backend.tests.audit_scope_contract import AuditScopeContract
from backend.tests.governance_page_contract import GovernancePageContract
from backend.tests.indicator_write_contract import IndicatorWriteContract
from backend.tests.keyword_search_contract import KeywordSearchContract
from backend.tests.manual_write_contract import ManualWriteContract
from backend.tests.mapping_import_contract import MappingImportContract
from backend.tests.mapping_read_contract import MappingReadContract
from backend.tests.parameter_write_contract import ParameterWriteContract
from backend.tests.report_write_contract import ReportWriteContract
from backend.tests.root_write_contract import RootWriteContract
from backend.tests.test_system_list_pagination_integration import _configured, _RecordingConnection


class _CatalogPaginationContract(
    AssetDrilldownContract, AuditScopeContract, MappingImportContract, MappingReadContract, RootWriteContract, ReportWriteContract,
    GovernancePageContract, IndicatorWriteContract, KeywordSearchContract, ManualWriteContract, ParameterWriteContract,
):
    provider = "sqlite"
    profile_env = ""
    config_env = ""

    def setUp(self):
        if self.provider == "sqlite":
            temporary = tempfile.TemporaryDirectory(prefix="dap-464-phase2-")
            self.addCleanup(temporary.cleanup)
            database = Path(temporary.name) / "catalog.sqlite"
            config_path = Path(temporary.name) / "database.yaml"
            config_path.write_text(f"profiles:\n  dap_464_catalog:\n    type: sqlite\n    database: '{database.as_posix()}'\n", encoding="utf-8")
            self.profile = "dap_464_catalog"
        else:
            self.profile = os.environ[self.profile_env]
            config_path = Path(os.environ[self.config_env])
        environment = patch.dict(os.environ, {
            "ASSET_DB_PROFILE": self.profile, "ASSET_DB_CONFIG_PATH": str(config_path),
            "PUBLIC_CATALOG_PROFILE": "internal",
        })
        environment.start()
        self.addCleanup(environment.stop)
        for key in ("TYPE", "HOST", "PORT", "DATABASE", "USER", "PASSWORD", "DSN", "JDBC_URL"):
            os.environ.pop(f"ASSET_DB_{key}", None)
        clear_engine_cache()
        self.addCleanup(clear_engine_cache)
        config = get_db_profile(self.profile)
        self.assertEqual(self.provider, config["type"])
        if self.provider == "sqlite":
            connection = connect_with_profile(self.profile)
            try:
                self.assertTrue(initialize(connection, config, "sqlite"))
            finally:
                connection.close()
        self.indicator, self.report = IndicatorService(), ReportService()
        self.baseline_indicator = self.indicator.get_indicator_page(page_size=1)
        self.baseline_report = self.report.get_report_page(page_size=1)
        self.prefix = f"D464C_{uuid.uuid4().hex[:8].upper()}_"
        self.live_name = self.prefix + "live_table"
        self.stale_name = self.prefix + "obsolete_table"
        self.indicator_codes = [f"{self.prefix}I{index:02}" for index in range(1, 9)]
        self.report_codes = [f"{self.prefix}R{index:02}" for index in range(1, 9)]
        indicator_start = next_pk(self.profile, indicator_item, indicator_item.c.indicator_pk)
        source_start = next_pk(self.profile, indicator_source, indicator_source.c.source_pk)
        report_start = next_pk(self.profile, report_asset, report_asset.c.report_pk)
        asset_start = next_pk(self.profile, asset_table, asset_table.c.asset_id)
        field_start = next_pk(self.profile, asset_field, asset_field.c.field_id)
        self.indicator_ids = list(range(indicator_start, indicator_start + 8))
        self.report_ids = list(range(report_start, report_start + 8))
        self.asset_ids = [asset_start, asset_start + 1]
        self.field_ids = list(range(field_start, field_start + 3))
        self.addCleanup(self._clean_owned)
        statements = []
        # Duplicate table names and multiple fields must not multiply indicator rows.
        for offset, asset_id in enumerate(self.asset_ids):
            statements.append(insert(asset_table).values(
                asset_id=asset_id, table_name=self.live_name, table_cn_name="Synthetic table",
                schema_name=f"fixture_{offset}", qualified_name=f"fixture_{offset}.{self.live_name}",
                field_count=3, is_deleted="N", created_by="dap464", updated_by="dap464",
            ))
        for index, field_id in enumerate(self.field_ids):
            statements.append(insert(asset_field).values(
                field_id=field_id, asset_id=self.asset_ids[0], field_name=self.prefix + f"live_field_{index}",
                field_order=index + 1, nullable_flag="Y", pk_flag="N", partition_flag="N",
                is_deleted="N", created_by="dap464", updated_by="dap464",
            ))
        self.related_table_snapshots = [
            {"assetId": value, "tableName": self.live_name} for value in self.asset_ids
        ]
        self.related_tables = [
            {
                "assetId": value,
                "tableName": self.live_name,
                "tableCn": "Synthetic table",
                "schemaName": f"fixture_{offset}",
                "qualifiedName": f"fixture_{offset}.{self.live_name}",
                "layer": "",
                "domain": "",
                "availability": "available",
            }
            for offset, value in enumerate(self.asset_ids)
        ]
        self.related_indicator_snapshots = [
            {"indicatorId": value} for value in self.indicator_codes[:3]
        ]
        for offset in range(8):
            index = offset + 1
            status = "enabled" if index % 2 else "disabled"
            deleted = "Y" if index == 8 else "N"
            statements.extend([
                insert(indicator_item).values(
                    indicator_pk=self.indicator_ids[offset], indicator_id=self.indicator_codes[offset],
                    indicator_name=self.prefix + "same", meaning_desc="Synthetic metric",
                    result_table_name=self.stale_name, result_field_name=self.prefix + "obsolete_field",
                    source_asset_id=self.asset_ids[0], result_field_id=self.field_ids[0], aggregation_code="SUM",
                    semantic_state="certified", dimension_code="prd" if index % 2 else "mem",
                    path_desc="PRD > Synthetic" if index % 2 else "MEM > Synthetic", status_code=status,
                    registrar_name=self.prefix + f"person-{index}", registered_date="2026-01-01",
                    is_deleted=deleted, created_by="dap464", updated_by="dap464",
                ),
                *(
                    [insert(indicator_source).values(
                        source_pk=source_start + offset,
                        indicator_pk=self.indicator_ids[offset],
                        source_asset_id=self.asset_ids[0],
                        source_field_id=self.field_ids[0],
                        source_order=0,
                        is_deleted="N",
                        created_by="dap464",
                        updated_by="dap464",
                    )]
                    if deleted == "N" else []
                ),
                insert(report_asset).values(
                    report_pk=self.report_ids[offset], report_code=self.report_codes[offset], report_name=self.prefix + "same",
                    report_type=self.prefix + ("typeA" if index % 2 else "typeB"), domain_name="Synthetic domain",
                    freq_code="日", status_code=status, owner_dept_name=self.prefix + ("deptA" if index % 2 else "deptB"),
                    owner_name=self.prefix + f"person-{index}", related_tables_json=json.dumps(self.related_table_snapshots),
                    related_indicators_json=json.dumps(self.related_indicator_snapshots), is_deleted=deleted,
                    created_by="dap464", updated_by="dap464",
                ),
            ])
        with database_transaction():
            execute_statements_core(self.profile, statements)
        self.executed_sql = []

        engine = get_engine(self.profile)

        def before_execute(_connection, _cursor, _statement, _parameters, context, _executemany):
            context._dap_started_at = perf_counter()

        def after_execute(_connection, _cursor, statement, parameters, context, _executemany):
            started = getattr(context, "_dap_started_at", perf_counter())
            self.executed_sql.append((str(statement), parameters, (perf_counter() - started) * 1000))

        event.listen(engine, "before_cursor_execute", before_execute)
        event.listen(engine, "after_cursor_execute", after_execute)
        self.addCleanup(event.remove, engine, "before_cursor_execute", before_execute)
        self.addCleanup(event.remove, engine, "after_cursor_execute", after_execute)

        def record_connection(*args, **kwargs):
            return _RecordingConnection(connect_with_profile(*args, **kwargs), self.executed_sql)

        recorder = patch("backend.app.db.facade.connect_with_profile", side_effect=record_connection)
        recorder.start()
        self.addCleanup(recorder.stop)

    def _clean_owned(self):
        with database_transaction():
            execute_statements_core(self.profile, [
                delete(report_asset).where(report_asset.c.report_pk.in_(self.report_ids), report_asset.c.report_code.in_(self.report_codes)),
                delete(indicator_source).where(indicator_source.c.indicator_pk.in_(self.indicator_ids)),
                delete(indicator_item).where(indicator_item.c.indicator_pk.in_(self.indicator_ids), indicator_item.c.indicator_id.in_(self.indicator_codes)),
                delete(asset_field).where(asset_field.c.field_id.in_(self.field_ids), asset_field.c.asset_id.in_(self.asset_ids)),
                delete(asset_table).where(asset_table.c.asset_id.in_(self.asset_ids), asset_table.c.table_name == self.live_name),
            ])
        for table, key, codes in ((indicator_item, indicator_item.c.indicator_id, self.indicator_codes),
                                  (report_asset, report_asset.c.report_code, self.report_codes)):
            self.assertEqual([], fetch_all_core(self.profile, select(key).select_from(table).where(key.in_(codes)))[1])

    def _insert_unassigned_indicator(self):
        identifier = self.prefix + "I_UNASSIGNED"
        pk = next_pk(self.profile, indicator_item, indicator_item.c.indicator_pk)
        with database_transaction():
            execute_statements_core(self.profile, [insert(indicator_item).values(
                indicator_pk=pk, indicator_id=identifier, indicator_name=self.prefix + "unassigned",
                meaning_desc="Synthetic unassigned dimension", result_table_name="", result_field_name="",
                source_asset_id=None, result_field_id=None, aggregation_code=None, semantic_state="candidate",
                dimension_code="", caliber_desc="", path_desc="", status_code="enabled",
                registrar_name="dap464", registered_date="2026-01-01", is_deleted="N",
                created_by="dap464", updated_by="dap464",
            )])

        def cleanup():
            with database_transaction():
                execute_statements_core(self.profile, [delete(indicator_item).where(
                    indicator_item.c.indicator_pk == pk, indicator_item.c.indicator_id == identifier,
                )])

        self.addCleanup(cleanup)
        return identifier

    def _assert_executed_bounds(self, table):
        queries = [(sql, params, ms) for sql, params, ms in self.executed_sql
                   if table in sql and "ORDER BY" in sql and "LIMIT" in sql]
        self.assertTrue(queries, f"No actual bounded driver query for {table}")
        sql, params, ms = queries[0]
        print(f"Catalog pagination SQL [{self.provider}] execute_ms={ms:.3f}: {sql}; binds={params!r}")

    def test_readiness_matches_python_strip_for_stored_catalog_text(self):
        c = asset_table.c
        owned = (c.asset_id == self.asset_ids[0], c.table_name == self.live_name)
        query = select(present(c.owner_name), present(c.table_desc), incomplete("data-warehouse")).where(*owned)
        whitespace = "".join(chr(i) for i in range(0x3001) if chr(i).isspace())
        for owner, description in (
            (None, ""),
            ("\u3000\t\r\n", whitespace),
            ("\t团队\u3000", "\u00a0\n"),
            ("\u2009", "文\t本"),
            ("\u3000负责人\n", "\t说明\r"),
            # Ignorable in some collations, but not whitespace under str.strip().
            ("\u200b", "\u200b"),
        ):
            with self.subTest(owner=owner, description=description):
                with database_transaction():
                    execute_statements_core(self.profile, [
                        update(asset_table).where(*owned).values(owner_name=owner, table_desc=description),
                    ])
                _, rows = fetch_all_core(self.profile, query)
                expected = [bool((value or "").strip()) for value in (owner, description)]
                self.assertEqual([(*expected, not all(expected))], rows)

    def test_report_readiness_distinguishes_empty_arrays_from_padded_links(self):
        c = report_asset.c
        owned = (c.report_pk == self.report_ids[0], c.report_code == self.report_codes[0])
        empty = "\n[ \t\r\n ]\t"
        links = "\n" + json.dumps(self.related_table_snapshots) + "\t"
        for tables, metrics, missing in (
            (empty, "[]", True),
            (links, empty, False),
            (empty, json.dumps(self.related_indicator_snapshots), False),
        ):
            with self.subTest(tables=tables, metrics=metrics):
                with database_transaction():
                    execute_statements_core(self.profile, [
                        update(report_asset).where(*owned).values(
                            related_tables_json=tables, related_indicators_json=metrics,
                        ),
                    ])
                _, rows = fetch_all_core(self.profile, select(incomplete("report")).where(*owned))
                self.assertEqual([(missing,)], rows)

    def test_asset_pages_count_only_live_fields_and_keep_cross_schema_ties(self):
        service = AssetsService()
        for page, expected in enumerate(self.asset_ids, start=1):
            self.executed_sql.clear()
            result = service.get_asset_table_page(
                keyword=self.live_name, order_by="domain desc", page=page, page_size=1
            )
            self.assertEqual(2, result["total"])
            self.assertEqual([expected], [item["assetId"] for item in result["items"]])
            self.assertEqual(3 if page == 1 else 0, result["items"][0]["fieldCount"])
            self.assertEqual([], result["items"][0]["fields"])
            self.assertEqual(2, len(self.executed_sql))
        matched = service.get_asset_table_page(keyword=self.prefix + "live_field")
        self.assertEqual(1, matched["total"])
        self.assertEqual(self.asset_ids[0], matched["items"][0]["assetId"])
        self.assertIn("live_field_0", matched["items"][0]["_fieldMatch"])
        legacy = service.get_asset_tables(keyword=self.live_name)
        self.assertEqual([3, 0], [len(item["fields"]) for item in legacy])
        self.assertEqual([3, 0], [item["fieldCount"] for item in legacy])

    def test_root_lookup_reads_only_requested_rows_and_unfiltered_page_counts_once(self):
        service = RootService()
        start = next_pk(self.profile, root_item, root_item.c.root_id)
        codes = [f"r{uuid.uuid4().hex}" for _ in range(26)]
        wanted = [codes[0], codes[1], codes[0], codes[2]]
        read = service._db.fetch_rows
        observed = []

        def record(statement):
            rows = read(statement)
            observed.append(len(rows))
            return rows

        def bounded(load):
            observed.clear()
            self.executed_sql.clear()
            items = load()
            self.assertEqual(sorted(codes[:2]), [item["abbr"] for item in items])
            self.assertEqual(1, len(self.executed_sql))
            self.assertEqual([2], observed)

        def cleanup():
            execute_statements_core(self.profile, [delete(root_item).where(
                root_item.c.root_id.in_(range(start, start + len(codes))), root_item.c.root_abbr.in_(codes),
            )])

        self.addCleanup(cleanup)
        with patch.object(service._db, "fetch_rows", side_effect=record):
            for first, last in ((0, 4), (4, len(codes))):
                with database_transaction():
                    execute_statements_core(self.profile, [
                        insert(root_item).values(
                            root_id=start + i, root_abbr=codes[i], root_cn_name="示例词根",
                            category_name=self.prefix, is_deleted="Y" if i == 2 else "N",
                            created_by="dap1055", updated_by="dap1055",
                        ) for i in range(first, last)
                    ])
                bounded(lambda: service.lookup_roots(wanted))
                # Same visible subset, but reading the legacy directory and filtering
                # locally must fail the database row budget.
                with self.assertRaises(AssertionError):
                    bounded(lambda: [r for r in service.get_roots() if r["abbr"] in wanted])
            self.executed_sql.clear()
            for invalid in ([], ["a"] * 101, [""], ["LONG"], ["a" * 65], ["bad_root"], ["abc "]):
                with self.assertRaises(RootValidationError):
                    service.lookup_roots(invalid)
            self.assertEqual([], self.executed_sql)
            self.assertEqual(2, len(service.lookup_roots(wanted + ["z" * 64] * 96)))
            self.executed_sql.clear()
            result = service.get_roots_page(page_size=3)
            self.assertEqual(2, len(self.executed_sql))
            self.assertEqual(3, len(result["items"]))
            self.assertEqual(result["total"], result["stats"]["total"])
            filtered = service.get_roots_page(cat=self.prefix, page_size=3)
            self.assertEqual(25, filtered["total"])
            self.assertEqual(result["total"], filtered["stats"]["total"])

    def test_field_catalog_keeps_driver_rows_bounded_as_a_table_grows(self):
        service = AssetsService()
        asset_id = self.asset_ids[0]
        fetch = service._fetch_rows
        returned = []

        def record(query):
            rows = fetch(query)
            returned.append(len(rows))
            return rows

        def bounded(load):
            returned.clear()
            self.executed_sql.clear()
            with patch.object(service, "_fetch_rows", side_effect=record):
                result = load()
            self.assertLessEqual(sum(returned), 4)
            self.assertLessEqual(len(self.executed_sql), 3)
            self.assertNotIn("enum", " ".join(q[0].lower() for q in self.executed_sql))
            return result

        def read(**query):
            return bounded(lambda: service.get_field_catalog(profile="internal", asset_id=asset_id, **query))

        for count in (3, 51):
            if count == 51:
                start = next_pk(self.profile, asset_field, asset_field.c.field_id)
                extra = list(range(start, start + 48))
                self.field_ids.extend(extra)
                execute_statements_core(self.profile, [
                    insert(asset_field).values(
                        field_id=key, asset_id=asset_id, field_name=self.prefix + f"wide_{47-i:02}",
                        field_order=4, nullable_flag="N", pk_flag="N", partition_flag="Y",
                        is_deleted="N", created_by="dap464", updated_by="dap464",
                    ) for i, key in enumerate(extra)
                ])
            self.assertEqual(count, read()["fieldCount"])
            self.assertEqual([1, 1], returned)
            for view in ("lineage", "manual", "mapping"):
                for page in (1, 2, 17, 18):
                    result = read(view=view, page=page, page_size=3)
                    self.assertEqual(count, result["total"])
                    expected = self.field_ids[:3] + self.field_ids[3:][::-1]
                    self.assertEqual(expected[(page - 1) * 3:page * 3], [r["fieldId"] for r in result["items"]])
                    self.assertEqual([1, 3] if result["items"] else [1, 0, 1], returned)
        with self.assertRaises(AssertionError):
            bounded(lambda: service.get_asset_fields_by_id(asset_id))
        self.assertIn(51, returned)
        self.assertEqual(0, service.get_field_catalog(asset_id=self.asset_ids[1], profile="internal")["fieldCount"])

    def test_lineage_search_uses_displayed_type_even_for_legacy_spacing(self):
        service = AssetsService()
        for raw, label in (("decimal(　7 , 3 )", "NUMERIC(7,3)"), ("character varying (\x1c23\t)", "VARCHAR(23)"),
                           ("decimal(７,３)", "NUMERIC(７,３)")):
            with self.subTest(raw=raw):
                execute_statements_core(self.profile, [
                    update(asset_field).where(asset_field.c.field_id == self.field_ids[0]).values(data_type=raw),
                ])

                def read(keyword):
                    return service.get_field_catalog(
                        asset_id=self.asset_ids[0], profile="internal", view="lineage", keyword=keyword,
                    )

                self.assertEqual(label, read("")["items"][0]["type"])
                self.assertEqual(1, read(label)["total"])
                self.assertEqual(0, read(raw)["total"])

    def test_search_masks_match_public_descriptions_across_database_locales(self):
        service = AssetsService()
        for key in ("schema　", "token\x1c", "dİr", "toKen", "ſchema", "urı"):
            with self.subTest(key=key):
                execute_statements_core(self.profile, [
                    update(asset_field).where(asset_field.c.field_id == self.field_ids[0]).values(
                        field_cn_name="Visible", field_desc=f"{key}=hidden1055　allowed1055",
                    ),
                ])

                def catalog(keyword):
                    return service.get_field_catalog(
                        asset_id=self.asset_ids[0], profile="strict", view="lineage", keyword=keyword,
                    )

                self.assertEqual("[已隐藏]　allowed1055", catalog("")["items"][0]["description"])
                self.assertEqual(0, catalog("hidden1055")["total"])
                self.assertEqual(1, catalog("allowed1055")["total"])

    def test_lineage_field_names_use_ecmascript_trim_instead_of_python_strip(self):
        service = AssetsService()
        first, second, third = self.field_ids
        execute_statements_core(self.profile, [
            update(asset_field).where(asset_field.c.field_id == second).values(field_name=" \ufeff\t"),
            update(asset_field).where(asset_field.c.field_id == third).values(field_name="\x85"),
        ])

        def read(view):
            return service.get_field_catalog(asset_id=self.asset_ids[0], profile="internal", view=view)

        self.assertEqual(2, read("summary")["fieldCount"])
        self.assertEqual([first, third], [r["fieldId"] for r in read("lineage")["items"]])
        filtered = service.get_field_catalog(
            asset_id=self.asset_ids[0], profile="internal", view="lineage", keyword="\ufeff\x85 ",
        )
        self.assertEqual([third], [r["fieldId"] for r in filtered["items"]])
        for view in ("manual", "mapping"):
            self.assertEqual([first, second, third], [r["fieldId"] for r in read(view)["items"]])

    def test_field_catalog_searches_only_displayed_labels_and_retains_registration_rows(self):
        service = AssetsService()
        asset_id = self.asset_ids[0]
        first, second, third = self.field_ids
        execute_statements_core(self.profile, [
            update(asset_field).where(asset_field.c.field_id == first).values(
                field_name="Éco_%~", field_cn_name="ALPHA", field_desc="alpha schema=hidden1055", data_type="int",
            ),
            update(asset_field).where(asset_field.c.field_id == second).values(
                field_name="ecoabc", data_type="decimal( 7 , 3 )", field_desc="token=secret1055",
            ),
            update(asset_field).where(asset_field.c.field_id == third).values(field_name=" 	　"),
        ])

        def read(view="summary", **kwargs):
            return service.get_field_catalog(asset_id=asset_id, profile="strict", view=view, **kwargs)

        self.assertEqual(2, read()["fieldCount"])
        self.assertEqual([first], [f["fieldId"] for f in read("mapping", keyword="éco")["items"]])
        self.assertEqual(0, read("mapping", keyword="hidden1055")["total"])
        self.assertEqual(0, read("mapping", keyword="integer")["total"])
        self.assertEqual({"fieldId", "assetId", "name", "cn"}, set(read("mapping")["items"][2]))
        self.assertEqual(self.field_ids, [f["fieldId"] for f in read("manual")["items"]])
        for keyword, expected in (
            ("", [first, second]), ("ALPHA · alpha", [first]), (" _%~ ", [first]), ("éco", [first]),
            ("eco", [second]), ("integer", [first]), ("numeric(7,3)", [second]), ("decimal", []),
            ("hidden1055", []), ("secret1055", []),
        ):
            with self.subTest(keyword=keyword):
                result = read("lineage", keyword=keyword)
                self.assertEqual(len(expected), result["total"])
                self.assertEqual(expected, [f["fieldId"] for f in result["items"]])
                self.assertNotIn("hidden1055", str(result["items"]))
                self.assertNotIn("secret1055", str(result["items"]))
        execute_statements_core(self.profile, [
            update(asset_field).where(asset_field.c.field_id == second).values(is_deleted="Y"),
        ])
        self.assertEqual(1, read()["fieldCount"])
        self.assertEqual(2, read("manual")["total"])

    def test_reference_pages_and_selection_do_not_expand_children(self):
        service = AssetsService()
        for number in (1, 2, 3):
            self.executed_sql.clear()
            result = service.get_table_references(
                profile="internal", keyword=self.live_name, page=number, page_size=1,
            )
            self.assertEqual(2, result["total"])
            self.assertEqual(self.asset_ids[number - 1:number], [r["assetId"] for r in result["items"]])
            self.assertEqual(2 if number == 3 else 1, len(self.executed_sql))
            self.assertNotIn("p_asset_field", str(self.executed_sql))
            if number <= 2:
                self.assertEqual(f"fixture_{number-1}", result["items"][0]["schemaName"])
                self.assertNotIn("fields", result["items"][0])
        for profile, total in (("internal", 1), ("strict", 0)):
            query = f"fixture_1.{self.live_name}"
            self.assertEqual(total, service.get_table_references(profile=profile, keyword=query)["total"])
        self.executed_sql.clear()
        self.assertEqual(0, service.get_table_references(profile="internal", ids=[])["total"])
        self.assertEqual(0, self.indicator.get_indicator_references(ids=[])["total"])
        self.assertEqual([], self.executed_sql)
        selected = service.get_table_references(profile="strict", ids=self.asset_ids[::-1] + self.asset_ids)
        self.assertEqual(self.asset_ids, [row["assetId"] for row in selected["items"]])
        self.assertNotIn("schemaName", selected["items"][0])
        self.assertNotIn("qualifiedName", selected["items"][0])
        self.assertEqual(1, len(self.executed_sql))
        self.executed_sql.clear()
        result = self.indicator.get_indicator_references(keyword=self.prefix, page_size=3, page=3)
        self.assertEqual(7, result["total"])
        self.assertEqual([self.indicator_codes[6]], [row["indicatorId"] for row in result["items"]])
        self.assertEqual(1, len(self.executed_sql))
        self.assertNotIn("p_indicator_source", str(self.executed_sql))
        self.assertNotIn("caliber_sql", str(self.executed_sql))
        self.executed_sql.clear()
        keys = self.indicator_codes[5:] + [self.prefix + "missing"]
        selected = self.indicator.get_indicator_references(ids=keys)
        self.assertEqual(self.indicator_codes[5:7], [r["indicatorId"] for r in selected["items"]])
        self.assertEqual(1, len(self.executed_sql))
        self.assertEqual(0, self.indicator.get_indicator_references(keyword=self.prefix + "person")["total"])

    def test_reference_empty_schema_uses_the_same_visible_layer_fallback_as_detail(self):
        execute_statements_core(self.profile, [
            update(asset_table).where(asset_table.c.asset_id == self.asset_ids[0]).values(
                schema_name=" ", layer_code="dwd", qualified_name=None),
        ])
        with patch.dict(os.environ, {"ASSET_SCHEMA_PREFIX": self.prefix}):
            assets = AssetsService()
        schema = self.prefix + "DWD"
        result = assets.get_table_references(profile="internal", keyword=schema)
        self.assertEqual([schema], [row["schemaName"] for row in result["items"]])
        self.assertEqual(0, assets.get_table_references(profile="strict", keyword=schema)["total"])

    def test_reference_hidden_text_cannot_change_visible_hits_or_total(self):
        a = AssetsService()
        visible = self.prefix + "visible"
        hidden = self.prefix + "private"
        secret = self.prefix + "private_key"
        execute_statements_core(self.profile, [
            update(asset_table).where(asset_table.c.asset_id == self.asset_ids[0])
            .values(table_cn_name=f"{visible} schema={hidden} normal path={hidden}"),
            update(asset_field).where(asset_field.c.field_id == self.field_ids[0])
            .values(field_cn_name=None, field_desc=f"{visible} schema={hidden} extra host={hidden}"),
            update(indicator_item).where(indicator_item.c.indicator_pk == self.indicator_ids[0])
            .values(indicator_name=f"{visible} token={secret}", path_desc=f"jdbc:postgresql://{hidden}/example"),
            update(report_asset).where(report_asset.c.report_pk.in_(self.report_ids[:2]))
            .values(owner_name=f"{visible} token={secret}", maintainer_name=f"{visible} token=other"),
        ])
        for get, params in (
            (a.get_table_references, {}), (a.get_field_references, {"asset_id": self.asset_ids[0]}),
            (self.indicator.get_indicator_references, {}),
        ):
            for keyword, total in ((visible, 1), (hidden, 0)):
                result = get(profile="strict", keyword=keyword, **params)
                self.assertEqual(total, result["total"])
                self.assertEqual(total, len(result["items"]))
                self.assertNotIn(hidden, str(result["items"]))
        self.assertEqual(1, a.get_table_references(profile="internal", keyword=hidden)["total"])
        self.assertEqual(0, self.indicator.get_indicator_references(profile="internal", keyword=secret)["total"])
        self.assertEqual(0, self.report.get_report_reference_values("people", keyword=secret)["total"])
        names = self.report.get_report_reference_values("people", keyword=visible)
        self.assertEqual([visible + " [已隐藏]"], names["items"])
        self.assertEqual(1, names["total"])

    def test_reference_indicator_skips_malformed_dimension_in_search(self):
        execute_statements_core(self.profile, [
            update(indicator_item).where(indicator_item.c.indicator_pk == self.indicator_ids[0])
            .values(dimension_code="bad-code"),
        ])
        self.assertEqual(0, self.indicator.get_indicator_references(keyword="bad-code")["total"])
        entry = self.indicator.get_indicator_references(ids=self.indicator_codes[:1])["items"][0]
        self.assertEqual("", entry["dimension"])

    def test_reference_indicator_ids_require_exact_spelling(self):
        code = self.indicator_codes[0]
        self.assertEqual(0, self.indicator.get_indicator_references(ids=[code.lower()])["total"])
        self.assertEqual(0, self.indicator.get_indicator_references(ids=[code + " "])["total"])
        self.assertEqual(0, self.indicator.get_indicator_references(ids=[code.replace("I", "Í")])["total"])

    def test_reference_legacy_periods_can_be_reused_and_longer_calibers_win(self):
        period = self.prefix + "period"
        reports = self.report
        previous = ("上一自然周", "上一自然月", "上一自然季")
        execute_statements_core(self.profile, [
            update(report_asset).where(report_asset.c.report_pk == self.report_ids[i]).values(
                stat_period_code="\t" + period + "\n" if i else None, freq_code="\u3000周报\t", time_caliber_desc=value)
            for i, value in enumerate(previous)
        ])
        for i, value in enumerate(previous):
            self.assertEqual(value, reports.get_report_detail(self.report_codes[i])["statCaliber"])
            self.assertIn(value, reports.get_report_reference_values("statCalibers", keyword=value)["items"])
        params = dict(code=self.prefix + "NEW", name="Test", type=self.prefix + "typeA", ownerName="Editor",
                      ownerDept=self.prefix + "deptA", status="enabled", statCaliber="当日",
                      relatedTables=[], relatedIndicators=[])
        with patch.object(reports, "_allowed_code_values", return_value=set()), \
                patch.object(reports, "_allowed_status_values", return_value={"enabled"}):
            periods = reports.get_report_options()["periods"]
            for value in (period, "周", "周报"):
                self.assertIn(value, periods)
                for defaults in (None, {"code": self.report_codes[1]}):
                    normalized = reports._normalize_payload(dict(params, statPeriod=value), defaults=defaults)
                    self.assertEqual(value, normalized["statPeriod"])

    def test_reference_fields_are_bounded_by_selected_ids_and_live_parent(self):
        a = AssetsService()
        execute_statements_core(self.profile, [
            update(asset_field).where(asset_field.c.field_id == self.field_ids[0])
            .values(field_cn_name="", field_desc="Case~%_test", enum_desc="never return enum"),
            update(asset_field).where(asset_field.c.field_id == self.field_ids[1]).values(is_deleted="Y"),
        ])
        self.assertEqual(0, a.get_field_references(asset_id=self.asset_ids[1])["total"])
        first = a.get_field_references(asset_id=self.asset_ids[0], keyword="CASE~%_", page_size=1)
        self.assertEqual(1, first["total"])
        self.assertEqual("Case~%_test", first["items"][0]["cn"])
        self.assertEqual(0, a.get_field_references(asset_id=self.asset_ids[0], keyword="Case%test")["total"])
        self.executed_sql.clear()
        last = a.get_field_references(asset_id=self.asset_ids[0], page=2, page_size=1)
        self.assertEqual((2, self.field_ids[2]), (last["total"], last["items"][0]["fieldId"]))
        self.assertEqual(1, len(self.executed_sql))
        self.executed_sql.clear()
        selected = a.get_field_references(ids=self.field_ids)
        self.assertEqual(first["items"] + last["items"], selected["items"])
        self.assertEqual(1, len(self.executed_sql))
        self.assertNotIn("enum_desc", str(self.executed_sql))
        execute_statements_core(self.profile, [
            update(asset_table).where(asset_table.c.asset_id == self.asset_ids[0]).values(is_deleted="Y")
        ])
        self.assertEqual(0, a.get_field_references(ids=self.field_ids)["total"])
        self.assertEqual(0, a.get_field_references(asset_id=self.asset_ids[0])["total"])
        self.assertEqual(1, a.get_table_references(profile="internal", ids=self.asset_ids)["total"])

    def test_reference_people_preserve_distinct_display_names(self):
        execute_statements_core(self.profile, [
            update(report_asset).where(report_asset.c.report_pk == self.report_ids[0]).values(
                owner_name=self.prefix + "Alex", maintainer_name=self.prefix + "alex"),
            update(asset_table).where(asset_table.c.asset_id == self.asset_ids[0]).values(
                owner_name=self.prefix + "Álex"),
        ])
        result = self.report.get_report_reference_values("people", keyword=self.prefix)
        self.assertEqual(9, result["total"])
        self.assertTrue({self.prefix + name for name in ("Alex", "alex", "Álex")} <= set(result["items"]))

    def test_reference_report_suggestions_preserve_all_sources_and_legacy_precedence(self):
        reports = self.report
        baseline_delays = reports.get_report_reference_values("dataDelays", keyword="T+3")["items"]
        prefix = self.prefix
        execute_statements_core(self.profile, [
            update(asset_table).where(asset_table.c.asset_id == self.asset_ids[0]).values(owner_name=prefix + "table"),
            update(asset_table).where(asset_table.c.asset_id == self.asset_ids[1]).values(
                owner_name=prefix + "hidden", is_deleted="Y"),
            update(report_asset).where(report_asset.c.report_pk == self.report_ids[0]).values(
                maintainer_name=prefix + "maintainer", freq_code="周报", time_caliber_desc="T+3 当日"),
            update(report_asset).where(report_asset.c.report_pk == self.report_ids[1]).values(
                maintainer_name="  " + prefix + "person-1 ", time_caliber_desc=prefix + "free text"),
            update(report_asset).where(report_asset.c.report_pk == self.report_ids[2]).values(
                stat_period_code=prefix + "period", date_caliber_other_desc=prefix + "custom",
                date_caliber_code=prefix + "code", data_timeliness_custom_desc=prefix + "custom",
                data_timeliness_code=prefix + "code", time_caliber_desc=prefix + "shadowed"),
        ])
        expected = [prefix + "maintainer", *(prefix + f"person-{i}" for i in range(1, 8)), prefix + "table"]
        people = []
        for page in (1, 2, 3, 4):
            self.executed_sql.clear()
            result = reports.get_report_reference_values("people", keyword=prefix, page=page, page_size=4)
            self.assertEqual(9, result["total"])
            self.assertEqual(2 if page == 4 else 1, len(self.executed_sql))
            self.assertNotIn("related_tables_json", str(self.executed_sql))
            people.extend(result["items"])
        self.assertEqual(expected, people)
        self.assertEqual([prefix + "custom", prefix + "free text"],
                         reports.get_report_reference_values("statCalibers", keyword=prefix)["items"])
        self.assertEqual([prefix + "custom"], reports.get_report_reference_values("dataDelays", keyword=prefix)["items"])
        self.assertIn("当日", reports.get_report_reference_values("statCalibers", keyword="当日")["items"])
        self.assertIn("T+3", reports.get_report_reference_values("dataDelays", keyword="T+3")["items"])
        execute_statements_core(self.profile, [
            update(report_asset).where(report_asset.c.report_pk == self.report_ids[0]).values(
                time_caliber_desc="t+3 当日"),
        ])
        self.assertEqual(baseline_delays, reports.get_report_reference_values("dataDelays", keyword="T+3")["items"])
        with patch.object(reports, "_allowed_code_values", return_value=set()):
            periods = reports.get_report_options()["periods"]
        self.assertTrue({"周", "周报", prefix + "period"}.issubset(periods))

    def test_indicator_count_stable_ties_join_cardinality_and_legacy(self):
        ids = []
        for page, size in ((1, 3), (2, 3), (3, 1), (4, 0)):
            result = self.indicator.get_indicator_page(keyword=self.prefix, page=page, page_size=3, sort_key="name", sort_direction="desc")
            self.assertEqual((7, size), (result["total"], len(result["items"])))
            self.assertEqual(self.baseline_indicator["stats"]["indicatorCount"] + 7, result["stats"]["indicatorCount"])
            ids.extend(item["id"] for item in result["items"])
        self.assertEqual(self.indicator_codes[:7], ids)
        self.assertEqual(7, len(set(ids)))
        self.assertEqual(7, len(self.indicator.get_indicators(keyword=self.prefix)))
        result = self.indicator.get_indicator_page(keyword=self.prefix, dimension="PRD", status="enabled", page=2, page_size=2)
        self.assertEqual((4, self.indicator_codes[4:7:2]), (result["total"], [item["id"] for item in result["items"]]))
        self.assertEqual(self.baseline_indicator["facets"]["dimension"].get("mem", 0) + 3, result["facets"]["dimension"]["mem"])
        descending = self.indicator.get_indicator_page(keyword=self.prefix, page_size=3, sort_key="id", sort_direction="desc")
        self.assertEqual(self.indicator_codes[6:3:-1], [item["id"] for item in descending["items"]])
        self._assert_executed_bounds("p_indicator_item")

    def test_indicator_page_can_supply_dimension_labels_without_a_second_aggregate(self):
        self._insert_unassigned_indicator()
        service = self.indicator
        options = dict(keyword=self.prefix, dimension="prd", status="enabled", page_size=1, summary=True)

        def group_reads():
            return sum("p_indicator_item" in sql.lower() and "group by" in sql.lower()
                       for sql, _, _ in self.executed_sql)

        with patch.object(service, "_dimension_labels", return_value={"prd": "Products", "missing": "Hidden"}):
            self.executed_sql.clear()
            expected = service.get_indicator_page(**options)
            directory = service.get_dimension_catalog()
            self.assertEqual(2, group_reads())
            self.assertNotIn("dimensions", expected)
            self.executed_sql.clear()
            combined = service.get_indicator_page(**options, include_dimensions=True)
            self.assertEqual(1, group_reads())
            self.assertEqual(dict(expected, dimensions=directory), combined)
            self.assertEqual(expected["stats"]["indicatorCount"], sum(row["count"] for row in directory))
            self.assertNotIn("missing", {row["code"] for row in directory})
            self.assertIn("", {row["code"] for row in directory})
            self.assertEqual(1, len(combined["items"]))

    def test_indicator_unassigned_dimension_filter_is_explicit_and_paged(self):
        identifier = self._insert_unassigned_indicator()
        unassigned = self.indicator.get_indicator_page(
            keyword=self.prefix, dimension_unassigned=True, page=1, page_size=20,
        )
        self.assertEqual((1, [identifier]), (unassigned["total"], [item["id"] for item in unassigned["items"]]))
        self.assertEqual(1, unassigned["facets"]["dimension"][""])

        all_items = self.indicator.get_indicator_page(keyword=self.prefix, page=1, page_size=20)
        self.assertEqual(8, all_items["total"])
        self.assertEqual(8, len(self.indicator.get_indicators(keyword=self.prefix)))
        self._assert_executed_bounds("p_indicator_item")

    def test_indicator_search_uses_resolved_display_names_not_snapshots(self):
        result = self.indicator.get_indicator_page(keyword=self.live_name, page_size=2)
        self.assertEqual((7, 2), (result["total"], len(result["items"])))
        self.assertTrue(all(item["resultTableName"] == self.live_name for item in result["items"]))
        self.assertEqual(0, self.indicator.get_indicator_page(keyword=self.stale_name)["total"])
        self.assertEqual(7, len(self.indicator.get_indicators(keyword=self.stale_name)))
        field = self.prefix + "live_field_0"
        self.assertEqual(7, self.indicator.get_indicator_page(keyword=field)["total"])

    def test_report_count_filters_global_facets_references_and_legacy(self):
        codes = []
        for page, size in ((1, 3), (2, 3), (3, 1), (4, 0)):
            result = self.report.get_report_page(keyword=self.prefix, page=page, page_size=3, sort_key="name", sort_direction="desc")
            self.assertEqual((7, size), (result["total"], len(result["items"])))
            self.assertEqual(self.baseline_report["stats"]["reportCount"] + 7, result["stats"]["reportCount"])
            self.assertEqual(3, result["facets"]["ownerDept"][self.prefix + "deptB"])
            for item in result["items"]:
                self.assertEqual((2, 3), (item["relatedTableCount"], item["relatedIndicatorCount"]))
                self.assertEqual(self.related_tables, item["relatedTables"])
                self.assertEqual(
                    [snapshot["indicatorId"] for snapshot in self.related_indicator_snapshots],
                    [metric["indicatorId"] for metric in item["relatedIndicators"]],
                )
                for metric in item["relatedIndicators"]:
                    self.assertEqual("available", metric["availability"])
                    self.assertEqual(1, metric["sourceCount"])
                    source = metric["sources"][0]
                    self.assertEqual(self.asset_ids[0], source["assetId"])
                    self.assertEqual(self.field_ids[0], source["fieldId"])
                    self.assertEqual("available", source["availability"])
            codes.extend(item["code"] for item in result["items"])
        self.assertEqual(self.report_codes[:7], codes)
        result = self.report.get_report_page(keyword=self.prefix, report_type=self.prefix + "typeA", domain="Synthetic domain",
                                             status="enabled", owner_dept=self.prefix + "deptA", page=2, page_size=2)
        self.assertEqual((4, self.report_codes[4:7:2]), (result["total"], [item["code"] for item in result["items"]]))
        self.assertEqual(7, len(self.report.get_reports(keyword=self.prefix)))
        self._assert_executed_bounds("p_report_asset")

    def test_direct_details_never_call_full_collection_or_depend_on_page(self):
        self.indicator.get_indicator_page(keyword=self.prefix, page_size=1)
        self.report.get_report_page(keyword=self.prefix, page_size=1)
        self.executed_sql.clear()
        with patch.object(self.indicator, "get_indicators", side_effect=AssertionError("full indicators")), \
                patch.object(self.report, "get_reports", side_effect=AssertionError("full reports")):
            self.assertEqual(self.indicator_codes[6], self.indicator.get_indicator_detail(self.indicator_codes[6])["id"])
            self.assertEqual(self.report_codes[6], self.report.get_report_detail(" " + self.report_codes[6].lower() + " ")["code"])
            with self.assertRaises(IndicatorNotFoundError):
                self.indicator.get_indicator_detail(self.indicator_codes[7])
            with self.assertRaises(ReportNotFoundError):
                self.report.get_report_detail(self.report_codes[7])
        detail_queries = [
            (sql, params)
            for sql, params, _ms in self.executed_sql
            if "LIMIT" in sql.upper()
            and ("indicator_id =" in sql or "report_code =" in sql)
        ]
        self.assertEqual(4, len(detail_queries))
        self.assertTrue(any("p_indicator_source" in sql for sql, _params, _ms in self.executed_sql))
        for sql, params in detail_queries:
            self.assertIn("WHERE", sql)
            self.assertIn("LIMIT", sql)
            self.assertNotIn("count(", sql.lower())
            self.assertTrue(params)

    def test_page_literal_search_and_hidden_person_search_policy(self):
        for service, method in ((self.indicator, self.indicator.get_indicator_page), (self.report, self.report.get_report_page)):
            for keyword in ("%", "'_not_sql", self.prefix + "missing_"):
                self.assertEqual(0, method(keyword=keyword, page_size=1)["total"])
            for profile, expected in (("strict", 0), ("internal", 1)):
                result = method(keyword=self.prefix + "person-7", profile=profile, page_size=1)
                self.assertEqual((expected, expected), (result["total"], len(result["items"])))
        empty = self.report.get_report_page(keyword=self.prefix, owner_dept="absent", page_size=2)
        self.assertEqual((0, []), (empty["total"], empty["items"]))
        self.assertEqual(4, empty["facets"]["type"][self.prefix + "typeA"])

    def test_summary_projection_reads_only_current_page_relation_keys(self):
        report_fields = (
            "code name type purpose ownerDept status relatedTableCount relatedTableUnknownCount "
            "relatedTablesStatus relatedIndicatorCount relatedIndicatorUnknownCount relatedIndicatorsStatus"
        ).split()
        indicator_fields = (
            "id name meaning dimension caliber caliberFormula aggregation path status registrar registeredAt"
        ).split()
        for request, fields, count in (
            (self.report.get_report_page, report_fields, 4),
            (self.indicator.get_indicator_page, indicator_fields, 2),
        ):
            for size in (1, 7):
                with self.subTest(module=request.__name__, size=size):
                    params = dict(keyword=self.prefix, page_size=size, sort_key="name", sort_direction="desc")
                    full = request(**params)
                    self.assertEqual(len(full["items"]), size)
                    self.executed_sql.clear()
                    page = request(**params, summary=True)
                    expected = [{key: item[key] for key in fields} for item in full["items"]]
                    self.assertEqual(page, {**full, "items": expected})
                    reads = [q.lower() for q, *_ in self.executed_sql if q.lstrip().upper().startswith("SELECT")]
                    self.assertEqual(len(reads), count)
                    # Keyword predicates may inspect related names. They must not hydrate source rows.
                    self.assertIn("limit", reads[1])
                    self.assertNotIn("caliber_sql", reads[1].split("from", 1)[0])
                    self.assertNotIn("remark_desc", reads[1].split("from", 1)[0])
                    for query in reads[2:]:
                        self.assertNotIn("p_indicator_source", query)
                        self.assertNotIn("p_asset_field", query)
                        self.assertNotIn("path_desc", query)
                        self.assertNotIn("qualified_name", query)
                        self.assertIn(" in (", query)
                    self.executed_sql.clear()
                    self.assertEqual(request(**params, summary=True, page=10**20)["items"], [])
                    self.assertEqual(2, len([q for q, *_ in self.executed_sql if q.lstrip().startswith("SELECT")]))

        self.executed_sql.clear()
        self.indicator.get_indicator_page(summary=True, page_size=2)
        reads = " ".join(q.lower() for q, *_ in self.executed_sql)
        for name in ("p_asset_table", "p_asset_field", "p_indicator_source", "caliber_sql"):
            self.assertNotIn(name, reads)
        matched = self.indicator.get_indicator_page(summary=True, keyword=self.live_name, page=2, page_size=5)
        self.assertEqual(7, matched["total"])
        self.assertEqual(self.indicator_codes[5:7], [item["id"] for item in matched["items"]])

    def test_report_references_preserve_stored_indicator_spelling_and_sources(self):
        i = indicator_item.c
        lower = self.indicator_codes[0].lower()
        padded = " " + self.indicator_codes[2].lower() + " "
        with self._report_transaction():
            # Respect the database's unique key when it cannot store a case pair.
            insensitive = self.report._db.fetch_rows(
                select(i.indicator_pk).where(i.indicator_id == lower, i.indicator_pk == self.indicator_ids[0])
            )
            other = self.indicator_codes[1] if insensitive else lower.upper()
            execute_statements_core(self.profile, [
                update(indicator_item).where(i.indicator_pk == self.indicator_ids[0]).values(indicator_id=lower),
                update(indicator_item).where(i.indicator_pk == self.indicator_ids[1]).values(indicator_id=other),
                update(indicator_item).where(i.indicator_pk == self.indicator_ids[2]).values(indicator_id=padded),
                update(indicator_source).where(indicator_source.c.indicator_pk == self.indicator_ids[1])
                .values(source_field_id=self.field_ids[1]),
            ])
            # An absent spelling still falls back to the normalized key, once.
            requested = [lower, " " + other.lower() + " ", other, padded, lower]
            body = self._report_body(relatedIndicators=[{"indicatorId": code} for code in requested])
            saved = self.report._create_report(body)
            links = saved["relatedIndicators"]
            self.assertEqual([lower, other, padded], [link["indicatorId"] for link in links])
            self.assertEqual(
                [[self.field_ids[0]], [self.field_ids[1]], [self.field_ids[0]]],
                [[source["fieldId"] for source in link["sources"]] for link in links],
            )

            def summary():
                self.executed_sql.clear()
                item, = self.report.get_report_page(keyword=body["code"], summary=True)["items"]
                reads = [sql.lower() for sql, *_ in self.executed_sql if sql.lstrip().startswith("SELECT")]
                self.assertEqual(1, sum("p_indicator_item" in sql for sql in reads))
                self.assertFalse(any("p_indicator_source" in sql for sql in reads))
                return item["relatedIndicatorCount"], item["relatedIndicatorUnknownCount"]

            self.assertEqual((3, 0), summary())
            execute_statements_core(self.profile, [
                update(indicator_item).where(i.indicator_pk == self.indicator_ids[0]).values(is_deleted="Y"),
            ])
            self.assertEqual((2, 1), summary())
            _, retained = self.report._update_report(saved["code"], body)
            first, second, last = retained["relatedIndicators"]
            self.assertEqual((lower, "unknown"), (first["indicatorId"], first["availability"]))
            self.assertFalse(first.get("sources"))
            self.assertEqual((other, padded), (second["indicatorId"], last["indicatorId"]))
            with self.assertRaises(ReportValidationError):
                self.report._normalize_payload(self._report_body(relatedIndicators=[{"indicatorId": lower}]))

    def test_report_summary_preserves_unknown_and_duplicate_reference_counts(self):
        metric = self.indicator_codes[0]
        tables = [*self.related_table_snapshots, *self.related_table_snapshots,
                  {"assetId": "invalid", "tableName": self.live_name}, {"tableName": self.live_name}]
        indicators = [{"indicatorId": metric.lower()}, {"indicatorId": metric},
                      {"indicatorId": self.indicator_codes[-1]}, {"indicatorName": "unbound"}]
        execute_statements_core(self.profile, [
            update(asset_table).where(asset_table.c.asset_id == self.asset_ids[1]).values(is_deleted="Y"),
            update(report_asset).where(report_asset.c.report_pk == self.report_ids[0]).values(
                related_tables_json=json.dumps(tables), related_indicators_json=json.dumps(indicators),
            ),
        ])
        item, = self.report.get_report_page(keyword=self.report_codes[0], summary=True)["items"]
        full = self.report.get_report_detail(self.report_codes[0])
        self.assertEqual(item, {key: full[key] for key in item})
        self.assertEqual((1, 2, "partial"), (
            item["relatedTableCount"], item["relatedTableUnknownCount"], item["relatedTablesStatus"],
        ))
        self.assertEqual((1, 2, "partial"), (
            item["relatedIndicatorCount"], item["relatedIndicatorUnknownCount"], item["relatedIndicatorsStatus"],
        ))
        self.assertNotIn("relatedTables", item)
        self.assertNotIn("relatedIndicators", item)
        self.assertEqual(3, len(full["relatedIndicators"]))
        self.assertEqual(1, full["relatedIndicators"][0]["sourceCount"])

    def test_catalog_page_budget_keeps_global_counts_and_does_not_replay_keyword(self):
        for table, request in (
            ("p_indicator_item", self.indicator.get_indicator_page),
            ("p_report_asset", self.report.get_report_page),
        ):
            for keyword in (None, self.prefix):
                with self.subTest(table=table, keyword=keyword):
                    self.executed_sql.clear()
                    data = request(keyword=keyword, page_size=2, status="enabled")
                    self.assertEqual(2, len(data["items"]))
                    reads = [sql.upper() for sql, _, _ in self.executed_sql if table in sql]
                    self.assertEqual(2, len(reads))
                    self.assertIn("GROUP BY", reads[0])
                    self.assertIn("LIMIT", reads[1])
                    if keyword:
                        self.assertEqual(4, data["total"])
                        self.assertNotIn(" LIKE ", reads[0])
                        self.assertIn(" LIKE ", reads[1])
                        self.assertIn("OVER (", reads[1])
                    else:
                        self.assertIn("COUNT(CASE", reads[0])
                    huge = request(keyword=keyword, status="enabled", page=2**70, page_size=2)
                    self.assertEqual({**data, "page": 2**70, "items": []}, huge)

    def test_keyword_out_of_range_counts_once_and_keeps_the_second_page_ordered(self):
        for table, request in (
            ("p_indicator_item", self.indicator.get_indicator_page),
            ("p_report_asset", self.report.get_report_page),
        ):
            params = dict(keyword=self.prefix, status="enabled", sort_key="name", sort_direction="desc")
            expected = request(**params, page_size=5)
            self.assertEqual(4, expected["total"])
            for page in (2, 3):
                with self.subTest(table=table, page=page):
                    self.executed_sql.clear()
                    actual = request(**params, page=page, page_size=2)
                    self.assertEqual(expected["items"][(page - 1) * 2:], actual["items"])
                    self.assertEqual(expected["total"], actual["total"])
                    self.assertEqual(expected["facets"], actual["facets"])
                    reads = [sql.upper() for sql, _, _ in self.executed_sql if table in sql]
                    self.assertEqual(2, len(reads))
                    self.assertEqual(1, sum(" LIKE " in sql for sql in reads))
                    self.assertIn("LIMIT", reads[-1])

    def test_indicator_and_report_keywords_match_literal_unicode_labels(self):
        label = self.prefix + "Éco~%_ Keep İ"
        execute_statements_core(self.profile, [
            update(indicator_item).where(indicator_item.c.indicator_pk == self.indicator_ids[0])
            .values(indicator_name=label),
            update(report_asset).where(report_asset.c.report_pk == self.report_ids[0]).values(report_name=label),
        ])
        for request in (self.indicator.get_indicator_page, self.report.get_report_page):
            for keyword, count in (
                (label.lower(), 1), ("~%_ keep i", 1), ("\x00missing", 0), (self.prefix + "\x00missing", 0),
            ):
                with self.subTest(request=request.__name__, keyword=keyword):
                    page = request(keyword=keyword)
                    self.assertEqual(count, page["total"])
                    self.assertEqual(count, len(page["items"]))
            if self.provider == "mysql":
                # Preserve the existing case/accent-insensitive LIKE search.
                self.assertEqual(1, request(keyword=self.prefix + "eco")["total"])
        self.assertEqual(0, self.indicator.get_indicator_page(keyword="\x00missing", exact_first=True)["total"])

    def test_field_only_sources_resolve_a_live_owner_without_reassigning_wrong_owners(self):
        pks = self.indicator_ids
        execute_statements_core(self.profile, [
            update(indicator_item).where(indicator_item.c.indicator_pk.in_(pks[:2])).values(source_asset_id=None),
            update(indicator_source).where(indicator_source.c.indicator_pk == pks[0]).values(source_asset_id=None),
            update(indicator_source).where(indicator_source.c.indicator_pk == pks[1]).values(is_deleted="Y"),
            update(indicator_source).where(indicator_source.c.indicator_pk == pks[2])
            .values(source_asset_id=self.asset_ids[1]),
        ])
        term = self.prefix + "live_field_0"
        result = self.indicator.get_indicator_page(keyword=term)
        self.assertEqual(6, result["total"])
        self.assertNotIn(self.indicator_codes[2], [item["id"] for item in result["items"]])
        for code in self.indicator_codes[:2]:
            item = self.indicator.get_indicator_detail(code)
            self.assertEqual("configured", item["sourceRelationsStatus"])
            self.assertEqual(self.asset_ids[0], item["sources"][0]["assetId"])
            self.assertEqual(term, item["resultFieldName"])
        wrong = self.indicator.get_indicator_detail(self.indicator_codes[2])
        self.assertEqual("unknown", wrong["sources"][0]["availability"])
        self.assertNotEqual(term, wrong["resultFieldName"])
        execute_statements_core(self.profile, [
            update(asset_table).where(asset_table.c.asset_id == self.asset_ids[0]).values(is_deleted="Y"),
        ])
        self.assertEqual(0, self.indicator.get_indicator_page(keyword=term)["total"])
        for code in self.indicator_codes[:2]:
            item = self.indicator.get_indicator_detail(code)
            self.assertEqual("unknown", item["sources"][0]["availability"])
            self.assertEqual(self.prefix + "obsolete_field", item["resultFieldName"])

    def test_indicator_search_uses_the_live_header_only_without_active_relations(self):
        pks = self.indicator_ids
        execute_statements_core(self.profile, [
            update(indicator_source).where(indicator_source.c.indicator_pk == pks[0]).values(is_deleted="Y"),
            update(indicator_source).where(indicator_source.c.indicator_pk == pks[1]).values(
                source_asset_id=self.asset_ids[1], source_field_id=None,
            ),
        ])
        for term in ("fixture_0." + self.live_name, self.prefix + "live_field_0"):
            page = self.indicator.get_indicator_page(keyword=term)
            self.assertEqual(6, page["total"])
            self.assertIn(self.indicator_codes[0], [item["id"] for item in page["items"]])
            self.assertNotIn(self.indicator_codes[1], [item["id"] for item in page["items"]])
        execute_statements_core(self.profile, [
            update(asset_table).where(asset_table.c.asset_id == self.asset_ids[0]).values(is_deleted="Y"),
        ])
        self.assertEqual(0, self.indicator.get_indicator_page(keyword=self.prefix + "live_field_0")["total"])
        for code in (self.indicator_codes[0], self.indicator_codes[2]):
            item = self.indicator.get_indicator_detail(code)
            self.assertEqual("unknown", item["sources"][0]["availability"])
            self.assertEqual(self.prefix + "obsolete_field", item["sources"][0]["fieldName"])

    def test_removed_indicator_keeps_snapshot_but_cannot_expose_an_active_source(self):
        indicator = {
            "indicatorId": self.indicator_codes[7], "indicatorName": "Old metric",
            "sourceCount": 1, "sourceUnknownCount": 0, "sourceRelationsStatus": "configured",
            "sources": [{"assetId": self.asset_ids[0], "availability": "available", "tableName": "old"}],
        }
        execute_statements_core(self.profile, [
            update(report_asset).where(report_asset.c.report_pk == self.report_ids[0]).values(
                related_indicators_json=json.dumps([indicator]),
            ),
        ])
        item = self.report.get_report_detail(self.report_codes[0])["relatedIndicators"][0]
        self.assertEqual("unknown", item["availability"])
        self.assertEqual([{**indicator["sources"][0], "availability": "unknown"}], item["sources"])
        self.assertEqual((0, 1, "unknown"),
                         (item["sourceCount"], item["sourceUnknownCount"], item["sourceRelationsStatus"]))

    def test_report_resolves_original_code_before_canonical_fallback_on_reads_and_writes(self):
        service = self.report
        lower = self.report_codes[0].lower()
        upper = lower.upper()
        r = report_asset.c
        with self._report_transaction():
            # The canonical lookup must still work for lower-case URLs.
            self.assertEqual(upper, service.get_report_detail(lower)["code"])
            insensitive = service._db.fetch_rows(
                select(r.report_pk).where(r.report_code == lower, r.report_pk == self.report_ids[0])
            )
            if insensitive:
                # The database's unique index may forbid the pair entirely.
                execute_statements_core(self.profile, [
                    update(report_asset).where(r.report_pk == self.report_ids[0]).values(report_code=lower),
                ])
                target = self.report_ids[0]
            else:
                target = self.report_ids[1]
                execute_statements_core(self.profile, [
                    update(report_asset).where(r.report_pk == target).values(report_code=lower),
                ])
            self.assertEqual(lower, service.get_report_detail(lower)["code"])
            self.assertEqual(target, service._lock_report(lower)[0])
            before, saved = service._update_report(lower, self._report_body(code=lower, name="edited"))
            self.assertEqual((lower, lower, "edited"), (before["code"], saved["code"], saved["name"]))
            self.assertEqual(lower, service._delete_report(lower)["code"])
            for attempt in (service.get_report_detail, service._delete_report):
                with self.assertRaises(ReportNotFoundError):
                    attempt(lower)
            if not insensitive:
                original = service.get_report_detail(upper)
                self.assertEqual(upper, original["code"])
                self.assertNotEqual("edited", original["name"])

    def test_report_exact_write_refuses_a_stale_lowercase_code_after_rename(self):
        service = self.report
        upper = self.report_codes[0]
        lower = upper.lower()
        r = report_asset.c
        with self._report_transaction():
            insensitive = service._db.fetch_rows(
                select(r.report_pk).where(r.report_code == lower, r.report_pk == self.report_ids[0])
            )
            target = self.report_ids[0 if insensitive else 1]
            execute_statements_core(self.profile, [
                update(report_asset).where(r.report_pk == target).values(report_code=lower),
            ])
            old = service.get_report_detail(lower)
            self.assertEqual(lower, old["code"])
            # Another editor renames this row while the first editor is still open.
            renamed = upper if insensitive else self.prefix + "MOVED"
            service._update_report(lower, self._report_body(code=renamed, name="renamed"))
            remaining = service.get_report_detail(upper)
            for operation in (
                lambda: service._delete_report(old["code"], exact_code=True),
                lambda: service._update_report(old["code"], self._report_body(code=lower), exact_code=True),
            ):
                with self.assertRaises(ReportNotFoundError):
                    operation()
                self.assertEqual(remaining, service.get_report_detail(upper))
            self.assertEqual(upper, service.get_report_detail(lower)["code"])

    def test_unchanged_padded_historical_codes_keep_their_database_spelling(self):
        metric = " " + self.indicator_codes[0].lower() + " "
        report = " " + self.report_codes[0].lower() + " "
        with self._indicator_transaction():
            execute_statements_core(self.profile, [
                update(indicator_item).where(indicator_item.c.indicator_pk == self.indicator_ids[0])
                .values(indicator_id=metric),
            ])
            _, saved = self.indicator._update_indicator(metric, self._indicator_body(id=metric))
            self.assertEqual(metric, saved["id"])
        with self._report_transaction():
            execute_statements_core(self.profile, [
                update(report_asset).where(report_asset.c.report_pk == self.report_ids[0]).values(report_code=report),
            ])
            _, saved = self.report._update_report(report, self._report_body(code=report), exact_code=True)
            self.assertEqual(report, saved["code"])

    def test_indicator_edit_preserves_historical_identifier_spelling(self):
        lower = self.indicator_codes[0].lower()
        with self._indicator_transaction():
            execute_statements_core(self.profile, [
                update(indicator_item).where(indicator_item.c.indicator_pk == self.indicator_ids[0])
                .values(indicator_id=lower),
            ])
            before, after = self.indicator._update_indicator(
                lower, self._indicator_body(id=lower, name="edited", sources=[]),
            )
            self.assertEqual((lower, lower, "edited"), (before["id"], after["id"], after["name"]))
            self.assertEqual(lower, self.indicator.get_indicator_detail(lower)["id"])

    def test_report_only_decodes_selected_rows_and_sort_is_whitelisted(self):
        execute_statements_core(self.profile, [update(report_asset).where(report_asset.c.report_pk == self.report_ids[6])
                                             .values(related_tables_json="invalid synthetic JSON")])
        with patch.object(self.report, "_row_to_item", wraps=self.report._row_to_item) as decode:
            result = self.report.get_report_page(keyword=self.prefix, page_size=2, sort_key="invalid SQL sort")
            self.assertEqual(self.report_codes[:2], [item["code"] for item in result["items"]])
            self.assertEqual(2, decode.call_count)
        with self.assertRaises(ReportDataSourceError):
            self.report.get_report_detail(self.report_codes[6])


class SQLiteCatalogPaginationTests(_CatalogPaginationContract, unittest.TestCase):
    def test_workspace_counts_and_rows_share_snapshot_even_when_asset_id_is_zero(self):
        from backend.app.db.manual_governance import registration
        from backend.app.db.tables import manual_code_table as header
        from backend.app.services.manual_governance import ManualGovernanceService

        engine = get_engine(self.profile).execution_options(schema_translate_map={header.schema: "dwp"})
        with engine.begin() as connection:
            self.assertEqual(connection.exec_driver_sql("PRAGMA dwp.journal_mode=WAL").scalar(), "wal")
            connection.execute(update(asset_table).where(asset_table.c.asset_id == self.asset_ids[0]).values(asset_id=0))
            connection.execute(insert(header).values(table_id=0, table_code=self.prefix, table_name="原名",
                                                    table_style="enum", status_code="enabled"))
            connection.execute(insert(registration).values(
                table_id=0, asset_id=0, governance_kind="MAPPING", purpose="用途",
                maintenance_source_kind="UPSTREAM", maintainer_principal="tester", row_version=1,
            ))
        service = ManualGovernanceService()
        fetch = service._fetch_rows
        changed = False

        def interleave(statement):
            nonlocal changed
            rows = fetch(statement)
            if not changed:
                with engine.begin() as writer:
                    writer.execute(update(header).where(header.c.table_id == 0).values(status_code="disabled"))
                changed = True
            return rows

        def read():
            return service.workspace_page(self.prefix, "MAPPING", "enabled", 1, 20)

        with patch.object(service, "_fetch_rows", side_effect=interleave):
            data = read()
        self.assertTrue(changed)
        self.assertEqual((1, 1), (data["total"], len(data["items"])))
        self.assertEqual("BOUND", data["items"][0]["bindingState"])
        self.assertEqual(0, data["items"][0]["governance"]["identity"]["assetId"])
        self.assertEqual(0, read()["total"])

    def test_keyword_search_nul_prefix_does_not_hide_nonblank_indicator_evidence(self):
        name = "\x00amt"
        label = self.prefix + "成交额"
        with database_transaction():
            execute_statements_core(self.profile, [
                update(asset_field).where(asset_field.c.field_id == self.field_ids[0])
                .values(field_name=name, field_cn_name=label),
            ])
        for limit in (1, 5):
            result, reads = self._keyword(label, "indicator", limit, include_field_ids=True)
            self.assertEqual(result["total"], 7)
            for item in result["groups"][0]["items"]:
                self.assertEqual(item["matchedFields"], [{
                    "label": "来源表/字段", "value": f"{name} {label}", "fieldId": self.field_ids[0],
                }])
            self.assertEqual(reads, [limit, limit])

    def _client(self, **services):
        return TestClient(create_fastapi_app(
            **services,
            identity_resolver=lambda _request: None, indicator_service_instance=self.indicator,
            report_service_instance=self.report, authorization_service_instance=AuthorizationService(),
        ))

    def test_explicit_detail_routes_disambiguate_editor_and_dimension_names(self):
        # Only change reserved identifiers in this test's private SQLite database.
        execute_statements_core(self.profile, [
            update(indicator_item).where(indicator_item.c.indicator_pk == self.indicator_ids[0])
            .values(indicator_id="dimensions"),
            update(report_asset).where(report_asset.c.report_pk == self.report_ids[0]).values(report_code="OPTIONS"),
        ])
        self.indicator_codes[0], self.report_codes[0] = "dimensions", "OPTIONS"
        with self._client() as client:
            self.assertIn("items", client.get("/api/indicators/dimensions").json())
            self.assertEqual(401, client.get("/api/reports/options").status_code)
            metric = client.get("/api/indicators/dimensions/detail").json()["data"]
            report = client.get("/api/reports/options/detail").json()["data"]
            self.assertEqual("dimensions", metric["id"])
            self.assertEqual("OPTIONS", report["code"])
            self.assertIn("sources", metric)
            self.assertIn("relatedTables", report)
            for path in ("/api/reports/options/detail", "/api/indicators/dimensions/detail"):
                self.assertEqual(405, client.put(path, json={}).status_code)
                with patch.dict(os.environ, {"PUBLIC_CATALOG_PROFILE": "disabled"}):
                    self.assertEqual(401, client.get(path).status_code)

    def test_report_http_links_to_the_original_lowercase_indicator(self):
        from backend.tests.test_report_option_authority_contract import ReportOptionAuthorityTests

        # This SQLite fixture is private. The two codes can identify different indicators.
        i = indicator_item.c
        execute_statements_core(self.profile, [
            update(indicator_item).where(i.indicator_pk == self.indicator_ids[0])
            .values(indicator_id="new", indicator_name="Original"),
        ])
        body = self._report_body(relatedIndicators=[{"indicatorId": "new"}])
        client, _ = ReportOptionAuthorityTests._authorized_client(self.report)
        url = "/api/reports/" + body["code"]
        with self._report_codes(), client:
            created = client.post("/api/reports", json=body)
            self.assertEqual(201, created.status_code, created.text)
            execute_statements_core(self.profile, [
                update(indicator_item).where(i.indicator_pk == self.indicator_ids[1])
                .values(indicator_id="NEW", indicator_name="Other"),
            ])
            for reply in (created, client.get(url), client.put(url, params={"exactCode": True}, json=body)):
                self.assertIn(reply.status_code, (200, 201), reply.text)
                link, = reply.json()["data"]["relatedIndicators"]
                self.assertEqual(("new", "Original", "available"), (
                    link["indicatorId"], link["indicatorName"], link["availability"],
                ))
            page = client.get("/api/reports", params={"page": 1, "keyword": body["code"], "summary": True})
            item, = page.json()["items"]
            self.assertEqual((1, 0), (item["relatedIndicatorCount"], item["relatedIndicatorUnknownCount"]))

    def test_indicator_lookup_does_not_redirect_a_padded_id(self):
        plain = self.indicator_codes[0]
        padded = " " + plain + " "
        execute_statements_core(self.profile, [
            update(indicator_item).where(indicator_item.c.indicator_pk == self.indicator_ids[1])
            .values(indicator_id=padded),
        ])
        with self._client() as client:
            endpoint = "/api/indicators/references/items"
            for code in (plain, padded):
                result = client.get(endpoint, params={"ids": code})
                self.assertEqual(200, result.status_code, result.text)
                self.assertEqual([code], [row["indicatorId"] for row in result.json()["items"]])
            self.assertEqual(0, client.get(endpoint, params={"ids": plain + " "}).json()["total"])
            self.assertEqual(422, client.get(endpoint, params={"ids": " "}).status_code)

    def test_report_writes_support_exact_code_without_changing_legacy_aliases(self):
        from backend.tests.test_report_option_authority_contract import ReportOptionAuthorityTests

        client, _ = ReportOptionAuthorityTests._authorized_client(self.report)
        upper = self.report_codes[0]
        lower = upper.lower()
        url = "/api/reports/" + lower
        execute_statements_core(self.profile, [
            update(report_asset).where(report_asset.c.report_pk == self.report_ids[1]).values(report_code=lower),
        ])
        original = self.report.get_report_detail(upper)
        with self._report_codes(), client:
            self.assertEqual(lower, client.get(url).json()["data"]["code"])
            moved = self._report_body(code=self.prefix + "MOVED")
            self.assertEqual(200, client.put(url, params={"exactCode": True}, json=moved).status_code)
            self.assertEqual(404, client.delete(url, params={"exactCode": True}).status_code)
            self.assertEqual(404, client.put(url, params={"exactCode": True}, json=moved).status_code)
            self.assertEqual(original, self.report.get_report_detail(upper))
            self.assertEqual(200, client.put(url, json=self._report_body(code=upper)).status_code)
            self.assertEqual(200, client.delete(url).status_code)

    def test_indicator_dimension_opt_in_preserves_public_directory_projection(self):
        with self._client() as client, patch.object(self.indicator, "_dimension_labels", return_value={"prd": "Metric https://hidden.example/path"}):
            for profile in ("internal", "strict"):
                with patch.dict(os.environ, {"PUBLIC_CATALOG_PROFILE": profile}):
                    directory = client.get("/api/indicators/dimensions").json()["items"]
                    page = client.get("/api/indicators", params={
                        "summary": True, "includeDimensions": True, "pageSize": 1, "keyword": self.prefix,
                    }).json()
                    self.assertEqual(directory, page["dimensions"])
                    label = next(row["label"] for row in directory if row["code"] == "prd")
                    self.assertEqual(profile == "internal", "hidden.example" in label)
                    self.assertEqual(1, len(page["items"]))
            self.assertEqual(422, client.get("/api/indicators", params={"includeDimensions": "invalid"}).status_code)

    def test_summary_http_is_opt_in_paged_and_uses_the_same_visibility_as_detail(self):
        with self._client() as client:
            for resource, key, selector, nested in (
                ("reports", self.report_codes[0], "code", "relatedIndicators"),
                ("indicators", self.indicator_codes[0], "id", "sources"),
            ):
                path = f"/api/{resource}"
                params = {"keyword": self.prefix}
                full = client.get(path, params=params).json()
                self.assertNotIn("page", full)
                self.assertIn(nested, full["items"][0])
                self.assertEqual(full, client.get(path, params={**params, "summary": "false"}).json())
                for policy in ("internal", "strict"):
                    with self.subTest(module=resource, policy=policy), patch.dict(
                        os.environ, {"PUBLIC_CATALOG_PROFILE": policy},
                    ):
                        detail = client.get(f"{path}/{key}").json()["data"]
                        self.assertEqual(detail, client.get(f"{path}/{key}/detail").json()["data"])
                        self.assertIn(nested, detail)
                        page = client.get(path, params={**params, "summary": "true"}).json()
                        self.assertEqual((1, 7), (page["page"], page["total"]))
                        item = page["items"][0]
                        self.assertEqual(key, item[selector])
                        self.assertNotIn(nested, item)
                        self.assertEqual(item, {field: detail[field] for field in item})
                        if policy == "strict":
                            self.assertNotIn(self.prefix + "person", json.dumps(item))
            self.assertEqual(422, client.get("/api/indicators", params={"summary": "invalid"}).status_code)

    def test_malformed_header_field_keeps_only_the_visible_live_table_label(self):
        key = self.indicator_ids[0]
        code = self.indicator_codes[0]
        execute_statements_core(self.profile, [
            update(indicator_source).where(indicator_source.c.indicator_pk == key).values(is_deleted="Y"),
        ])
        with self._client() as client, patch.dict(os.environ, {"PUBLIC_CATALOG_PROFILE": "strict"}):
            for damaged in ("bad-id", 3.5, "１２"):
                with self.subTest(field=damaged):
                    execute_statements_core(self.profile, [
                        update(indicator_item).where(indicator_item.c.indicator_pk == key)
                        .values(result_field_id=damaged),
                    ])
                    page = client.get("/api/indicators", params={"keyword": self.live_name, "page": 1}).json()
                    row = next(item for item in page["items"] if item["id"] == code)
                    self.assertEqual(self.live_name, row["resultTableName"])
                    source, = row["sources"]
                    self.assertEqual(self.live_name, source["tableName"])
                    self.assertEqual(("unknown", None, None),
                                     (source["availability"], source.get("assetId"), source.get("fieldId")))
                    self.assertEqual((0, 1), (row["sourceCount"], row["sourceUnknownCount"]))
        execute_statements_core(self.profile, [
            update(asset_table).where(asset_table.c.asset_id == self.asset_ids[0]).values(is_deleted="Y"),
        ])
        self.assertEqual(self.stale_name, self.indicator.get_indicator_detail(code)["resultTableName"])
        self.assertEqual(0, self.indicator.get_indicator_page(keyword=self.live_name)["total"])

    def test_strict_indicator_search_cannot_infer_a_hidden_schema(self):
        execute_statements_core(self.profile, [
            update(indicator_source).where(indicator_source.c.indicator_pk == self.indicator_ids[0])
            .values(is_deleted="Y"),
        ])
        with self._client() as client:
            for options in ({}, {"page": 1}):
                for policy, expected in (("strict", 0), ("internal", 7)):
                    with self.subTest(options=options, policy=policy), patch.dict(
                        os.environ, {"PUBLIC_CATALOG_PROFILE": policy}
                    ):
                        row = client.get("/api/indicators", params={
                            **options, "keyword": "fixture_0." + self.live_name,
                        }).json()
                        self.assertEqual(expected, len(row["items"]))
                        if options:
                            self.assertEqual(expected, row["total"])
                        public_name = client.get("/api/indicators", params={
                            **options, "keyword": self.live_name,
                        }).json()
                        self.assertEqual(7, len(public_name["items"]))

    def test_report_pages_preserve_historical_sqlite_timestamp_text(self):
        for value in ("2026-05-07T03:04:05.010", "2026-05-07 03:04:05.000000", ""):
            execute_statements_core(self.profile, [
                update(report_asset).where(report_asset.c.report_pk == self.report_ids[0])
                .values(updated_at=literal(value)),
            ])
            for keyword in (None, self.prefix):
                with self.subTest(value=value, keyword=keyword):
                    page = self.report.get_report_page(keyword=keyword, report_type=self.prefix + "typeA")
                    self.assertEqual(value, page["items"][0]["updatedAt"])

    def test_dimension_directory_uses_request_projection_for_configured_labels(self):
        label = "Metric password=PrivateMarker https://hidden.example/path"
        with self._client() as client, patch.object(
            self.indicator, "_dimension_labels", return_value={"prd": label},
        ):
            for policy in ("strict", "internal"):
                with self.subTest(policy=policy), patch.dict(os.environ, {"PUBLIC_CATALOG_PROFILE": policy}):
                    result = client.get("/api/indicators/dimensions")
                    self.assertEqual(200, result.status_code)
                    item = next(i for i in result.json()["items"] if i["code"] == "prd")
                    self.assertIn("Metric", item["label"])
                    self.assertNotIn("PrivateMarker", item["label"])
                    self.assertEqual(policy == "internal", "hidden.example" in item["label"])
                    self.assertEqual(self.baseline_indicator["facets"]["dimension"].get("prd", 0) + 4,
                                     item["count"])

    def test_historical_removed_indicator_does_not_keep_unverifiable_counts(self):
        for extra in ({}, {"sources": None}):
            indicator = {
                "indicatorId": self.indicator_codes[7], "indicatorName": "Old metric",
                "sourceCount": 2, "sourceRelationsStatus": "configured", **extra,
            }
            execute_statements_core(self.profile, [
                update(report_asset).where(report_asset.c.report_pk == self.report_ids[0])
                .values(related_indicators_json=json.dumps([indicator])),
            ])
            with self.subTest(extra=extra), self._client() as client:
                result = client.get("/api/reports/" + self.report_codes[0])
                self.assertEqual(200, result.status_code)
                metric = result.json()["data"]["relatedIndicators"][0]
                self.assertEqual("unknown", metric["availability"])
                self.assertEqual([], metric["sources"])
                self.assertEqual(0, metric["sourceCount"])
                self.assertEqual("unconfigured", metric["sourceRelationsStatus"])

    def test_projected_keys_and_keywords_in_pages_and_legacy_collections(self):
        execute_statements_core(self.profile, [
            update(report_asset).where(report_asset.c.report_pk == self.report_ids[0]).values(
                owner_dept_name="owner", purpose_desc="ReportVisible password=HiddenReport",
            ),
            update(indicator_item).where(indicator_item.c.indicator_pk == self.indicator_ids[0]).values(
                dimension_code="password", meaning_desc="MetricVisible password=HiddenMetric",
            ),
        ])
        with self._client() as client, patch.dict(os.environ, {"PUBLIC_CATALOG_PROFILE": "strict"}):
            for route, facet, value, visible, hidden in [
                ("reports", "ownerDept", "owner", "ReportVisible", "HiddenReport"),
                ("indicators", "dimension", "password", "MetricVisible", "HiddenMetric"),
            ]:
                for options in ({}, {"page": 1}):
                    for term in (hidden, self.prefix + "person-1"):
                        result = client.get("/api/" + route, params={**options, "keyword": term})
                        self.assertEqual([], result.json()["items"])
                    result = client.get("/api/" + route, params={**options, "keyword": visible})
                    self.assertEqual(1, len(result.json()["items"]))
                    self.assertNotIn(hidden, result.text)
                    if options:
                        self.assertEqual(1, result.json()["facets"][facet][value])

    def test_root_conflicts_distinguish_occupied_codes_from_surrogate_keys(self):
        from concurrent.futures import ThreadPoolExecutor

        from backend.app.db.tables import operation_log, root_change_log
        from backend.app.services.operation_log_service import OperationLogService
        from backend.app.services.root_service import RootAlreadyExistsError
        from backend.app.services.write_conflicts import ConcurrentWriteError

        service = RootService()
        execute = service._execute
        # Commit a rival through another connection after our check and allocation.
        # A failed INSERT must roll back before rechecking the requested code.
        for requested, occupied, expected in (
            ("different", "other", ConcurrentWriteError), ("same", "same", RootAlreadyExistsError),
        ):
            def race(statements):
                with ThreadPoolExecutor(max_workers=1) as pool:
                    pool.submit(execute_statements_core, self.profile, [
                        insert(root_item).values(
                            root_id=root_id, root_abbr=occupied, root_cn_name="并发", category_name="业务",
                        ),
                    ]).result(timeout=10)
                return execute(statements)

            root_id = next_pk(self.profile, root_item, root_item.c.root_id)
            with patch("backend.app.services.root_service.operation_log_service", OperationLogService()), patch.object(
                service, "_execute", side_effect=race,
            ), self.assertRaises(expected):
                service.create_root({"abbr": requested, "cn": "新", "cat": "业务"})
            self.assertEqual("并发", service.get_root_detail(occupied)["cn"])
            self.assertEqual([], service._db.fetch_rows(select(root_change_log.c.change_id)))
            self.assertEqual([], service._db.fetch_rows(select(operation_log.c.id)))

    def test_root_import_conflicts_and_late_failure_are_atomic(self):
        from backend.app.db.tables import operation_log, root_change_log
        from backend.app.services.operation_log_service import AuditLogError, OperationLogService
        from backend.app.services.root_service import RootAlreadyExistsError
        from backend.app.services.write_conflicts import ConcurrentWriteError

        service = RootService()
        audit = OperationLogService()
        old = {"abbr": "old", "cn": "旧", "cat": "业务"}
        new = dict(old, abbr="new")
        change = dict(old, cn="变更")

        def state():
            return [
                service._db.fetch_rows(select(table).order_by(key))
                for table, key in (
                    (root_item, root_item.c.root_id), (root_change_log, root_change_log.c.change_id),
                    (operation_log, operation_log.c.id),
                )
            ]

        with patch("backend.app.services.root_service.operation_log_service", audit):
            service.create_root(old)
            service.create_root(dict(old, abbr="retired"))
            service.delete_root("retired")
            before = state()
            for payload in ([change, new, new], [new, dict(change, abbr="retired")]):
                with self.assertRaises(RootAlreadyExistsError):
                    service.import_roots({"items": payload}, summary=True)
                self.assertEqual(before, state())
            # Real duplicate primary key on the history table after both business mutations.
            root_id = next_pk(self.profile, root_item, root_item.c.root_id)
            with patch.object(service, "_next_id", side_effect=[root_id, before[1][-1]["change_id"]]), self.assertRaises(
                ConcurrentWriteError,
            ):
                service.import_roots({"items": [change, new]}, summary=True)
            self.assertEqual(before, state())
            with patch.object(audit, "record_required_batch_audit", side_effect=AuditLogError()), self.assertRaises(
                AuditLogError,
            ):
                service.import_roots({"items": [change, new]}, summary=True)
            self.assertEqual(before, state())

    def test_root_import_does_not_follow_a_key_renamed_before_lock(self):
        from concurrent.futures import ThreadPoolExecutor

        from backend.app.services.operation_log_service import OperationLogService
        from backend.app.services.write_conflicts import ConcurrentWriteError

        service = RootService()
        lock = service._db.for_update

        def rename_before_lock(statement):
            with ThreadPoolExecutor(max_workers=1) as pool:
                pool.submit(execute_statements_core, self.profile, [
                    update(root_item).where(root_item.c.root_abbr == "old").values(root_abbr="moved"),
                ]).result(timeout=10)
            return lock(statement)

        row = {"abbr": "old", "cn": "旧", "cat": "业务"}
        with patch("backend.app.services.root_service.operation_log_service", OperationLogService()):
            service.create_root(row)
            with patch.object(service._db, "for_update", side_effect=rename_before_lock), self.assertRaises(
                ConcurrentWriteError,
            ):
                service.import_roots({"items": [dict(row, cn="新"), dict(row, abbr="other")]}, summary=True)
        self.assertEqual([("moved", "旧")], [(r["abbr"], r["cn"]) for r in service.get_roots()])

    def test_root_import_summary_skips_the_final_directory_read_only_when_requested(self):
        from backend.app.services.operation_log_service import OperationLogService

        service = RootService()
        # Use the fixture profile even if services were imported before setUp.
        audit = patch("backend.app.services.root_service.operation_log_service", OperationLogService())
        audit.start()
        self.addCleanup(audit.stop)
        row = {"abbr": "acct", "cn": "账户", "cat": "业务", "example": "acct_id"}
        created = service.import_roots({"items": [row]}, summary=True)
        self.assertEqual({"inserted": 1, "updated": 0}, created)
        with patch.object(service, "get_roots", wraps=service.get_roots) as read:
            summary = service.import_roots({"items": [{**row, "cn": "更新"}]}, summary=True)
            self.assertEqual({"inserted": 0, "updated": 1}, summary)
            summary_reads = read.call_count
            read.reset_mock()
            full = service.import_roots({"items": [{**row, "cn": "账户信息"}]})
            self.assertEqual(summary_reads + 1, read.call_count)
        self.assertEqual((0, 1), (full["inserted"], full["updated"]))
        self.assertEqual(["账户信息"], [r["cn"] for r in full["items"] if r["abbr"] == "acct"])

        client = self._client(root_service_instance=service)
        path = "/api/roots/_lookup"
        with patch.dict(os.environ, {"PUBLIC_CATALOG_PROFILE": "disabled"}):
            self.assertEqual(401, client.get(path, params={"abbr": "acct"}).status_code)
        with patch.dict(os.environ, {"PUBLIC_CATALOG_PROFILE": "strict"}):
            matched = client.get(path, params={"abbr": ["acct", "missing", "acct"]})
            self.assertEqual(200, matched.status_code, matched.text)
            self.assertEqual(client.get("/api/roots").json()["items"], matched.json()["items"])
        for invalid in ("", "bad_code", "x" * 65, ["a"] * 101):
            self.assertEqual(422, client.get(path, params={"abbr": invalid}).status_code)

    def test_field_catalog_http_preserves_identity_access_and_legacy_routes(self):
        client = self._client()
        url = f"/api/assets/{self.asset_ids[0]}/catalog"
        by_name = f"/api/assets/tables/{self.live_name}/catalog"
        with patch.dict(os.environ, {"PUBLIC_CATALOG_PROFILE": "disabled"}):
            for path in (url, by_name, url + "?view=manual", url + "?view=lineage", url + "?view=mapping"):
                self.assertEqual(401, client.get(path).status_code)
        with patch.dict(os.environ, {"PUBLIC_CATALOG_PROFILE": "strict"}):
            self.assertEqual(409, client.get(by_name).status_code)
            self.assertEqual(422, client.get(by_name + "?page=2").status_code)
            self.assertEqual(422, client.get(by_name + "?view=lineage").status_code)
            self.assertEqual(404, client.get("/api/assets/tables/catalog").status_code)
            for params in ({"view": "all"}, {"page": 1}, {"view": "manual", "pageSize": 0}):
                self.assertEqual(422, client.get(url, params=params).status_code)
            summary = client.get(url).json()
            self.assertEqual({"assetId": self.asset_ids[0], "name": self.live_name, "fieldCount": 3}, summary)
            for view, flags in (("manual", {"nullable", "pk", "part"}), ("lineage", {"description"})):
                page = client.get(url, params={"view": view, "pageSize": 1}).json()
                self.assertNotIn("schema", page)
                self.assertEqual((3, 1), (page["total"], len(page["items"])))
                self.assertEqual({"assetId", "fieldId", "name", "cn", "type"} | flags, set(page["items"][0]))
            execute_statements_core(self.profile, [
                update(asset_table).where(asset_table.c.asset_id == self.asset_ids[0]).values(is_deleted="Y"),
            ])
            for view in ("manual", "lineage", "mapping"):
                self.assertEqual(404, client.get(url, params={"view": view}).status_code)
            self.assertEqual(self.asset_ids[1], client.get(by_name).json()["assetId"])

    def test_reference_http_modes_require_scope_and_enforce_public_projection(self):
        client = self._client()
        table_url = "/api/assets/references/tables"
        field_url = "/api/assets/references/fields"
        indicator_url = "/api/indicators/references/items"
        values_url = "/api/reports/references/values"
        with patch.dict(os.environ, {"PUBLIC_CATALOG_PROFILE": "strict"}):
            tables = client.get(table_url, params={"ids": self.asset_ids}).json()
            self.assertEqual((2, 1, 2), (tables["total"], tables["page"], tables["pageSize"]))
            self.assertEqual({"tableName", "tableCn", "assetId", "layer", "domain"}, set(tables["items"][0]))
            self.assertEqual(0, client.get(table_url, params={"keyword": "fixture_1"}).json()["total"])
            indicators = client.get(indicator_url, params={"ids": self.indicator_codes}).json()
            self.assertEqual(7, indicators["total"])
            self.assertEqual({"indicatorId", "indicatorName", "path", "dimension"}, set(indicators["items"][0]))
            fields = client.get(field_url, params={"ids": self.field_ids + self.field_ids}).json()
            self.assertEqual(3, fields["total"])
            self.assertEqual({"assetId", "fieldId", "name", "cn"}, set(fields["items"][0]))
            self.assertEqual(401, client.get(values_url, params={"kind": "people"}).status_code)
        for path, params in (
            (field_url, {}), (field_url, {"assetId": 0}), (field_url, {"assetId": 1, "ids": 1}),
            (table_url, {"ids": ""}), (table_url, {"ids": -1}), (table_url, {"ids": 2**63}),
            (table_url, {"ids": [1] * 101}), (indicator_url, {"ids": " "}),
            (indicator_url, {"ids": "a" * 65}), (indicator_url, {"ids": "x", "keyword": "x"}),
            (table_url, {"ids": 1, "page": 2}), (table_url, {"pageSize": 0}),
        ):
            with self.subTest(path=path, params=params):
                self.assertEqual(422, client.get(path, params=params).status_code)
        self.assertEqual(200, client.get(table_url, params={"pageSize": 999}).json()["pageSize"])
        with patch.dict(os.environ, {"PUBLIC_CATALOG_PROFILE": "disabled"}):
            for path in (table_url, field_url + "?assetId=1", indicator_url, values_url + "?kind=people"):
                self.assertEqual(401, client.get(path).status_code)

    def test_reference_report_option_round_trip_for_typed_and_derived_periods(self):
        from backend.tests.test_report_option_authority_contract import ReportOptionAuthorityTests

        execute_statements_core(self.profile, [
            update(report_asset).where(report_asset.c.report_pk == self.report_ids[0]).values(
                stat_period_code="\tEarlyPeriod\n", freq_code="Every other day"),
            update(report_asset).where(report_asset.c.report_pk == self.report_ids[1]).values(
                stat_period_code=None, freq_code="\u3000周报\t"),
            update(report_asset).where(report_asset.c.report_pk == self.report_ids[2]).values(
                stat_period_code="token=DEMO_PLACEHOLDER"),
        ])
        client, _ = ReportOptionAuthorityTests._authorized_client(self.report)
        with patch.object(self.report, "_allowed_code_values", return_value=set()), \
                patch.object(self.report, "_allowed_status_values", return_value={"enabled"}):
            options = client.get("/api/reports/options").json()["options"]
            self.assertNotIn("DEMO_PLACEHOLDER", str(options))
            self.assertNotIn("[已隐藏]", str(options))
            self.assertTrue({"EarlyPeriod", "周", "周报"}.issubset(options["periods"]))
            payload = dict(code=self.prefix + "NEW", name="New", type=options["reportTypes"][0],
                           ownerName="Editor", ownerDept=options["departments"][0], status="enabled",
                           statPeriod="EarlyPeriod", statCaliber="当日", relatedTables=[], relatedIndicators=[])
            result = client.post("/api/reports", json=payload)
            self.assertEqual(201, result.status_code, result.text)
            self.assertEqual("EarlyPeriod", result.json()["data"]["statPeriod"])
            result = client.put("/api/reports/" + payload["code"], json=dict(payload, statPeriod="周"))
            self.assertEqual(200, result.status_code, result.text)
            self.assertEqual("周", result.json()["data"]["statPeriod"])
            self.assertEqual(200, client.put("/api/reports/" + payload["code"], json=dict(payload, statPeriod="周报")).status_code)
            unknown = client.put("/api/reports/" + payload["code"], json=dict(payload, statPeriod="unknown"))
            self.assertEqual(422, unknown.status_code)
            for blocked in ("token=DEMO_PLACEHOLDER", "[已隐藏]"):
                response = client.put("/api/reports/" + payload["code"], json=dict(payload, statPeriod=blocked))
                self.assertEqual(422, response.status_code)

    def test_readiness_dws_binds_unicode_whitespace_through_jdbc(self):
        from backend.app.db.core import _compile_for_jdbc

        query = select(asset_table.c.asset_id).where(incomplete("data-warehouse"))
        sql, bindings, provider = _compile_for_jdbc(
            "test", query, config={"type": "dws", "schema": "readiness_test"},
        )
        self.assertEqual("gaussdb", provider.name)
        self.assertIn("readiness_test.p_asset_table", sql)
        self.assertIn("btrim(", sql.lower())
        self.assertNotIn("\u3000", sql)
        self.assertEqual(sql.count("?"), len(bindings))
        self.assertTrue(any(isinstance(v, str) and set("\t\r\n\u00a0\u3000") <= set(v) for v in bindings))

    def test_reference_dws_compilation_uses_configured_schema_and_positional_bindings(self):
        from backend.app.db.core import _compile_for_jdbc

        statements = []
        assets = AssetsService()
        with patch("backend.app.db.service.CoreAccess.fetch_rows", side_effect=lambda query: statements.append(query) or []):
            assets.get_table_references(profile="strict", keyword="100%_literal")
            assets.get_field_references(ids=self.field_ids)
            assets.get_field_references(asset_id=self.asset_ids[0], page_size=1)
            self.indicator.get_indicator_references(ids=self.indicator_codes[:2])
            self.indicator.get_indicator_references(profile="strict", keyword=self.prefix)
            self.report._legacy_period_exists("周")
            RootService().lookup_roots(["acct", "order", "acct"])
            for kind in ("people", "statCalibers", "dataDelays"):
                self.report.get_report_reference_values(kind, keyword=self.prefix)
        from backend.app.services.asset_field_catalog import field_count, field_page
        field_count(lambda query: statements.append(query) or [{"n": 0}], self.asset_ids[0])
        for view in ("manual", "lineage", "mapping"):
            field_page(lambda q: statements.append(q) or [], self.asset_ids[0], view=view, profile="strict",
                       keyword=self.prefix + "é%_")
        self.assertEqual(14, len(statements))
        for statement in statements:
            sql, bindings, provider = _compile_for_jdbc(
                "test", statement, config={"type": "dws", "schema": "editor_test"},
            )
            self.assertEqual("gaussdb", provider.name)
            self.assertIn("editor_test.", sql)
            self.assertNotIn(self.prefix, sql)
            self.assertNotIn("utf8mb4", sql)
            self.assertEqual(sql.count("?"), len(bindings))
            self.assertGreater(len(bindings), 0)

    def test_reference_query_budget_distinguishes_the_full_catalog(self):
        # Observe actual materialized rows, including rows a Python slice might discard.
        from backend.app.db.service import CoreAccess

        service = AssetsService()
        sizes = []
        original = CoreAccess.fetch_rows

        def observe(db, query):
            rows = original(db, query)
            sizes.append(len(rows))
            return rows

        with patch.object(CoreAccess, "fetch_rows", observe):
            legacy = service.get_asset_tables(keyword=self.live_name)
            self.assertEqual(3, sum(len(item["fields"]) for item in legacy))
            self.assertGreater(sum(sizes), 2)
            sizes.clear()
            result = service.get_table_references(profile="internal", page_size=1)
            self.assertEqual(2, result["total"])
            self.assertEqual([1], sizes)
            for keys in (self.field_ids[:1], self.field_ids):
                sizes.clear()
                result = service.get_field_references(ids=keys)
                self.assertEqual([len(keys)], sizes)
                self.assertEqual(len(keys), result["total"])
            sizes.clear()
            self.indicator.get_indicator_references(page_size=2)
            self.assertEqual([2], sizes)

    def test_route_page_alias_defaults_clamp_and_unpaged_shape(self):
        client = self._client()
        for route in ("/api/indicators", "/api/reports"):
            for query, page, size in (("page=2&limit=2", 2, 2), ("page=1&pageSize=3&limit=1", 1, 3),
                                      ("page=bad&pageSize=bad", 1, 20), ("page=0&pageSize=0&limit=5", 1, 1),
                                      ("page=-1&pageSize=-3", 1, 1)):
                response = client.get(f"{route}?{query}")
                self.assertEqual(200, response.status_code, response.text)
                data = response.json()
                self.assertEqual((7, page, size), (data["total"], data["page"], data["pageSize"]))
                self.assertIn("facets", data)
                self.assertIn("stats", data)
            unpaged = client.get(route).json()
            self.assertEqual({"items"}, set(unpaged))
            self.assertEqual(7, len(unpaged["items"]))
        with patch("backend.app.utils.pagination.get_page_size_limits", return_value=(20, 7)):
            for route in ("/api/indicators", "/api/reports"):
                data = client.get(f"{route}?page=1&pageSize=10000").json()
                self.assertEqual(7, data["pageSize"])

    def test_route_filters_unassigned_dimension_with_explicit_query_flag(self):
        identifier = self._insert_unassigned_indicator()
        client = self._client()
        filtered = client.get("/api/indicators", params={
            "keyword": self.prefix, "page": 1, "pageSize": 20, "dimensionUnassigned": "true",
        })
        self.assertEqual(200, filtered.status_code, filtered.text)
        self.assertEqual((1, [identifier]), (
            filtered.json()["total"], [item["id"] for item in filtered.json()["items"]],
        ))
        unfiltered = client.get("/api/indicators", params={
            "keyword": self.prefix, "page": 1, "pageSize": 20,
        })
        self.assertEqual(8, unfiltered.json()["total"])

    def test_public_projection_write_permissions_and_detail_routes(self):
        client = self._client()
        with patch.dict(os.environ, {"PUBLIC_CATALOG_PROFILE": "strict"}):
            for route, code, hidden in (("/api/indicators", self.indicator_codes[6], "registrar"),
                                         ("/api/reports", self.report_codes[6], "ownerName")):
                response = client.get(f"{route}?page=1&pageSize=1")
                self.assertEqual(200, response.status_code, response.text)
                self.assertNotIn(hidden, response.json()["items"][0])
                self.assertNotIn(hidden, client.get(f"{route}/{code}").json()["data"])
                self.assertEqual(0, client.get(f"{route}?page=1&keyword={self.prefix}person-7").json()["total"])
                self.assertEqual(401, client.put(f"{route}/{code}", json={}).status_code)
                self.assertEqual(401, client.delete(f"{route}/{code}").status_code)


@unittest.skipUnless(_configured("TEST_DATABASE_PROFILE", "TEST_DATABASE_CONFIG_PATH"), "dedicated PostgreSQL test profile not configured")
class PostgresCatalogPaginationTests(_CatalogPaginationContract, unittest.TestCase):
    provider = "postgres"
    profile_env = "TEST_DATABASE_PROFILE"
    config_env = "TEST_DATABASE_CONFIG_PATH"


if __name__ == "__main__":
    unittest.main()
