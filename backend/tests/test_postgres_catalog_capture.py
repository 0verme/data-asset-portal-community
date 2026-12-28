"""PostgreSQL catalog capture on an explicitly configured disposable test database."""
from __future__ import annotations

import json
import os
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

from backend.app.application import Identity
from backend.app.authorization.core import AuthorizationService
from backend.app.authorization.persistence import seed_rbac_for_profile
from backend.app.authorization.repository import DatabaseAuthorizationRepository
from backend.app.db.catalog_capture import (
    CatalogCaptureLimit, CatalogCaptureTimeout, CatalogCaptureUnsupported,
    catalog_read_transaction, inspect_postgres_pin,
)
from backend.app.db.facade import (
    active_transaction_connection, clear_engine_cache, connect_with_profile, get_db_profile,
)
from backend.app.db.postgres_adapter import connect
from backend.app.fastapi.snapshot_listener import create_snapshot_app
from backend.app.migrations.schema import render_baseline_for_profile
from backend.app.services.assets_service import AssetsService
from backend.app.services.catalog_snapshot_service import CatalogSnapshotService, SnapshotError


class CaptureConfigurationTests(unittest.TestCase):
    def test_unpinned_or_indirect_and_typed_rejected_before_connecting(self):
        config = dict(type="postgres", host="db", catalog_snapshot_pin="a" * 64)
        with patch("backend.app.db.catalog_capture.database_transaction") as txn:
            for overrides in ({"catalog_snapshot_pin": ""}, {"host": "db,replica"}, {"dsn": "service=test"}):
                with self.subTest(overrides=overrides), self.assertRaises(CatalogCaptureUnsupported):
                    with catalog_read_transaction("test", config=config | overrides, timeout_seconds=1):
                        self.fail("unexpected capture")
            with patch("backend.app.fastapi.snapshot_listener.resolve_db_profile_name", return_value="test"), \
                    patch("backend.app.fastapi.snapshot_listener.get_db_profile", return_value=config), \
                    self.assertRaisesRegex(SnapshotError, "CAPTURE_UNSUPPORTED"):
                create_snapshot_app(catalog_id="demo", workload_id="builder", fingerprint=bytes(32),
                                    projection="workload", page_size=1, ttl_seconds=1, typed_policy="unused")
            txn.assert_not_called()


@unittest.skipUnless(os.getenv("TEST_DATABASE_PROFILE") and Path(os.getenv("TEST_DATABASE_CONFIG_PATH", "")).is_file(),
                     "dedicated PostgreSQL test profile required")
