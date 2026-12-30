"""Online health capture against an explicitly configured disposable PostgreSQL database."""
from __future__ import annotations

import os
import secrets
import time
import unittest
import uuid
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from sqlalchemy import select

from backend.app.db.facade import get_db_profile
from backend.app.db.health_capture_budget import CaptureBudget, CaptureUnavailable
from backend.app.db.health_capture_postgres import postgres_health_pin, postgres_source
from backend.app.db.postgres_adapter import connect
from backend.app.db.tables import asset_table, rbac_role
from backend.app.migrations.schema import render_baseline_for_profile
from backend.app.services import health_capture
from backend.tests.health_capture_support import healthy_portal


@contextmanager
def _view(config, budget):
    with postgres_source(config, budget) as factory, factory() as conn:
        yield conn


class HealthCaptureProfileTests(unittest.TestCase):
    def test_legacy_pin_missing_identity_and_indirect_host_fail_before_connect(self):
        config = dict(type="postgres", host="db", health_snapshot_pin="a" * 64)
        with patch("backend.app.db.health_capture_postgres.connect") as driver:
            for overrides in ({"health_snapshot_pin": None, "catalog_snapshot_pin": "a" * 64},
                              {"health_snapshot_pin": "bad"}, {"type": "gaussdb"},
                              {"host": "db,replica"}, {"dsn": "service=test"}):
                with self.subTest(overrides=overrides), self.assertRaises(CaptureUnavailable):
                    with _view(config | overrides, CaptureBudget()):
                        self.fail("unexpected capture")
            driver.assert_not_called()


@unittest.skipUnless(os.getenv("TEST_DATABASE_PROFILE") and Path(os.getenv("TEST_DATABASE_CONFIG_PATH", "")).is_file(),
                     "dedicated PostgreSQL test profile required")
