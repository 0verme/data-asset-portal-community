"""Operator enrollment, SQLite identity continuity and bounded lookup regressions."""

import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from sqlalchemy import event
from sqlalchemy.engine import Engine

from backend.app.contracts.open_health import HealthGrant
from backend.app.db.health_identity import FENCES, enroll_bindings, verify_fences
from backend.app.db.machine_catalog import MachineCatalog
from backend.app.security.machine_policy import MachineError
from backend.tests.test_open_catalog import fixture
from backend.tests.test_open_metric import INSERT, enroll, ref, writer


def table(pk):
    return HealthGrant(module="dwm", ref=f"table_{pk}", recordId=pk, key="orders")


class HealthIdentityTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = self.root / "catalog.db"
        fixture(self.path)
        self.catalog = MachineCatalog({"type": "sqlite", "database": self.path})
        self.addCleanup(self.catalog.engine.dispose)
        self.db = self.enterContext(closing(sqlite3.connect(self.path, isolation_level=None)))
        # SQLite does not invoke DELETE triggers for REPLACE in this mode.
        self.db.execute("PRAGMA recursive_triggers=OFF")

    def approve(self, *grants):
        return enroll_bindings(self.catalog, self.root, "fixture", grants)

    def active(self):
        return {row[0] for row in self.db.execute("SELECT binding_id FROM p_health_binding WHERE active='Y'")}

    def verify(self):
        with self.catalog.engine.connect() as conn:
            verify_fences(lambda stmt: conn.execute(stmt).mappings().all())

    def test_maximum_batch_one_query_per_module_and_one_bulk_insert(self):
        self.approve(table(10))
        self.db.executemany("INSERT INTO p_asset_table(asset_id,table_name) VALUES (?, 'orders')",
                            [(n,) for n in range(100, 228)])
        grants = [table(n) for n in range(100, 228)]
        with self.assertRaises(ValueError):
            self.approve(*grants, table(10))
        with self.assertRaises(ValueError):
            self.approve(grants[0], grants[1].model_copy(update={"ref": grants[0].ref}))
        calls = []

        def capture(conn, cursor, statement, parameters, context, executemany):
            calls.append((statement, executemany))

        event.listen(Engine, "before_cursor_execute", capture)
        try:
            result = self.approve(*grants)
        finally:
            event.remove(Engine, "before_cursor_execute", capture)
        self.assertEqual(1, sum("p_asset_table" in stmt for stmt, _ in calls))
        inserts = [many for stmt, many in calls if stmt.startswith("INSERT") and "p_health_binding" in stmt]
        self.assertEqual([True], inserts)
        self.assertLessEqual(len(calls), 4)  # BEGIN, fence check, approved records, INSERT
        self.assertEqual([g.ref for g in grants], [row["ref"] for row in result])
        self.assertEqual(128, len({row["bindingId"] for row in result}))
        self.assertEqual(list(reversed(result)), self.approve(*reversed(grants)))
        alias = grants[0].model_copy(update={"ref": "renamed"})
        self.assertEqual(result[0]["bindingId"], self.approve(alias)[0]["bindingId"])

    def test_invalid_or_ambiguous_batch_is_atomic(self):
        with self.assertRaises(MachineError):
            self.approve(table(10), table(999))
        self.assertEqual(set(), self.active())
        with self.assertRaises(MachineError):
            self.verify()
        self.approve(table(10))
        self.db.execute("""
            INSERT INTO p_health_binding
            SELECT 'duplicate', catalog_id, module, asset_pk, asset_key, parent_pk, parent_key, active
            FROM p_health_binding
        """)
        with self.assertRaises(MachineError):
            self.approve(table(10), table(20))
        self.assertEqual(2, len(self.active()))
        with self.assertRaises(MachineError):
            # A missing row cannot cancel a duplicate in the cardinality check.
            self.approve(table(10), table(999))

    def test_pk_moves_replace_and_soft_delete_invalidate_but_owner_edits_do_not(self):
        lineage = HealthGrant(module="lineage", ref="audit", recordId=20, key="orders", auditBatch="a" * 64)
        first = self.approve(table(10), lineage, table(20))
        self.db.execute("UPDATE p_asset_table SET owner_name='Amy', table_desc='Reviewed'")
        self.assertEqual({r["bindingId"] for r in first}, self.active())
        self.db.execute("UPDATE OR REPLACE p_asset_table SET asset_id=20 WHERE asset_id=10")
        self.assertEqual(set(), self.active())
        new = self.approve(table(20))
        self.assertNotEqual(first[-1]["bindingId"], new[0]["bindingId"])
        self.db.execute("INSERT OR REPLACE INTO p_asset_table(asset_id,table_name) VALUES (20,'orders')")
        self.assertEqual(set(), self.active())
        self.approve(table(20))
        self.db.execute("UPDATE p_asset_table SET is_deleted='Y' WHERE asset_id=20")
        self.assertEqual(set(), self.active())
        with self.assertRaises(MachineError):
            self.approve(table(20))
        self.db.execute("UPDATE p_asset_table SET is_deleted='N' WHERE asset_id=20")
        self.assertEqual(set(), self.active())
        self.approve(table(20))
        self.db.execute("DELETE FROM p_asset_table WHERE asset_id=20")
        self.assertEqual(set(), self.active())

    def test_mixed_modules_preserve_order_and_parent_moves_invalidate_children(self):
        self.db.executescript("""
            INSERT INTO p_push_system(system_id,system_code,system_name,system_abbr,protocol_type,host_name,port_no)
                VALUES (1,'target','Target','t','SFTP','test.invalid',22),
                       (2,'other','Other','o','SFTP','test.invalid',22);
            INSERT INTO p_push_job(job_id,system_id,job_code,job_name,target_file_name)
                VALUES (10,1,'job','Job','test.csv');
            INSERT INTO p_upstream_system(system_pk,system_id,system_name,system_abbr,db_type,host_name)
                VALUES (1,'source','Source','s','SQLite','test.invalid');
            INSERT INTO p_field_mapping_table(table_pk,upstream_system_id,source_table_name)
                VALUES (10,1,'orders');
        """)
        push = HealthGrant(module="push", ref="file", recordId=10, key="job", parentId=1, parentKey="target")
        mapping = HealthGrant(module="mapping", ref="map", recordId=10, key="orders", parentId=1, parentKey="source")
        with self.assertRaises(MachineError):
            self.approve(push, mapping.model_copy(update={"parentKey": "wrong"}))
        self.assertEqual(set(), self.active())
        results = self.approve(push, table(10), mapping, table(20))
        self.assertEqual(["file", "table_10", "map", "table_20"], [x["ref"] for x in results])
        self.db.execute("UPDATE OR REPLACE p_push_system SET system_id=1,system_code='target' WHERE system_id=2")
        self.assertEqual({r["bindingId"] for r in results[1:]}, self.active())
        self.db.execute("UPDATE p_upstream_system SET data_source_id=9 WHERE system_pk=1")
        self.assertEqual({results[1]["bindingId"], results[3]["bindingId"]}, self.active())

    def test_business_key_reuse_cannot_reactivate_retired_identity(self):
        self.db.executescript("""
            INSERT INTO p_root_item(root_id,root_abbr,root_cn_name,category_name)
                VALUES (1,'sale','Sale','sample');
            INSERT INTO p_manual_code_table(table_id,table_code,table_name,table_style)
                VALUES (1,'codes','Codes','enum');
            INSERT INTO p_report_asset(report_pk,report_code,report_name,report_type,owner_dept_name,owner_name)
                VALUES (1,'sales','Sales','summary','analytics','Amy');
            INSERT INTO p_api_asset(api_pk,api_code,api_name,method_code,path_text,owner_dept_name,owner_name)
                VALUES (1,'summary','Summary','GET','/sample','analytics','Amy');
            INSERT INTO p_upstream_system(system_pk,system_id,system_name,system_abbr,db_type,host_name)
                VALUES (1,'source','Source','s','SQLite','test.invalid');
        """)
        targets = [
            ("root", "sale", "p_root_item", "root_abbr"),
            ("codeTable", "codes", "p_manual_code_table", "table_code"),
            ("report", "sales", "p_report_asset", "report_code"),
            ("apiAsset", "summary", "p_api_asset", "api_code"),
            ("upstream", "source", "p_upstream_system", "system_id"),
        ]
        grants = [HealthGrant(module=m, ref=m, recordId=1, key=k) for m, k, _, _ in targets]
        before = self.approve(*grants)
        for _, key, name, column in targets:
            self.db.execute(f"UPDATE {name} SET {column}='new'")
            self.db.execute(f"UPDATE {name} SET {column}=?", (key,))
        self.assertEqual(set(), self.active())
        self.approve(*grants)
        self.assertTrue(self.active().isdisjoint(row["bindingId"] for row in before))

    def test_metric_ledger_rejects_swapped_and_retired_uuid(self):
        self.db.executemany(INSERT.replace("dwp.", ""), [(10, "alpha"), (11, "beta")])
        enroll(self.path, self.root, "fixture")
        grants = [HealthGrant(module="indicator", ref=f"k{n}", recordId=n, key=ref(self.path, n))
                  for n in (10, 11)]
        with self.assertRaises(MachineError):
            self.approve(grants[0].model_copy(update={"key": grants[1].key}))
        self.approve(*grants)
        with writer(self.path) as db:
            db.execute("UPDATE dwp.p_indicator_item SET is_deleted='Y' WHERE indicator_pk=10")
        self.assertEqual(1, len(self.active()))
        with self.assertRaises(MachineError):
            self.approve(*grants)

    def test_fences_refuse_replacement_surplus_or_loss_after_enrollment(self):
        self.approve(table(10))
        self.verify()
        name = "health_p_asset_table_update"
        self.db.execute(f"DROP TRIGGER {name}")
        self.db.execute(f"CREATE TRIGGER {name} AFTER UPDATE ON p_asset_table BEGIN SELECT 1; END")
        with self.assertRaises(MachineError):
            self.verify()
        self.db.execute(f"DROP TRIGGER {name}")
        self.db.execute(FENCES[name])
        self.verify()
        self.db.execute("CREATE TRIGGER health_surplus AFTER DELETE ON p_asset_table BEGIN SELECT 1; END")
        with self.assertRaises(MachineError):
            self.verify()
        self.db.execute("DROP TRIGGER health_surplus")
        self.db.execute("CREATE TRIGGER unrelated AFTER INSERT ON p_health_binding BEGIN SELECT 1; END")
        with self.assertRaises(MachineError):
            self.approve(table(20))
        self.db.execute("DROP TRIGGER unrelated")
        for trigger in FENCES:
            self.db.execute(f"DROP TRIGGER {trigger}")
        with self.assertRaises(MachineError):
            self.approve(table(10))
        with self.assertRaises(MachineError):
            self.verify()

    def test_legacy_metric_restore_cannot_roll_back_binding_retirement(self):
        from backend.app.db.metric_identity import restore
        from backend.tests.test_open_metric import backup

        enroll(self.path, self.root, "fixture")
        old = self.root / "original.db"
        backup(self.path, old)
        self.approve(table(10))
        image = self.root / "enrolled.db"
        backup(self.path, image)
        self.db.execute("UPDATE p_asset_table SET is_deleted='Y' WHERE asset_id=10")
        self.db.execute("UPDATE p_asset_table SET is_deleted='N' WHERE asset_id=10")
        for stale in (old, image):
            with self.assertRaises(MachineError):
                restore(self.path, stale, self.root, "fixture")
            self.assertFalse(self.active())
            self.verify()
