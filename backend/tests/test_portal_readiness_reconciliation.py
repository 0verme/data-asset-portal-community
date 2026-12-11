"""Regression tests for #671: readiness excludedDisabledCount reconciliation."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend.app.db.facade import clear_engine_cache, connect_with_profile
from backend.app.migrations.schema import initialize
from backend.app.services.portal_service import portal_service
from demo.seed_sqlite import seed


class PortalReadinessReconciliationTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory(prefix="dap-readiness-reconcile-")
        self.addCleanup(self.temp_dir.cleanup)
        self.database = Path(self.temp_dir.name) / "community.sqlite"
        self.config_path = Path(self.temp_dir.name) / "database.yaml"
        self.config_path.write_text(
            "profiles:\n"
            "  readiness_test:\n"
            "    type: sqlite\n"
            f"    database: '{self.database.as_posix()}'\n",
            encoding="utf-8",
        )
        self.env = patch.dict(
            os.environ,
            {
                "ASSET_DB_CONFIG_PATH": str(self.config_path),
                "ASSET_DB_PROFILE": "readiness_test",
                "APP_ENV": "production",
                "APP_SECRET_KEY": os.urandom(24).hex(),
            },
            clear=False,
        )
        self.env.start()
        self.addCleanup(self.env.stop)
        self.addCleanup(clear_engine_cache)
        connection = connect_with_profile("readiness_test")
        try:
            initialize(connection, {"type": "sqlite", "database": str(self.database)}, "sqlite")
        finally:
            if connection is not None:
                connection.close()
        seed(self.database)

    def test_readiness_exposes_excluded_disabled_count_for_reconciliation(self):
        readiness = {item["moduleId"]: item for item in portal_service.get_readiness()}

        # Demo seed has: 8 reports (7 enabled + 1 disabled), 10 APIs (9+1),
        # 11 manual code tables (10+1), 6 push jobs/systems (5+1).
        self.assertEqual(7, readiness["report"]["denominator"])
        self.assertEqual(1, readiness["report"]["excludedDisabledCount"])

        self.assertEqual(9, readiness["apiAsset"]["denominator"])
        self.assertEqual(1, readiness["apiAsset"]["excludedDisabledCount"])

        self.assertEqual(10, readiness["codeTable"]["denominator"])
        self.assertEqual(1, readiness["codeTable"]["excludedDisabledCount"])

        self.assertEqual(5, readiness["push"]["denominator"])
        self.assertEqual(1, readiness["push"]["excludedDisabledCount"])

        # Modules without enabled/disabled filtering report 0 excluded items.
        self.assertEqual(0, readiness["data-warehouse"]["excludedDisabledCount"])
        self.assertEqual(0, readiness["root"]["excludedDisabledCount"])
        self.assertEqual(0, readiness["lineage"]["excludedDisabledCount"])
        self.assertIsNone(readiness["system"]["excludedDisabledCount"])


if __name__ == "__main__":
    unittest.main()