class PostgresHealthCaptureTests(unittest.TestCase):
    def setUp(self):
        from psycopg import sql

        profile = os.environ["TEST_DATABASE_PROFILE"]
        with patch.dict(os.environ, {"ASSET_DB_CONFIG_PATH": os.environ["TEST_DATABASE_CONFIG_PATH"]}):
            os.environ.pop("ASSET_DB_PASSWORD", None)
            admin = get_db_profile(profile)
        self.assertEqual(admin["type"], "postgres")
        self.assertFalse(admin.get("dsn"))
        suffix = uuid.uuid4().hex
        self.schema, self.role = "hc_" + suffix, "reader_" + suffix
        admin["schema"] = self.schema
        self.writer = connect(admin)
        self.addCleanup(self.writer.close)
        self.writer.execute(f"CREATE SCHEMA {self.schema}")
        self.writer.execute(render_baseline_for_profile(admin, "postgresql"))
        self.config = dict(admin, user=self.role, password=secrets.token_urlsafe(24))
        self.writer.execute(sql.SQL("CREATE ROLE {} LOGIN NOINHERIT PASSWORD {}").format(
            sql.Identifier(self.role), sql.Literal(self.config["password"])))
        self.writer.execute(f"""
            GRANT USAGE ON SCHEMA {self.schema} TO {self.role};
            GRANT SELECT ON p_asset_table, p_role, p_permission, p_role_permission TO {self.role};
            GRANT EXECUTE ON FUNCTION pg_catalog.pg_control_system() TO {self.role};
            INSERT INTO p_role (role_code, name) VALUES ('reader', 'Reader');
            INSERT INTO p_asset_table(asset_id, table_name, table_desc) VALUES (1, 'orders', 'first');
        """)
        self.writer.commit()
        self.addCleanup(self._cleanup)
        self.config["health_snapshot_pin"] = postgres_health_pin(self.config)

    def _cleanup(self):
        self.writer.rollback()
        self.writer.execute(f"""
            DROP SCHEMA {self.schema} CASCADE;
            REVOKE EXECUTE ON FUNCTION pg_catalog.pg_control_system() FROM {self.role};
            DROP ROLE {self.role};
        """)
        self.writer.commit()

    def _approval(self):
        self.writer.execute("""
            INSERT INTO p_permission (permission_code, resource, action, name)
            VALUES ('metadata:read', 'metadata', 'read', 'Read');
            INSERT INTO p_role_permission VALUES ('reader', 'metadata:read');
            INSERT INTO p_asset_table (asset_id, table_name, qualified_name, owner_name, table_desc)
            SELECT n, 'orders' || n, 'app.orders' || n,
                   CASE WHEN n = 164 THEN '　\t' ELSE 'owner' END,
                   CASE WHEN n = 165 THEN '　\n' ELSE ' description　' END
            FROM generate_series(100, 165) n;
        """)
        self.writer.commit()
        return health_capture.TableApproval(
            catalog="test", subject="test", role="reader", revision=1,
            source_pin=self.config["health_snapshot_pin"], expires_at=int(time.time()) + 60,
            members=tuple(health_capture.ApprovedTable(
                asset_id=n, name=f"orders{n}", qualified_name=f"app.orders{n}",
            ) for n in range(100, 166)),
        )

    def test_online_projection_is_consistent_across_batches(self):
        approval = self._approval()
        project = health_capture.project_tables
        sizes = []

        def concurrent_write(conn, batch, rules):
            rows = project(conn, batch, rules)
            if rules:
                sizes.append(len(batch))
                if len(sizes) == 1:
                    self.writer.execute("""
                        SET LOCAL lock_timeout = 500;
                        UPDATE p_asset_table SET owner_name = 'owner', table_desc = 'description'
                        WHERE asset_id IN (164, 165);
                    """)
                    self.writer.commit()
            return rows

        def capture():
            return health_capture.capture_table_facts(
                self.config, approval, is_current=lambda _: True, audit=lambda _: True,
                portal_load=healthy_portal(), budget=CaptureBudget(),
            )

        with patch.object(health_capture, "project_tables", concurrent_write), patch(
            "backend.app.db.health_capture_postgres.connect", wraps=connect,
        ) as opened:
            result = capture()
        self.assertEqual(opened.call_count, 2)
        self.assertEqual([64, 2], sizes)
        self.assertEqual(66, result.checked)
        self.assertEqual(((164, ("MISSING_OWNER",)), (165, ("MISSING_DESCRIPTION",))), result.findings)
        self.assertEqual((), capture().findings)
        self.writer.execute("UPDATE p_asset_table SET table_name = 'Orders164' WHERE asset_id = 164")
        self.writer.commit()
        with self.assertRaisesRegex(CaptureUnavailable, "SCOPE_CHANGED"):
            capture()

    def test_mixed_key_sizes_preserve_bigint_findings(self):
        approval = self._approval()
        last = health_capture.ApprovedTable(asset_id=2**63 - 1, name="large", qualified_name="app.large")
        self.writer.execute(
            "INSERT INTO p_asset_table(asset_id, table_name, qualified_name, table_desc) VALUES (%s,%s,%s,'desc')",
            (last.asset_id, last.name, last.qualified_name),
        )
        self.writer.commit()
        approval = approval.model_copy(update={"members": (approval.members[0], last)})
        result = health_capture.capture_table_facts(
            self.config, approval, is_current=lambda _: True, audit=lambda _: True,
            portal_load=healthy_portal(), budget=CaptureBudget(),
        )
        self.assertEqual(((last.asset_id, ("MISSING_OWNER",)),), result.findings)

    def test_revoke_during_audit_discards_capture(self):
        approval = self._approval()

        def revoke(_):
            self.writer.execute("DELETE FROM p_role_permission WHERE role_code = 'reader'")
            self.writer.commit()
            return True

        with self.assertRaisesRegex(CaptureUnavailable, "DENIED"):
            health_capture.capture_table_facts(
                self.config, approval, is_current=lambda _: True, audit=revoke,
                portal_load=healthy_portal(), budget=CaptureBudget(),
            )

    def test_one_view_across_writes_and_fresh_authorization(self):
        assets = select(asset_table.c.table_desc).order_by(asset_table.c.asset_id).limit(2)
        role = select(rbac_role.c.enabled).where(rbac_role.c.role_code == "reader")
        with postgres_source(self.config, CaptureBudget()) as factory, factory() as snapshot:
            self.assertEqual(snapshot.exec_driver_sql("SHOW transaction_read_only").scalar_one(), "on")
            self.assertEqual(snapshot.exec_driver_sql("SHOW transaction_isolation").scalar_one(), "repeatable read")
            self.assertEqual(snapshot.execute(assets).scalars().all(), ["first"])
            self.writer.execute("""
                SET LOCAL lock_timeout = 500;
                UPDATE p_asset_table SET table_desc = 'changed' WHERE asset_id = 1;
                INSERT INTO p_asset_table(asset_id, table_name, table_desc) VALUES (2, 'sales', 'added');
                UPDATE p_role SET enabled = 'N' WHERE role_code = 'reader';
            """)
            self.writer.commit()
            self.assertEqual(snapshot.execute(assets).scalars().all(), ["first"])
            self.assertEqual(snapshot.execute(role).scalar_one(), "Y")
            with factory() as current:
                self.assertEqual(current.execute(role).scalar_one(), "N")
                self.assertEqual(current.execute(assets).scalars().all(), ["changed", "added"])
        self.assertTrue(snapshot.closed)

    def test_writer_ddl_and_replaced_relations_denied(self):
        self.writer.execute("LOCK TABLE p_asset_table IN ACCESS EXCLUSIVE MODE")
        with self.assertRaises(CaptureUnavailable):
            with _view(self.config, CaptureBudget()):
                self.fail("must not wait for DDL or read a partial schema")
        self.writer.rollback()
        self.writer.execute("TRUNCATE p_asset_table")
        self.writer.commit()
        self.assertNotEqual(self.config["health_snapshot_pin"], postgres_health_pin(self.config))
        with self.assertRaisesRegex(CaptureUnavailable, "IDENTITY_CHANGED"):
            with _view(self.config, CaptureBudget()):
                self.fail("unexpected view after physical replacement")

    def test_db_access_read_only_timeout_and_release(self):
        for sql in ("DELETE FROM p_asset_table WHERE false", "SELECT 1 FROM p_admin_user LIMIT 1",
                    "SELECT pg_sleep(3)"):
            with self.subTest(sql=sql), self.assertRaises(CaptureUnavailable):
                with _view(dict(self.config, statement_timeout_ms=250), CaptureBudget()) as snapshot:
                    snapshot.exec_driver_sql(sql)
            self.assertTrue(snapshot.closed)
            self.writer.execute("LOCK TABLE p_asset_table IN ACCESS EXCLUSIVE MODE NOWAIT")
            self.writer.rollback()

    def test_cancel_and_lost_transaction_never_restart_on_new_data(self):
        budget = CaptureBudget()
        with self.assertRaisesRegex(CaptureUnavailable, "CAPTURE_CANCELLED"):
            with _view(self.config, budget) as snapshot:
                budget.cancelled.set()
                snapshot.execute(select(asset_table.c.asset_id))
        self.assertTrue(snapshot.closed)
        with self.assertRaisesRegex(CaptureUnavailable, "VIEW_LOST"):
            with _view(self.config, CaptureBudget()) as snapshot:
                snapshot.rollback()
                snapshot.execute(select(asset_table.c.asset_id))
        self.assertTrue(snapshot.closed)

    def test_lost_session_and_closed_capture_cannot_reconnect(self):
        with postgres_source(self.config, CaptureBudget()) as factory:
            with self.assertRaisesRegex(CaptureUnavailable, "VIEW_LOST"):
                with factory() as conn:
                    conn.invalidate()
            with self.assertRaisesRegex(CaptureUnavailable, "VIEW_LOST"):
                with factory():
                    self.fail("unexpected connection replacement")
        with postgres_source(self.config, CaptureBudget()) as factory:
            with factory() as reader:
                self.assertEqual(reader.exec_driver_sql("SELECT 1").scalar_one(), 1)
        with self.assertRaisesRegex(CaptureUnavailable, "VIEW_LOST"):
            with factory():
                self.fail("unexpected connection after capture ended")

    def test_role_loses_projected_relation(self):
        with postgres_source(self.config, CaptureBudget()) as factory:
            with factory() as reader:
                self.assertEqual(reader.exec_driver_sql("SELECT 1").scalar_one(), 1)
            self.writer.execute(f"REVOKE SELECT ON p_permission FROM {self.role}")
            self.writer.commit()
            with self.assertRaises(CaptureUnavailable):
                with factory():
                    self.fail("capture requires all approved relation grants")