class PostgresCatalogCaptureTests(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, {
            "ASSET_DB_CONFIG_PATH": os.environ["TEST_DATABASE_CONFIG_PATH"],
            "ASSET_DB_PROFILE": os.environ["TEST_DATABASE_PROFILE"],
        })
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("ASSET_DB_PASSWORD", None)
        os.environ.pop("ASSET_AUTH_DB_PROFILE", None)
        self.profile = os.environ["ASSET_DB_PROFILE"]
        self.config = get_db_profile(self.profile)
        self.assertEqual(self.config["type"], "postgres")
        self.assertFalse(self.config.get("dsn"))
        schema = "capture_" + uuid.uuid4().hex
        self.config.update(schema=schema, pool_size=1, max_overflow=0, pool_timeout=1)
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name) / "profile.json"
        os.environ["ASSET_DB_CONFIG_PATH"] = str(self.path)
        self._save()
        clear_engine_cache()
        self.addCleanup(clear_engine_cache)
        self.writer = connect(self.config)
        self.addCleanup(self.writer.close)
        self.writer.execute(f"CREATE SCHEMA {schema}")
        self.writer.execute(render_baseline_for_profile(self.config, "postgresql"))
        self.writer.commit()
        self.addCleanup(self._drop_fixture, schema)
        self._save(catalog_snapshot_pin=inspect_postgres_pin(self.profile))
        seed_rbac_for_profile(self.profile)
        self.writer.execute("""
            INSERT INTO p_admin_user(id, username, password_hash, status, role)
            VALUES (1, 'builder', 'not-a-login', 'ACTIVE', 'maintainer');
            INSERT INTO p_asset_table(asset_id, table_name, table_desc) VALUES (1, 'orders', '订单');
            INSERT INTO p_asset_field(field_id, asset_id, field_name, field_desc)
            VALUES (1, 1, 'amount', '折后金额');
        """)
        self.writer.commit()
        self.assets = AssetsService()

    def _save(self, **updates):
        self.config.update(updates)
        self.path.write_text(json.dumps({"profiles": {self.profile: self.config}}))

    def _drop_fixture(self, schema):
        self.writer.rollback()
        self.writer.execute(f"DROP SCHEMA {schema} CASCADE")
        self.writer.commit()

    def _read(self, limit=4096):
        return self.assets.capture_catalog_rows(max_documents=10, max_text_length=100,
                                                max_bytes=limit, timeout_seconds=5)

    def _lease(self):
        self.service = CatalogSnapshotService(
            self.assets, AuthorizationService(DatabaseAuthorizationRepository()), catalog_id="demo",
        )
        issuer = Identity("", "builder")
        lease = self.service.issue(issuer=issuer, identity=issuer, workload_id="builder", page_size=1)
        return dict(snapshot_id=lease.binding["snapshotId"], workload_id="builder", proof=lease.proof,
                    catalog_id="demo", scope_id=lease.binding["scopeId"])

    def test_only_one_view_even_if_a_writer_commits_between_table_and_field(self):
        fetch = self.assets._fetch_rows

        def concurrent_update(statement):
            rows = fetch(statement)
            if rows and "table_name" in rows[0]:
                self.writer.execute("""
                    UPDATE p_asset_table SET table_desc = '新订单';
                    UPDATE p_asset_field SET field_desc = '新金额';
                    INSERT INTO p_asset_field(field_id, asset_id, field_name) VALUES (2, 1, 'unit');
                """)
                self.writer.commit()
            return rows

        with patch.object(self.assets, "_fetch_rows", concurrent_update):
            tables, fields = self._read()
        self.assertEqual(("订单", "折后金额", 1), (tables[0]["table_desc"], fields[0]["field_desc"], len(fields)))
        tables, fields = self._read()
        self.assertEqual(("新订单", "新金额", 2), (tables[0]["table_desc"], fields[0]["field_desc"], len(fields)))
        with self.assertRaises(CatalogCaptureLimit):
            self._read(limit=12)

    def test_read_only_deadline_and_connection_reuse(self):
        import psycopg

        with self.assertRaises(psycopg.errors.ReadOnlySqlTransaction):
            with catalog_read_transaction(self.profile, timeout_seconds=2):
                conn = active_transaction_connection(self.profile)
                self.assertEqual("repeatable read", conn.execute("SHOW transaction_isolation").fetchone()[0])
                conn.execute("DELETE FROM p_asset_table WHERE false")
        with self.assertRaises(CatalogCaptureTimeout):
            with catalog_read_transaction(self.profile, timeout_seconds=0.2):
                active_transaction_connection(self.profile).execute("SELECT pg_sleep(4)")
        connection = connect_with_profile(self.profile)
        try:
            self.assertEqual("off", connection.execute("SHOW transaction_read_only").fetchone()[0])
            self.assertEqual(connection.execute("SHOW statement_timeout").fetchone(),
                             self.writer.execute("SHOW statement_timeout").fetchone())
        finally:
            connection.close()

    def test_listener_refuses_wrong_instance_and_typed_policy(self):
        options = dict(catalog_id="demo", workload_id="builder", fingerprint=bytes(32),
                       projection="workload", page_size=1, ttl_seconds=10)
        create_snapshot_app(**options)
        with self.assertRaisesRegex(SnapshotError, "CAPTURE_UNSUPPORTED"):
            create_snapshot_app(**options, typed_policy="unused")
        self._save(catalog_snapshot_pin="0" * 64)
        with self.assertRaisesRegex(SnapshotError, "CAPTURE_UNSUPPORTED"):
            create_snapshot_app(**options)

    def test_held_pages_and_confirmations_require_live_table_and_field(self):
        for table in ("p_asset_field", "p_asset_table"):
            for confirm in (False, True):
                with self.subTest(table=table, confirm=confirm):
                    credentials = self._lease()
                    cursor = self.service.read_page(**credentials)["nextCursor"]
                    if confirm:
                        self.assertTrue(self.service.read_page(**credentials, cursor=cursor)["final"])
                    self.writer.execute(f"UPDATE {table} SET is_deleted='Y'")
                    self.writer.commit()
                    with self.assertRaisesRegex(SnapshotError, "SNAPSHOT_EXPIRED"):
                        if confirm:
                            self.service.confirm_manifest(**credentials)
                        else:
                            self.service.read_page(**credentials, cursor=cursor)
                    self.writer.execute(f"UPDATE {table} SET is_deleted='N'")
                    self.writer.commit()
                    with self.assertRaisesRegex(SnapshotError, "SNAPSHOT_EXPIRED"):
                        self.service.confirm_manifest(**credentials)
        credentials = self._lease()
        self.writer.execute("""
            UPDATE p_asset_table SET table_desc='updated';
            INSERT INTO p_asset_field(field_id,asset_id,field_name) VALUES (2,1,'additional');
        """)
        self.writer.commit()
        self.assertEqual(2, self.service.confirm_manifest(**credentials)["documentCount"])
        fresh = self._lease()
        self.assertEqual(3, self.service.confirm_manifest(**fresh)["documentCount"])

    def test_revocation_and_physical_replacement_invalidate_held_leases(self):
        credentials = self._lease()
        self.assertFalse(self.service.read_page(**credentials)["final"])
        self.writer.execute("UPDATE p_admin_user SET status='disabled'")
        self.writer.commit()
        with self.assertRaises(SnapshotError):
            self.service.confirm_manifest(**credentials)
        self.writer.execute("UPDATE p_admin_user SET status='ACTIVE'")
        self.writer.commit()
        with self.assertRaises(SnapshotError):
            self.service.read_page(**credentials)
        credentials = self._lease()
        self.writer.execute("""
            CREATE TABLE replacement (LIKE p_asset_field INCLUDING ALL);
            INSERT INTO replacement SELECT * FROM p_asset_field;
            ALTER TABLE p_asset_field RENAME TO previous;
            ALTER TABLE replacement RENAME TO p_asset_field;
        """)
        self.writer.commit()
        with self.assertRaises(CatalogCaptureUnsupported):
            self._read()
        with self.assertRaises(SnapshotError):
            self.service.read_page(**credentials)
        self.assertNotEqual(self.config["catalog_snapshot_pin"], inspect_postgres_pin(self.profile))
