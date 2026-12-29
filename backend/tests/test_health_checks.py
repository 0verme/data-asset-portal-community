"""Machine health checks use the checked-in catalog and the real read-only SQLite view."""

import json
import sqlite3
import tempfile
import threading
import time
import unittest
from contextlib import closing
from pathlib import Path
from uuid import uuid4

from sqlalchemy import event

from backend.app.contracts.open_catalog import Account
from backend.app.db.machine_catalog import MachineCatalog
from backend.app.db.metric_identity import enroll
from backend.app.security.machine_policy import MachineError
from backend.app.services.health_checks import evidence_fields, inspect_module
from backend.tests.test_open_catalog import fixture, grant_table
from backend.tests.test_open_metric import INSERT, ref, writer


class HealthChecksTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "catalog.db"
        fixture(self.path, extra=True)
        with writer(self.path) as db:
            db.execute(INSERT, (10, "AMOUNT"))
            db.execute(INSERT, (11, "OTHER"))
        enroll(self.path, self.path.parent, "health")
        self.metric = ref(self.path)
        self.script("""
            UPDATE p_asset_table SET source_key='ingested', domain_code=NULL,
                qualified_name='sales.orders' WHERE asset_id=10;
            INSERT INTO p_indicator_source(indicator_pk,source_asset_id,source_field_id)
                VALUES(10,10,1),(10,10,3),(10,10,3),(11,10,1);
            INSERT INTO p_upstream_system(system_pk,system_id,system_abbr,system_name,db_type,host_name)
                VALUES(1,'source','s','Source','DB','private');
            INSERT INTO p_field_mapping_table(table_pk,upstream_system_id,source_table_name)
                VALUES(1,1,'input');
            INSERT INTO p_field_mapping_field(table_pk,source_field_name,target_field_name,is_deleted)
                VALUES(1,'a',NULL,'N'),(1,'b',' ','N'),(1,'c','done','N'),(1,'d',NULL,'Y');
            INSERT INTO p_root_item(root_id,root_abbr,root_cn_name,category_name)
                VALUES(1,'amt','Amount','test');
            INSERT INTO p_manual_code_table(table_id,table_code,table_name,table_style)
                VALUES(1,'state','State','enum');
            INSERT INTO p_report_asset(report_pk,report_code,report_name,report_type,owner_dept_name,owner_name)
                VALUES(1,'daily','Daily','test','test','private');
            INSERT INTO p_api_asset(api_pk,api_code,api_name,method_code,path_text,owner_dept_name,owner_name)
                VALUES(1,'lookup','Lookup','GET','private','test','private');
            INSERT INTO p_push_system(system_id,system_code,system_name,system_abbr,protocol_type,host_name,port_no)
                VALUES(1,'target','Target','t','test','private',1);
            INSERT INTO p_push_job(job_id,system_id,job_code,job_name,target_file_name)
                VALUES(1,1,'publish','Publish','private');
        """)
        self.catalog = MachineCatalog({"type": "sqlite", "database": self.path})
        self.addCleanup(self.catalog.engine.dispose)
        self.keys = {
            "dwm": "orders", "indicator": self.metric, "upstream": "source", "mapping": "input",
            "root": "amt", "codeTable": "state", "report": "daily", "apiAsset": "lookup", "push": "publish",
        }
        self.parents = {"mapping": "source", "push": "target"}

    def script(self, sql):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.executescript(sql)

    def account(self, module, *, many=0, fields=((1, "amount"),), sources=(1,), **changes):
        grant = dict(module=module, key=self.keys[module], ref="reviewed",
                     recordId=10 if module in ("dwm", "indicator") else 1)
        if module in self.parents:
            grant.update(parentId=1, parentKey=self.parents[module])
        grant.update(changes)
        asset_id = grant["recordId"] if module == "dwm" else 10
        tables = [dict(grant_table(asset_id, fields), qualifiedName="sales.orders")]
        metrics = [dict(metricId=self.metric, sources=[dict(assetId=asset_id, fieldId=f) for f in sources])]
        health = [grant]
        for i in range(100, 100 + many):
            extra = dict(grant, ref=f"other-{i}", recordId=i)
            if module == "dwm":
                tables.append(grant_table(i, [(i, "other")]))
            elif module == "indicator":
                extra["key"] = str(uuid4())
                metrics.append(dict(metricId=extra["key"]))
            health.append(extra)
        return Account(subject="test", role="reader", tables=tables, metrics=metrics, tokens=[], health=health)

    def inspect(self, module, **kwargs):
        account = self.account(module, **kwargs)
        with self.catalog.view(time.monotonic() + 5, threading.Event()) as read:
            def checked_read(statement):
                rows = read(statement)
                for row in rows:
                    self.assertTrue(all(isinstance(value, int) for value in row.values()), tuple(row.keys()))
                return rows

            return inspect_module(checked_read, module, account.health, account)

    def test_registration_gaps_and_remediation(self):
        with writer(self.path) as db:
            db.execute("UPDATE dwp.p_indicator_item SET caliber_desc=' ' WHERE indicator_pk=10")
        expected = {
            "dwm": [("MISSING_OWNER", 1), ("MISSING_DESCRIPTION", 1), ("MISSING_LAYER", 1),
                    ("MISSING_DOMAIN", 1), ("FIELD_DESCRIPTION_GAPS", 1)],
            "indicator": [("METRIC_DEFINITION_GAPS", 1)],
            "upstream": [("MISSING_OWNER", 1), ("MISSING_DESCRIPTION", 1)],
            "mapping": [("FIELD_MAPPING_GAPS", 2)],
            "push": [("PUSH_JOB_GAPS", 1)],
            "root": [("ROOT_DEFINITION_GAPS", 1)],
            "report": [("REPORT_LINK_MISSING", 1)],
            "codeTable": [("CODE_TABLE_GAPS", 1)],
            "apiAsset": [("API_LINK_MISSING", 1)],
        }
        for module, gaps in expected.items():
            with self.subTest(module=module):
                self.assertEqual({"reviewed": (gaps, False)}, self.inspect(module))

        self.script("""
            UPDATE p_asset_table SET source_key=NULL, owner_name='team', table_desc='orders';
            UPDATE p_asset_field SET field_cn_name='Amount', field_desc='Amount' WHERE field_id=1;
            UPDATE p_upstream_system SET owner_name='team', system_desc='Source';
            UPDATE p_field_mapping_field SET target_field_name=source_field_name;
            UPDATE p_root_item SET root_en_name='Amount', root_desc='Amount';
            INSERT INTO p_manual_code_registration(table_id,governance_kind,purpose,
                maintenance_source_kind,maintainer_principal,row_version)
                VALUES(1,'test','States','test','team',1);
            UPDATE p_report_asset SET related_tables_json='[{"assetId":10}]';
            INSERT INTO p_api_relation(api_code,relation_type,target_code) VALUES('lookup','table','orders');
            UPDATE p_push_job SET source_path='private',target_path='private',job_desc='publish';
        """)
        with writer(self.path) as db:
            db.execute("UPDATE dwp.p_indicator_item SET caliber_desc='amount' WHERE indicator_pk=10")
        for module in self.keys:
            with self.subTest(module=module):
                self.assertEqual({"reviewed": ([], False)}, self.inspect(module))
        self.script("UPDATE p_field_mapping_field SET is_deleted='Y'")
        self.assertEqual({"reviewed": ([("MAPPING_FIELDS_MISSING", 1)], False)}, self.inspect("mapping"))

    def test_exact_grants_disabled_unknown_and_deleted(self):
        for module in self.keys:
            with self.subTest(module=module):
                self.assertEqual({}, self.inspect(module, recordId=99))
                if module not in ("dwm", "indicator"):
                    self.assertEqual({}, self.inspect(module, key=self.keys[module].upper()))
        for module in self.parents:
            self.assertEqual({}, self.inspect(module, parentId=2))
            self.assertEqual({}, self.inspect(module, parentKey="moved"))
        self.script("""
            UPDATE p_push_job SET enabled_flag='N';
            UPDATE p_upstream_system SET status_code='disabled';
            UPDATE p_manual_code_table SET status_code='disabled';
            UPDATE p_report_asset SET status_code='disabled',related_tables_json='malformed';
            UPDATE p_api_asset SET status_code='disabled';
        """)
        with writer(self.path) as db:
            db.execute("UPDATE dwp.p_indicator_item SET status_code='disabled'")
        for module in ("upstream", "codeTable", "report", "apiAsset", "push", "indicator"):
            self.assertEqual({"reviewed": None}, self.inspect(module))
        self.script("""
            UPDATE p_push_job SET enabled_flag='Y';
            UPDATE p_push_system SET status_code='disabled';
            UPDATE p_upstream_system SET status_code='unexpected';
            UPDATE p_report_asset SET status_code='enabled',related_tables_json='malformed';
        """)
        self.assertEqual({"reviewed": None}, self.inspect("push"))
        self.assertEqual({}, self.inspect("upstream"))
        self.assertEqual({}, self.inspect("report"))
        self.script("""
            UPDATE p_upstream_system SET is_deleted='Y';
            UPDATE p_root_item SET is_deleted='Y';
            UPDATE p_push_system SET is_deleted='Y';
            UPDATE p_asset_table SET is_deleted='Y';
            UPDATE p_api_asset SET is_deleted='Y';
            UPDATE p_report_asset SET is_deleted='Y';
            DELETE FROM p_manual_code_table;
        """)
        with writer(self.path) as db:
            db.execute("UPDATE dwp.p_indicator_item SET is_deleted='Y'")
        for module in self.keys:
            self.assertEqual({}, self.inspect(module))

    def test_only_matching_reviewed_fields_and_metric_source_links_count(self):
        self.script("UPDATE p_asset_table SET source_key=NULL, owner_name='team', table_desc='orders';")
        fields = [(1, "amount"), (2, "renamed"), (3, "gone"), (4, "amount")]
        self.assertEqual({"reviewed": ([("FIELD_DESCRIPTION_GAPS", 1)], True)},
                         self.inspect("dwm", fields=fields))
        self.assertEqual({"reviewed": ([], False)}, self.inspect("indicator"))
        self.assertEqual({"reviewed": ([("DELETED_FIELD_REFERENCE", 1)], False)},
                         self.inspect("indicator", fields=fields, sources=(1, 3)))
        self.assertEqual({"reviewed": ([("DELETED_FIELD_REFERENCE", 1)], True)},
                         self.inspect("indicator", fields=fields, sources=(1, 2, 3, 4)))
        self.assertEqual({}, self.inspect("indicator", recordId=11))
        self.script("INSERT INTO p_indicator_source(indicator_pk,source_asset_id) VALUES(10,10);")
        self.assertEqual({"reviewed": ([], False)}, self.inspect("indicator", sources=(None,)))
        self.script("UPDATE p_indicator_source SET is_deleted='Y' WHERE source_field_id=3;")
        self.assertEqual({"reviewed": ([], True)}, self.inspect("indicator", fields=fields, sources=(3,)))
        self.script("UPDATE p_asset_table SET qualified_name='other.orders';")
        self.assertEqual({}, self.inspect("dwm"))
        self.assertEqual({"reviewed": ([], True)}, self.inspect("indicator"))

    def test_report_requires_well_formed_local_registration_without_looking_up_targets(self):
        @event.listens_for(self.catalog.engine, "before_cursor_execute")
        def check_scope(_conn, _cursor, statement, _params, _context, _many):
            self.assertNotRegex(statement, r"p_(asset_table|indicator_item|machine_metric_id)")

        def inspect(tables, metrics):
            with closing(sqlite3.connect(self.path)) as db, db:
                db.execute("UPDATE p_report_asset SET related_tables_json=?, related_indicators_json=?",
                           (json.dumps(tables), json.dumps(metrics)))
            return self.inspect("report")

        for entry in (None, {}, "", 123, {"availability": "available"}):
            with self.subTest(entry=entry):
                self.assertEqual({}, inspect([entry], []))
                self.assertEqual({}, inspect([], [entry]))
        for entry in ({"assetId": 0}, {"assetId": True}, {"assetId": -1}, {"assetId": "1x"},
                      {"tableName": "\t  "}, {"tableName": "\u00a0\u2003"}, {"assetId": 10, "availability": "unknown"}):
            self.assertEqual({}, inspect([entry], []))
        for code in (" ", 123, "01", "invalid-code"):
            self.assertEqual({}, inspect([], [{"indicatorId": code}]))
        self.assertEqual({}, inspect([{"assetId": 10}, {}], []))
        self.assertEqual({}, inspect([None], [{"indicatorId": "M_1"}]))
        self.assertEqual({"reviewed": ([("REPORT_LINK_MISSING", 1)], False)}, inspect([], []))
        for entry in ({"assetId": 77}, {"assetId": "77"}, {"tableName": "legacy"}):
            self.assertEqual({"reviewed": ([], False)}, inspect([entry], []))
        self.assertEqual({"reviewed": ([], False)}, inspect([], [{"indicatorId": "M_1"}]))
        tables = [{"assetId": i + 1} for i in range(257)]
        metrics = [{"indicatorId": f"M_{i}"} for i in range(257)]
        self.assertEqual({"reviewed": ([], False)}, inspect(tables[:256], metrics[:256]))
        self.assertEqual({}, inspect(tables, []))
        self.assertEqual({}, inspect([], metrics))

    def test_json_whitespace_is_distinct_from_a_corrupt_blank_document(self):
        for value in (" ", "\n\t", "\u3000", "\u3000[]"):
            self.script(f"UPDATE p_report_asset SET related_tables_json='{value}'")
            self.assertEqual({}, self.inspect("report"))
        self.script("UPDATE p_report_asset SET related_tables_json='\t[ \n ]\r'")
        self.assertEqual({"reviewed": ([("REPORT_LINK_MISSING", 1)], False)}, self.inspect("report"))

    def test_mapping_limit_precedes_grouping_and_is_per_approved_table(self):
        self.script("""
            INSERT INTO p_field_mapping_table(table_pk,upstream_system_id,source_table_name)
                VALUES(100,1,'input'),(101,1,'input'),(102,1,'input'),(103,1,'input');
            WITH RECURSIVE seq(n) AS (SELECT 1 UNION ALL SELECT n+1 FROM seq WHERE n<5000)
            INSERT INTO p_field_mapping_field(table_pk,source_field_name,target_field_name,is_deleted)
                SELECT 100,n,'ok',CASE WHEN n>256 THEN 'Y' ELSE 'N' END FROM seq
                UNION ALL SELECT 101,n,'ok','N' FROM seq WHERE n<=257
                UNION ALL SELECT 102,n,NULL,'N' FROM seq;
        """)
        account = self.account("mapping", many=4)
        batches = []
        with self.catalog.view(time.monotonic() + 5, threading.Event()) as read:
            def inspect_batch(statement):
                rows = read(statement)
                batches.append({row["id"]: row["total"] for row in rows})
                return rows

            results = inspect_module(inspect_batch, "mapping", account.health, account)
        self.assertEqual([{1: 3, 100: 256, 101: 257, 102: 257, 103: 0}], batches)
        self.assertEqual({
            "reviewed": ([("FIELD_MAPPING_GAPS", 2)], False),
            "other-100": ([], False),
            "other-103": ([("MAPPING_FIELDS_MISSING", 1)], False),
        }, results)

    def test_evidence_only_reads_flags_for_one_active_grant(self):
        def missing(module, rule, **changes):
            grant = self.account(module, **changes).health[0]
            projections = []
            with self.catalog.view(time.monotonic() + 5, threading.Event()) as read:
                def single_row(statement):
                    rows = read(statement)
                    self.assertLessEqual(len(rows), 1)
                    self.assertTrue(all(type(v) is bool for row in rows for v in row.values()))
                    projections.append(rows)
                    return rows

                fields = evidence_fields(single_row, module, grant, rule)
            self.assertEqual(1, len(projections))
            return fields

        with writer(self.path) as db:
            db.execute("UPDATE dwp.p_indicator_item SET caliber_desc=' ',source_asset_id=NULL")
        self.assertEqual(["caliber_desc", "result_table"], missing("indicator", "METRIC_DEFINITION_GAPS"))
        self.assertEqual(["root_en_name", "root_desc"], missing("root", "ROOT_DEFINITION_GAPS"))
        self.assertEqual(["source_path", "target_path", "job_desc"], missing("push", "PUSH_JOB_GAPS"))
        self.assertEqual(["maintainer_principal", "purpose"], missing("codeTable", "CODE_TABLE_GAPS"))

        self.script("""
            UPDATE p_root_item SET root_desc='description';
            UPDATE p_manual_code_table SET owner_name='private';
            UPDATE p_push_job SET source_path='private', job_desc='description';
        """)
        with writer(self.path) as db:
            db.execute("UPDATE dwp.p_indicator_item SET result_table_name='orders'")
        self.assertEqual(["caliber_desc"], missing("indicator", "METRIC_DEFINITION_GAPS"))
        self.assertEqual(["root_en_name"], missing("root", "ROOT_DEFINITION_GAPS"))
        self.assertEqual(["target_path"], missing("push", "PUSH_JOB_GAPS"))
        self.assertEqual(["purpose"], missing("codeTable", "CODE_TABLE_GAPS"))

        self.assertEqual([], missing("indicator", "METRIC_DEFINITION_GAPS", recordId=11))
        self.assertEqual([], missing("push", "PUSH_JOB_GAPS", parentKey="moved"))
        self.script("UPDATE p_root_item SET is_deleted='Y'; UPDATE p_manual_code_table SET status_code='disabled'")
        self.assertEqual([], missing("root", "ROOT_DEFINITION_GAPS"))
        self.assertEqual([], missing("codeTable", "CODE_TABLE_GAPS"))
        grant = self.account("root").health[0]
        self.assertEqual([], evidence_fields(self.fail, "root", grant, "CODE_TABLE_GAPS"))
        self.assertEqual([], evidence_fields(self.fail, "push", grant, "PUSH_JOB_GAPS"))

    def test_full_field_and_metric_source_limits(self):
        self.script("""
            WITH RECURSIVE seq(n) AS (SELECT 100 UNION ALL SELECT n+1 FROM seq WHERE n<611)
            INSERT INTO p_asset_field(field_id,asset_id,field_name) SELECT n,10,'f'||n FROM seq;
            INSERT INTO p_indicator_source(indicator_pk,source_asset_id,source_field_id)
                SELECT 10,10,field_id FROM p_asset_field WHERE field_id>=100;
        """)
        fields = [(i, f"f{i}") for i in range(100, 612)]
        sources = range(100, 356)
        issues, partial = self.inspect("dwm", fields=fields, sources=sources)["reviewed"]
        self.assertFalse(partial)
        self.assertIn(("FIELD_DESCRIPTION_GAPS", 512), issues)
        self.script("UPDATE p_asset_field SET is_deleted='Y' WHERE field_id>=100;")
        self.assertEqual({"reviewed": ([("DELETED_FIELD_REFERENCE", 256)], False)},
                         self.inspect("indicator", fields=fields, sources=sources))

    def test_no_query_after_revocation_and_no_success_on_read_failure(self):
        account = self.account("dwm")
        old = account.health
        account.health = []
        self.assertEqual({}, inspect_module(self.fail, "dwm", old, account))

        def unavailable(_):
            raise MachineError("BUDGET_EXCEEDED")

        with self.assertRaises(MachineError):
            inspect_module(unavailable, "dwm", old, self.account("dwm"))

    def test_batched_reads_use_indexed_plans_and_only_project_counts_and_flags(self):
        plans = []

        @event.listens_for(self.catalog.engine, "before_cursor_execute")
        def explain(_conn, cursor, statement, params, _context, _many):
            plans.append([row[-1] for row in cursor.execute("EXPLAIN QUERY PLAN " + statement, params)])

        for module in self.keys:
            with self.subTest(module=module):
                plans.clear()
                result = self.inspect(module, many=63 if module == "indicator" else 127)
                self.assertEqual(["reviewed"], list(result))
                self.assertEqual(2 if module in ("dwm", "indicator") else 1, len(plans))
                if module == "mapping":
                    self.assertIn("idx_p_field_mapping_field_table_deleted", " ".join(plans[0]))
                for plan in plans:
                    self.assertRegex(" ".join(plan), r"SEARCH (?:main\.)?p_")
                    self.assertNotRegex(" ".join(plan), r"SCAN (?:main\.)?p_")
