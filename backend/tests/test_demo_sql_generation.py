from __future__ import annotations

import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PROJECT_ROOT = ROOT.parent
DEMO_ROOT = PROJECT_ROOT / "demo"
DATASET_ROOT = DEMO_ROOT / "datasets"
GENERATOR = DEMO_ROOT / "generate_demo_sql.py"
POSTGRES_SEED = DEMO_ROOT / "seed_postgres.py"
MANIFEST_PATH = DEMO_ROOT / "manifest.json"


class DemoSqlManifestCoverageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
        cls.dataset_entries = [Path(entry) for entry in cls.manifest["datasets"]]
        cls.dataset_names = [entry.stem for entry in cls.dataset_entries]

    def test_manifest_entries_are_unique_valid_and_present(self):
        self.assertEqual(6, self.manifest["version"])
        self.assertTrue(self.manifest["theme"].strip())
        self.assertTrue(self.dataset_entries)
        self.assertEqual(len(self.dataset_names), len(set(self.dataset_names)))

        for relative in self.dataset_entries:
            self.assertFalse(relative.is_absolute(), relative)
            self.assertEqual(Path("datasets"), relative.parent, relative)
            self.assertEqual(".json", relative.suffix, relative)
            source = (DEMO_ROOT / relative).resolve()
            self.assertTrue(DATASET_ROOT.resolve() in source.parents, relative)
            self.assertTrue(source.is_file(), f"missing manifest dataset: {relative}")

    def test_every_dataset_source_is_listed_in_manifest(self):
        manifest_paths = {entry.as_posix() for entry in self.dataset_entries}
        source_paths = {
            path.relative_to(DEMO_ROOT).as_posix()
            for path in DATASET_ROOT.glob("*.json")
        }

        self.assertEqual(source_paths, manifest_paths)

    def test_generator_covers_manifest_and_preserves_include_order(self):
        with tempfile.TemporaryDirectory(prefix="demo-sql-manifest-") as directory:
            output = Path(directory)
            result = subprocess.run(
                [sys.executable, str(GENERATOR), "--output", str(output)],
                cwd=PROJECT_ROOT,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(0, result.returncode, result.stderr)

            expected_files = {f"{name}.sql" for name in self.dataset_names}
            expected_files.add("all-datasets.sql")
            actual_files = {path.name for path in output.glob("*.sql")}
            self.assertEqual(expected_files, actual_files)

            include_lines = [
                line
                for line in (output / "all-datasets.sql").read_text(encoding="utf-8").splitlines()
                if line.startswith("\\i ")
            ]
            expected_includes = [f"\\i {name}.sql" for name in self.dataset_names]
            self.assertEqual(expected_includes, include_lines)

    def test_dataset_sql_preserves_nested_contracts_and_sparse_indicator_sources(self):
        from demo.generate_demo_sql import build_dataset_sql

        with sqlite3.connect(":memory:") as db:
            db.execute("ATTACH ':memory:' AS public")
            for name, key in (("api_assets", "params"), ("indicators", "additionalSources")):
                rows = json.loads((DATASET_ROOT / f"{name}.json").read_text())
                sql = build_dataset_sql(name, rows).replace("TRUNCATE TABLE", "DELETE FROM")
                db.executescript(sql)
                actual = db.execute(f'SELECT code, "{key}" FROM public.{name}').fetchall()
                self.assertEqual({r["code"]: r.get(key) for r in rows},
                                 {code: json.loads(value) if value else None for code, value in actual})

    def test_raw_catalog_sql_replays_over_previous_dataset_shapes(self):
        from demo.generate_demo_sql import build_dataset_sql

        old_columns = {
            "assets": {"id", "layer", "domain", "table", "name", "desc"},
            "push_systems": {"id", "code", "name", "department", "protocol", "status"},
            "manual_code_bindings": {"tableCode", "qualifiedName", "grain", "cycle", "purpose"},
            "mappings": {"id", "dataSourceId", "upstreamSystemId", "sourceTable", "sourceTableName",
                         "targetLayer", "targetTable", "loadMode", "fields"},
        }
        with sqlite3.connect(":memory:") as db:
            db.execute("ATTACH ':memory:' AS public")
            for name, columns in old_columns.items():
                rows = json.loads((DATASET_ROOT / f"{name}.json").read_text())
                self.assertEqual(set().union(*(row.keys() for row in rows)), columns)
                legacy = {
                    "assets": rows[:32], "manual_code_bindings": rows[:2], "mappings": rows[:8],
                }.get(name, rows)
                for version in (legacy, rows):
                    db.executescript(build_dataset_sql(name, version).replace("TRUNCATE TABLE", "DELETE FROM"))
                    self.assertEqual(db.execute(f"SELECT count(*) FROM public.{name}").fetchone(), (len(version),))

    def test_database_seed_repairs_legacy_demo_auth_for_each_supported_sql_dialect(self):
        for dialect in ("postgres", "dws"):
            with self.subTest(dialect=dialect):
                result = subprocess.run(
                    [
                        sys.executable,
                        str(POSTGRES_SEED),
                        "--dialect",
                        dialect,
                        "--schema",
                        "demo_target",
                    ],
                    cwd=PROJECT_ROOT,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    check=False,
                )
                self.assertEqual(0, result.returncode, result.stderr)
                self.assertIn(
                    "UPDATE demo_target.p_push_system SET auth_type = '密钥认证'",
                    result.stdout,
                )
                self.assertIn("auth_type = '演示占位配置'", result.stdout)
                self.assertIn("AND created_by = 'demo';", result.stdout)
                self.assertNotIn("dwp.", result.stdout)
                self.assertIn("ON CONFLICT (category_code) DO NOTHING", result.stdout)
                self.assertIn("ON CONFLICT (category_code,item_code) DO NOTHING", result.stdout)


if __name__ == "__main__":
    unittest.main()
