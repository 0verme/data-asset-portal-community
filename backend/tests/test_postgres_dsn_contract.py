import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

import psycopg
from psycopg.conninfo import conninfo_to_dict, make_conninfo
import yaml

from backend.app import settings
from backend.app.db import facade, postgres_adapter


class PostgresDsnContractTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "config.yaml"
        self.env = patch.dict(os.environ, {"ASSET_DB_CONFIG_PATH": str(self.path),
                                           "ASSET_DB_PASSWORD": ""})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.addCleanup(settings.clear_process_db_timeout_overrides)
        self.addCleanup(facade.clear_engine_cache)

    def profile(self, **fields):
        profile = dict(type="postgres", schema="public", password="unused-yaml",
                       connect_timeout=8, statement_timeout_ms=9000)
        profile.update(fields)
        self.path.write_text(yaml.safe_dump({"profiles": {"fixture": profile}}))
        return facade.get_db_profile("fixture")

    def test_psycopg_and_legacy_driver_share_dsn_and_field_precedence(self):
        for version in (3, 2):
            driver = MagicMock()
            driver.extensions.parse_dsn = conninfo_to_dict
            modules = ({"psycopg": None, "psycopg2": driver, "psycopg2.extensions": driver.extensions}
                       if version == 2 else {"psycopg": driver, "psycopg.conninfo": psycopg.conninfo})
            for embedded, secret, worker, expected in [(0, "", False, 8), (2, "fixture-secret", True, 2),
                                                       (20, "fixture-secret", True, 3)]:
                with self.subTest(driver=version, embedded=embedded), patch.dict(sys.modules, modules):
                    settings.clear_process_db_timeout_overrides()
                    if worker:
                        settings.set_process_db_timeout_overrides(connect_timeout=3, socket_timeout=4,
                                                                  statement_timeout_ms=4000)
                    os.environ["ASSET_DB_PASSWORD"] = secret
                    dsn = make_conninfo(dbname="fixture", password="embedded", connect_timeout=embedded)
                    cfg = self.profile(dsn=dsn)
                    facade._connect_postgres(cfg)
                    args, kwargs = driver.connect.call_args
                    self.assertEqual(args, (dsn,))
                    self.assertEqual(kwargs.get("password"), secret or None)
                    self.assertEqual(kwargs["connect_timeout"], expected)
                    self.assertEqual(kwargs["options"], "-c search_path=public -c statement_timeout="
                                     + ("4000" if worker else "9000"))
            with patch.dict(sys.modules, modules):
                cfg = self.profile(user="fixture", database="fixture")
                postgres_adapter.connect(cfg)
                args, kwargs = driver.connect.call_args
                self.assertFalse(args)
                self.assertEqual(kwargs["password"], "fixture-secret")
                self.assertEqual(kwargs["connect_timeout"], 3)

    def test_malformed_conninfo_reports_only_a_safe_error(self):
        config = self.profile(dsn="unknown_fixture_argument=private-marker")
        with self.assertRaisesRegex(ValueError, "^Invalid PostgreSQL DSN or connect_timeout$"):
            postgres_adapter.connect(config)

    def test_driver_diagnostic_cannot_echo_dsn_credentials(self):
        cfg = self.profile(dsn=make_conninfo(password="synthetic-marker"))
        with patch.object(psycopg, "connect", side_effect=psycopg.OperationalError("synthetic-marker")):
            with self.assertRaisesRegex(RuntimeError, "^PostgreSQL DSN connection failed$"):
                postgres_adapter.connect(cfg)

    @unittest.skipUnless(os.getenv("TEST_DATABASE_PROFILE") and os.getenv("TEST_DATABASE_CONFIG_PATH"),
                         "dedicated PostgreSQL integration profile required")
    def test_real_engine_and_dbapi_authenticate_and_apply_timeouts(self):
        with patch.dict(os.environ, {"ASSET_DB_CONFIG_PATH": os.environ["TEST_DATABASE_CONFIG_PATH"]}):
            dedicated = facade.get_db_profile(os.environ["TEST_DATABASE_PROFILE"])
        self.assertEqual(dedicated["type"], "postgres")
        conninfo = dict(host=dedicated["host"], port=dedicated["port"], user=dedicated["user"],
                        dbname=dedicated["database"], password="discarded-fixture", connect_timeout=40,
                        options="-c statement_timeout=0")
        os.environ["ASSET_DB_PASSWORD"] = dedicated["password"]
        settings.set_process_db_timeout_overrides(connect_timeout=3, socket_timeout=4, statement_timeout_ms=4000)
        cfg = self.profile(dsn=make_conninfo(**conninfo))
        query = "SELECT current_setting('search_path'), setting FROM pg_settings WHERE name='statement_timeout'"
        with facade.get_engine("fixture").connect() as conn:
            self.assertEqual(tuple(conn.exec_driver_sql(query).one()), ("public", "4000"))
            self.assertEqual(conn.connection.driver_connection.info.get_parameters()["connect_timeout"], "3")
        with facade._connect_postgres(cfg) as conn:
            self.assertEqual(conn.execute(query).fetchone(), ("public", "4000"))
            self.assertEqual(conn.info.get_parameters()["connect_timeout"], "3")
