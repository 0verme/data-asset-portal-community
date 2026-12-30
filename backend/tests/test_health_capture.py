"""Online projection: a stable fact view, independent live authority, no shared writer."""
from __future__ import annotations

import sqlite3
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from pathlib import Path
from unittest.mock import patch

from pydantic import ValidationError
from sqlalchemy import select

from backend.app.contracts.open_catalog import TableGrant
from backend.app.db.health_capture import capture_source, project_tables, table_projection
from backend.app.db.health_capture_budget import CaptureBudget, CaptureUnavailable, PortalLoad, PortalSample
from backend.app.db.health_capture_sqlite import sqlite_health_pin
from backend.app.db.tables import asset_table
from backend.app.services.health_capture import ApprovedTable, TableApproval, capture_table_facts
from backend.app.services.health_checks import table_registration_checks
from backend.tests.health_capture_support import healthy_portal
from backend.tests.test_open_catalog import fixture


@contextmanager
def source_view(config, budget):
    with capture_source(config, budget) as new_view, new_view() as conn:
        yield conn


class OnlineCaptureTests(unittest.TestCase):
    def setUp(self):
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = directory / "source.db"
        fixture(self.path)
        self.config = dict(type="sqlite", database=str(self.path))
        self.members = tuple(
            ApprovedTable(asset_id=n, name=f"item_{n}", qualified_name=f"approved.item_{n}")
            for n in range(100, 229)
        )
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executemany(
                "INSERT INTO p_asset_table(asset_id,table_name,qualified_name,owner_name,table_desc) "
                "VALUES(?,?,?,'owner','description')",
                [(m.asset_id, m.name, m.qualified_name) for m in self.members],
            )
        self.config["health_snapshot_pin"] = sqlite_health_pin(self.config)
        self.grant = TableApproval(
            catalog="demo", subject="reviewer", role="reader", source_pin=self.config["health_snapshot_pin"],
            expires_at=int(time.time()) + 120, revision=1, members=self.members,
        )
        self.active = self.grant
        self.audits = []

    def change(self, statement):
        with closing(sqlite3.connect(self.path, timeout=0.25)) as db, db:
            db.execute(statement)

    def run_capture(self, **changes):
        def audit(grant):
            self.audits.append(grant.revision)
            return True

        args = dict(config=self.config, approval=self.grant, is_current=lambda grant: grant is self.active,
                    audit=audit, portal_load=healthy_portal(), budget=CaptureBudget())
        return capture_table_facts(**(args | changes))

    def during_read(self, action, *, during_validation=False):
        start = threading.Event()
        committed = threading.Event()
        original = project_tables

        def writer():
            self.assertTrue(start.wait(5))
            action()
            committed.set()

        def project(conn, batch, rules):
            result = original(conn, batch, rules)
            if not start.is_set() and bool(rules) != during_validation:
                start.set()
                self.assertTrue(committed.wait(5), "writer must commit while the reader is still active")
            return result

        with ThreadPoolExecutor(max_workers=1) as executor:
            task = executor.submit(writer)
            try:
                with patch("backend.app.services.health_capture.project_tables", project):
                    return self.run_capture()
            finally:
                task.result(timeout=6)

    def test_writer_commits_mid_capture_next_capture_sees_change(self):
        data = self.during_read(lambda: self.change(
            "UPDATE p_asset_table SET owner_name='　',table_desc=char(9,10),source_key='source' "
            "WHERE asset_id=228"
        ))
        self.assertEqual((129, ()), (data.checked, data.findings))
        self.assertEqual(((228, ("MISSING_OWNER", "MISSING_DESCRIPTION", "MISSING_LAYER", "MISSING_DOMAIN")),),
                         self.run_capture().findings)
        self.assertEqual([1, 1], self.audits)
        self.change("UPDATE p_asset_table SET owner_name='　A　',table_desc='ok',source_key=NULL WHERE asset_id=228")
        self.assertEqual((), self.run_capture().findings)

    def test_internal_keys_preserve_signed_bigint_without_widening_machine_ids(self):
        ids = (2**53, 2**53 + 1, 2**63 - 1)
        members = tuple(ApprovedTable(asset_id=n, name=f"t{n}", qualified_name=f"app.t{n}") for n in ids)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.executemany(
                "INSERT INTO p_asset_table(asset_id,table_name,qualified_name,table_desc) VALUES(?,?,?,'desc')",
                [(m.asset_id, m.name, m.qualified_name) for m in members],
            )
        self.active = TableApproval.model_validate(self.grant.model_dump() | {"members": members})
        result = self.run_capture(approval=self.active)
        self.assertEqual(tuple((n, ("MISSING_OWNER",)) for n in ids), result.findings)
        for n in (True, -1, 0, 2**63):
            with self.subTest(key=n), self.assertRaises(ValidationError):
                ApprovedTable(asset_id=n, name="t", qualified_name="app.t")
        with self.assertRaises(ValidationError):
            TableGrant(assetId=2**53, name="t", fields=[])

    def test_fresh_role_at_batch_and_after_identity_scan(self):
        for validating in (False, True):
            with self.subTest(validating=validating), self.assertRaisesRegex(CaptureUnavailable, "DENIED"):
                self.during_read(lambda: self.change("UPDATE p_role SET enabled='N' WHERE role_code='reader'"),
                                 during_validation=validating)
            self.change("UPDATE p_role SET enabled='Y' WHERE role_code='reader'")
        self.assertEqual([1], self.audits)

    def test_revoked_policy_or_missing_permission_during_audit_aborts(self):
        def revoke(_approval):
            self.active = None
            return True

        with self.assertRaisesRegex(CaptureUnavailable, "DENIED"):
            self.run_capture(audit=revoke)
        self.active = self.grant

        def remove(_approval):
            self.change("DELETE FROM p_role_permission WHERE role_code='reader'")
            return True

        with self.assertRaisesRegex(CaptureUnavailable, "DENIED"):
            self.run_capture(audit=remove)
        with self.assertRaises(CaptureUnavailable):
            self.run_capture()

    def test_identity_changed_in_earlier_batch_or_during_audit(self):
        with self.assertRaisesRegex(CaptureUnavailable, "SCOPE_CHANGED"):
            self.during_read(lambda: self.change("UPDATE p_asset_table SET is_deleted='Y' WHERE asset_id=100"))
        self.change("UPDATE p_asset_table SET is_deleted='N' WHERE asset_id=100")

        def rename(_approval):
            self.change("UPDATE p_asset_table SET qualified_name='other.item_100' WHERE asset_id=100")
            return True

        with self.assertRaisesRegex(CaptureUnavailable, "SCOPE_CHANGED"):
            self.run_capture(audit=rename)
        with self.assertRaises(CaptureUnavailable):
            self.run_capture()

    def test_audit_fails_closed_expired_approval_and_cancelled_batch(self):
        for invalid in (False, None, 1):
            with self.assertRaisesRegex(CaptureUnavailable, "AUDIT_FAILED"):
                self.run_capture(audit=lambda grant: invalid)
        self.active = self.grant.model_copy(update={"expires_at": 1})
        with self.assertRaisesRegex(CaptureUnavailable, "DENIED"):
            self.run_capture(approval=self.active)
        self.active = self.grant
        stop = threading.Event()
        budget = CaptureBudget(cancelled=stop)

        def stop_after_query(*args):
            rows = project_tables(*args)
            stop.set()
            return rows

        with patch("backend.app.services.health_capture.project_tables", stop_after_query):
            with self.assertRaisesRegex(CaptureUnavailable, "CANCELLED"):
                self.run_capture(budget=budget)
        self.change("UPDATE p_asset_table SET table_desc='still writable' WHERE asset_id=228")
        self.assertFalse(self.audits)

    def test_pressure_latched_during_sql_survives_a_healthy_sample(self):
        budget = CaptureBudget()

        def signal():
            budget.cancelled.set()
            return 1

        def query(conn, batch, rules):
            rows = project_tables(conn, batch, rules)
            conn.connection.driver_connection.create_function("pressure", 0, signal)
            conn.exec_driver_sql("SELECT pressure()").close()
            return rows

        with patch("backend.app.services.health_capture.project_tables", side_effect=query):
            with self.assertRaisesRegex(CaptureUnavailable, "CANCELLED"):
                self.run_capture(budget=budget)
        self.assertTrue(budget.cancelled.is_set())
        self.assertFalse(self.audits)
        self.assertEqual(129, self.run_capture().checked)

    def test_portal_signal_required_before_opening_source(self):
        now = time.monotonic_ns()
        with patch("backend.app.services.health_capture.capture_source") as opened:
            for sample in (None, PortalSample(now - 2_000_000_001, 10, 0), PortalSample(now + 10**10, 10, 0),
                           PortalSample(now, 0, 0), PortalSample(now, True, 0), PortalSample(now, 10, -1)):
                with self.subTest(sample=sample), self.assertRaisesRegex(CaptureUnavailable, "LOAD_UNKNOWN"):
                    self.run_capture(portal_load=PortalLoad(10, lambda: sample))
            with self.assertRaisesRegex(CaptureUnavailable, "LOAD_UNKNOWN"):
                self.run_capture(portal_load=PortalLoad(10, lambda: 1 / 0))
            with self.assertRaisesRegex(CaptureUnavailable, "PORTAL_PRESSURE"):
                self.run_capture(portal_load=PortalLoad(10, lambda: PortalSample(time.monotonic_ns(), 10, 1)))
            opened.assert_not_called()

    def test_writes_take_priority_during_capture_and_audit(self):
        p95 = 11_000_000
        load = PortalLoad(10_000_000, lambda: PortalSample(time.monotonic_ns(), p95, 0))

        def pressure(*_args):
            nonlocal p95
            p95 += 1
            return True

        def query(*args):
            rows = project_tables(*args)
            pressure()
            return rows

        with patch("backend.app.services.health_capture.project_tables", side_effect=query) as reads:
            with self.assertRaisesRegex(CaptureUnavailable, "PORTAL_PRESSURE"):
                self.run_capture(portal_load=load)
            self.assertEqual(reads.call_count, 1)
            self.assertFalse(self.audits)
        p95 = 11_000_000
        with self.assertRaisesRegex(CaptureUnavailable, "PORTAL_PRESSURE"):
            self.run_capture(portal_load=load, audit=pressure)
        self.change("UPDATE p_asset_table SET owner_name='after pressure' WHERE asset_id=228")
        self.assertEqual(self.run_capture().checked, 129)

    def test_non_wal_memory_dws_and_missing_pin_fail_closed(self):
        for provider in ("dws", "gaussdb", "unsupported"):
            with self.assertRaisesRegex(CaptureUnavailable, "UNSUPPORTED"):
                capture_source({"type": provider}, CaptureBudget())
        with self.assertRaises(CaptureUnavailable):
            sqlite_health_pin({"type": "sqlite", "database": ":memory:"})
        with self.assertRaises(CaptureUnavailable):
            self.run_capture(config=dict(self.config, health_snapshot_pin="0" * 64))
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(("delete",), db.execute("PRAGMA journal_mode=DELETE").fetchone())
            with self.assertRaisesRegex(CaptureUnavailable, "WAL_REQUIRED"):
                self.run_capture()
            self.assertEqual(("delete",), db.execute("PRAGMA journal_mode").fetchone())

    def test_storage_pressure_timeout_interrupted_query_and_readonly(self):
        for amount in (0, -1, 31, float("nan")):
            with self.assertRaises(ValueError):
                CaptureBudget(amount)
        with patch("backend.app.db.health_capture_sqlite._MIN_FREE_BYTES", 1 << 62):
            with self.assertRaisesRegex(CaptureUnavailable, "STORAGE_LIMIT"):
                self.run_capture()
        with closing(sqlite3.connect(self.path)) as writer:
            writer.execute("UPDATE p_asset_table SET table_desc='ok' WHERE asset_id=100")
            writer.commit()
            with patch("backend.app.db.health_capture_sqlite._MAX_WAL_BYTES", 0):
                with self.assertRaisesRegex(CaptureUnavailable, "STORAGE_LIMIT"):
                    self.run_capture()
        with self.assertRaisesRegex(CaptureUnavailable, "TIMEOUT"):
            budget = CaptureBudget(0.05)
            with source_view(self.config, budget) as conn:
                conn.exec_driver_sql("WITH RECURSIVE c(i) AS (SELECT 0 UNION ALL SELECT i+1 FROM c) "
                                     "SELECT sum(i) FROM c")
        with self.assertRaises(CaptureUnavailable):
            with source_view(self.config, CaptureBudget()) as conn:
                conn.exec_driver_sql("DELETE FROM p_asset_table")
        self.assertEqual(129, self.run_capture().checked)

    def test_file_replacement_and_lost_transaction(self):
        with self.assertRaisesRegex(CaptureUnavailable, "VIEW_LOST"):
            with source_view(self.config, CaptureBudget()) as conn:
                conn.connection.driver_connection.rollback()
                conn.execute(select(asset_table.c.asset_id).limit(1))
        self.path.rename(self.path.with_suffix(".previous"))
        fixture(self.path)
        self.change("PRAGMA journal_mode=WAL")
        with self.assertRaisesRegex(CaptureUnavailable, "SOURCE_CHANGED"):
            self.run_capture()

    def test_configured_link_switch_while_original_file_remains(self):
        link = self.path.with_name("configured")
        link.symlink_to(self.path)
        other = self.path.with_name("replacement")
        fixture(other)
        replacement = self.path.with_name("next")
        replacement.symlink_to(other)

        def switch(_grant):
            replacement.replace(link)
            return True

        with self.assertRaisesRegex(CaptureUnavailable, "SOURCE_CHANGED"):
            self.run_capture(config=dict(self.config, database=str(link)), audit=switch)

    def test_scope_retired_during_final_identity_scan(self):
        # This simulates the independent authorization generation advancing
        # while the last reader still sees a pre-change catalog.
        def retire():
            self.change("UPDATE p_asset_table SET is_deleted='Y' WHERE asset_id=228")
            self.active = None

        with self.assertRaisesRegex(CaptureUnavailable, "DENIED"):
            self.during_read(retire, during_validation=True)

    def test_second_capture_is_rejected_and_failed_capture_releases_reservation(self):
        def compete(_grant):
            with self.assertRaisesRegex(CaptureUnavailable, "BUSY"):
                self.run_capture()
            return False

        with self.assertRaisesRegex(CaptureUnavailable, "AUDIT_FAILED"):
            self.run_capture(audit=compete)
        self.assertEqual(129, self.run_capture().checked)

    def test_bounded_queries_approval_shape_and_index_plan(self):
        for members in ((), self.members[:1] * 2, tuple(reversed(self.members))):
            with self.assertRaises(ValidationError):
                TableApproval.model_validate(self.grant.model_dump() | {"members": members})
        with patch("backend.app.services.health_capture.project_tables", wraps=project_tables) as reads:
            self.run_capture()
            self.assertEqual([64, 64, 1, 64, 64, 1], [len(c.args[1]) for c in reads.call_args_list])
        with source_view(self.config, CaptureBudget()) as conn:
            stmt = table_projection("sqlite", self.members[:64], table_registration_checks())
            plan = str(stmt.compile(dialect=conn.dialect, compile_kwargs={"literal_binds": True}))
            plan = plan.replace("__app__.", "").replace('"__app__".', "")
            rows = list(conn.exec_driver_sql("EXPLAIN QUERY PLAN " + plan))
            self.assertTrue(any("INTEGER PRIMARY KEY" in row[-1] for row in rows), rows)
            self.assertFalse(any("SCAN p_asset_table" in row[-1] for row in rows), rows)
