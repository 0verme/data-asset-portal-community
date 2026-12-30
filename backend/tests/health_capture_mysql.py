"""MySQL health capture on the dedicated MySQL integration fixture only."""
from __future__ import annotations

import os
import secrets
from contextlib import contextmanager
from time import monotonic, time
from unittest.mock import patch

from backend.app.db.facade import get_db_profile
from backend.app.db.health_capture_budget import CaptureBudget, CaptureUnavailable
from backend.app.db.health_capture_mysql import mysql_health_pin, mysql_source
from backend.app.db.mysql_adapter import connect
from backend.app.services import health_capture as capture
from backend.tests.health_capture_support import healthy_portal


@contextmanager
def mysql_view(config, budget):
    with mysql_source(config, budget) as view, view() as conn:
        yield conn


class MySQLHealthCaptureContract:
    def test_pin_and_direct_source_required_before_connecting(self):
        config = dict(type="mysql", host="db", health_snapshot_pin="a" * 64)
        with patch("backend.app.db.health_capture_mysql.connect") as driver:
            for overrides in ({"health_snapshot_pin": None, "catalog_snapshot_pin": "a" * 64},
                              {"dsn": "service=other"}, {"host": "db,backup"}, {"type": "dws"},
                              {"charset": "latin1"}):
                with self.subTest(overrides=overrides), self.assertRaises(CaptureUnavailable):
                    with mysql_view(config | overrides, CaptureBudget()):
                        self.fail("unsafe source accepted")
            driver.assert_not_called()

    def setUp(self):
        with patch.dict(os.environ, {"ASSET_DB_CONFIG_PATH": os.environ["TEST_MYSQL_DATABASE_CONFIG_PATH"]}):
            self.config = get_db_profile(os.environ["TEST_MYSQL_DATABASE_PROFILE"])
        self.assertEqual(self.config["type"], "mysql")
        self.writer = connect(self.config)
        self.addCleanup(self.writer.close)
        self.config["health_snapshot_pin"] = mysql_health_pin(self.config)
        role = "health_" + secrets.token_hex(8)
        first = (1 << 53) + secrets.randbits(44)
        members = tuple(capture.ApprovedTable(
            asset_id=first + n, name=f"résumé_{n}", qualified_name=f"dwp.résumé_{n}"
        ) for n in range(65))
        self.approval = capture.TableApproval(
            role=role, catalog="example", subject="reader", source_pin=self.config["health_snapshot_pin"],
            revision=1, expires_at=int(time()) + 300, members=members,
        )
        with self.writer.cursor() as cur:
            cur.execute("SET SESSION innodb_lock_wait_timeout=1, lock_wait_timeout=1")
            cur.execute("INSERT INTO p_role (role_code, name) VALUES (%s, 'reader')", (role,))
            cur.execute("INSERT INTO p_role_permission VALUES (%s, 'metadata:read')", (role,))
            cur.executemany(
                """INSERT INTO p_asset_table(asset_id, table_name, qualified_name, owner_name, table_desc)
                   VALUES (%s, %s, %s, %s, %s)""",
                [(m.asset_id, m.name, m.qualified_name, "test", "　\t\n" if m == members[-1] else "描述")
                 for m in members],
            )
        self.writer.commit()
        self.addCleanup(self._cleanup)

    def _cleanup(self):
        self.writer.rollback()
        with self.writer.cursor() as cur:
            members = self.approval.members
            cur.execute("DELETE FROM p_asset_table WHERE asset_id BETWEEN %s AND %s",
                        (members[0].asset_id, members[-1].asset_id))
            cur.execute("DELETE FROM p_role WHERE role_code=%s", (self.approval.role,))
        self.writer.commit()

    def _capture(self, approval=None, audit=lambda _: True):
        return capture.capture_table_facts(
            self.config, approval or self.approval, is_current=lambda _: True, audit=audit,
            portal_load=healthy_portal(), budget=CaptureBudget(),
        )

    def test_two_batches_keep_one_snapshot_during_write(self):
        last = self.approval.members[-1]
        project = capture.project_tables
        sizes = []

        def concurrent_write(conn, batch, rules):
            rows = project(conn, batch, rules)
            if rules:
                sizes.append(len(batch))
                if len(sizes) == 1:
                    with self.writer.cursor() as cur:
                        cur.execute("UPDATE p_asset_table SET table_desc='updated' WHERE asset_id=%s",
                                    (last.asset_id,))
                    self.writer.commit()
            return rows

        sockets = []

        def observe(profile):
            sockets.append(connect(profile))
            return sockets[-1]

        with patch.object(capture, "project_tables", concurrent_write), \
                patch("backend.app.db.health_capture_mysql.connect", side_effect=observe):
            result = self._capture()
        self.assertEqual(len(sockets), 2)
        self.assertTrue(all(not sock.open for sock in sockets))
        self.assertEqual([64, 1], sizes)
        self.assertEqual(result.checked, 65)
        self.assertEqual(result.findings, ((last.asset_id, ("MISSING_DESCRIPTION",)),))
        self.assertEqual(self._capture().findings, ())

    def test_approval_requires_exact_role_and_asset_despite_collation(self):
        with self.assertRaisesRegex(CaptureUnavailable, "DENIED"):
            self._capture(self.approval.model_copy(update={"role": self.approval.role.upper()}))
        table = self.approval.members[0]
        for change in ({"name": "resume_0"}, {"name": table.name.upper()},
                       {"qualified_name": table.qualified_name + " "}):
            grant = self.approval.model_copy(update={"members": (table.model_copy(update=change),)})
            with self.subTest(change=change), self.assertRaisesRegex(CaptureUnavailable, "SCOPE_CHANGED"):
                self._capture(grant)

    def test_live_role_is_rechecked_before_second_batch(self):
        project = capture.project_tables
        seen = []

        def disable_role(conn, batch, rules):
            rows = project(conn, batch, rules)
            if rules:
                seen.append(len(batch))
                with self.writer.cursor() as cur:
                    cur.execute("UPDATE p_role SET enabled='N' WHERE role_code=%s", (self.approval.role,))
                self.writer.commit()
            return rows

        with patch.object(capture, "project_tables", disable_role):
            with self.assertRaisesRegex(CaptureUnavailable, "DENIED"):
                self._capture()
        self.assertEqual(seen, [64])

    def test_revoke_during_audit_blocks_return(self):
        def revoke(approval):
            with self.writer.cursor() as cur:
                cur.execute("DELETE FROM p_role_permission WHERE role_code=%s", (approval.role,))
            self.writer.commit()
            return True

        with self.assertRaisesRegex(CaptureUnavailable, "DENIED"):
            self._capture(audit=revoke)

    def test_failed_source_does_not_silently_reconnect(self):
        with self.assertRaisesRegex(CaptureUnavailable, "VIEW_LOST"):
            with mysql_source(self.config, CaptureBudget()) as view:
                with view() as conn:
                    conn.invalidate()
        with self.assertRaisesRegex(CaptureUnavailable, "VIEW_LOST"):
            with view():
                self.fail("closed source cannot reconnect")

    def test_read_only_warnings_and_lost_transaction(self):
        for sql in ("DELETE FROM p_asset_table WHERE FALSE", "SELECT CAST('invalid' AS UNSIGNED)", "ROLLBACK"):
            with self.subTest(sql=sql), self.assertRaises(CaptureUnavailable):
                with mysql_view(self.config, CaptureBudget()) as conn:
                    conn.exec_driver_sql(sql)
            self.assertTrue(conn.closed)
        with self.assertRaisesRegex(CaptureUnavailable, "IDENTITY_CHANGED"):
            with mysql_view(self.config | {"health_snapshot_pin": "0" * 64}, CaptureBudget()):
                self.fail("wrong identity accepted")

    def test_schema_contention_timeout_and_cleanup(self):
        with self.writer.cursor() as cur:
            cur.execute("LOCK TABLES p_asset_table WRITE")
            try:
                with self.assertRaises(CaptureUnavailable):
                    with mysql_view(self.config, CaptureBudget(3)):
                        self.fail("an exclusive lock must prevent capture")
            finally:
                cur.execute("UNLOCK TABLES")
        budget = CaptureBudget()
        with self.assertRaises(CaptureUnavailable):
            with mysql_view(self.config, budget) as conn:
                budget.deadline = monotonic() + 0.3
                conn.exec_driver_sql("SELECT SLEEP(3)")
        self.assertTrue(conn.closed)
        self.assertEqual(self._capture().checked, 65)
