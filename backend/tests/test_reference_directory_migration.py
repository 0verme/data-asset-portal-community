"""Verify additive, resumable installation of the source directory and its lookup keys."""

from contextlib import closing
from pathlib import Path
import sqlite3
import unittest

from backend.app.db.reference_directory import TABLES, source
from backend.app.db.sqlite_adapter import connect
from backend.app.db.tables import lineage_edge
from backend.app.migrations.dws_revisions import DwsMigrationError, RevisionState
from backend.app.migrations.dws_runner import apply_revisions, inspect_revision
from backend.app.migrations.schema import baseline_schema, verify_schema
from backend.tests.dws_fake_database import FakeDwsDatabase
from backend.tests.test_field_mapping_filter_index_migration import _prepare_database, _run_apply, _temporary_directory


PREVIOUS, PAIR, TABLES_REV, PAGE = "0036_lineage_clock", "0037_lineage_pair", "0038_ref_directory", "0039_ref_source_page"
LOOKUPS = (
    (lineage_edge, "idx_p_lineage_edge_pair", ("snapshot_id", "source_node_id", "target_node_id")),
    (source, "idx_ref_source_page", ("scope_key", "position_no")),
)


class ReferenceDirectoryMigrationTests(unittest.TestCase):
    def test_baselines_declare_the_same_identifiers_and_order(self):
        for kind in ("sqlite", "postgresql", "mysql", "dws"):
            with self.subTest(kind=kind):
                schema = baseline_schema(kind)
                for table in TABLES:
                    actual = schema.tables[table.name]
                    self.assertEqual(list(table.c.keys()), list(actual.columns))
                    self.assertEqual(tuple(table.primary_key.columns.keys()), tuple(actual.primary_key))
                for table, name, columns in LOOKUPS:
                    index = schema.tables[table.name].indexes[name]
                    self.assertEqual(columns, index.columns)
                    self.assertFalse(index.unique)
                    runtime = next(i for i in table.indexes if i.name == name)
                    self.assertEqual(columns, tuple(runtime.columns.keys()))
                    self.assertFalse(runtime.unique)

    def test_mysql_upgrade_does_not_inherit_changed_database_defaults(self):
        from sqlalchemy.dialects.mysql import dialect
        from sqlalchemy.schema import CreateTable

        for table in TABLES:
            with self.subTest(table=table.name):
                ddl = str(CreateTable(table).compile(dialect=dialect()))
                self.assertIn("ENGINE=InnoDB", ddl)
                self.assertIn("CHARSET=utf8mb4", ddl)
                self.assertIn("COLLATE utf8mb4_0900_ai_ci", ddl.replace("COLLATE=", "COLLATE "))

    def test_mysql_preserves_indexed_keys_across_historical_digest_collations(self):
        from sqlalchemy.dialects import mysql, postgresql, sqlite
        from backend.app.db.reference_directory import inventory

        query = inventory(verify=True)
        sql = str(query.compile(dialect=mysql.dialect()))
        self.assertIn("CHARACTER SET ascii", sql)
        self.assertNotIn("AS BINARY", sql)
        for dialect in (sqlite.dialect(), postgresql.dialect()):
            self.assertNotIn("CHARACTER SET", str(query.compile(dialect=dialect)))

    def test_sqlite_pair_lookup_honors_column_collations_not_expression_collations(self):
        with _temporary_directory("reference-edge-") as folder:
            path, config, profile = _prepare_database(Path(folder))
            with closing(sqlite3.connect(path)) as db:
                table = lineage_edge.name
                ddl, = db.execute("SELECT sql FROM sqlite_master WHERE name=?", (table,)).fetchone()
                indexes = db.execute(
                    "SELECT sql FROM sqlite_master WHERE tbl_name=? AND type='index' AND sql IS NOT NULL", (table,),
                ).fetchall()
                db.execute(f"DROP TABLE {table}")
                db.execute(ddl.replace("target_node_id TEXT", "target_node_id TEXT COLLATE NOCASE")
                           .replace("source_node_id TEXT", "source_node_id TEXT CHECK(length(source_node_id COLLATE RTRIM)>0)"))
                for sql, in indexes:
                    if LOOKUPS[0][1] not in sql:
                        db.execute(sql)
                db.execute("CREATE INDEX wrong_pair ON p_lineage_edge(snapshot_id,source_node_id,target_node_id COLLATE BINARY)")
                db.execute("UPDATE alembic_version SET version_num=?", (PREVIOUS,))
                db.commit()
            result = _run_apply(config)
            self.assertEqual(0, result.returncode, result.stderr)
            with closing(connect(profile)) as db:
                verify_schema(db, profile, "sqlite")
                collations = [r[4] for r in db.execute("PRAGMA dwp.index_xinfo(idx_p_lineage_edge_pair)") if r[5]]
                self.assertEqual(["BINARY", "BINARY", "NOCASE"], collations)

    def test_partial_sqlite_upgrade_conflict_and_covering_prefix(self):
        with _temporary_directory("reference-directory-") as folder:
            path, config, profile = _prepare_database(Path(folder))
            with closing(sqlite3.connect(path)) as db:
                db.execute("UPDATE alembic_version SET version_num = ?", (PREVIOUS,))
                db.execute("DROP TABLE p_ref_directory")
                db.execute("DROP TABLE p_ref_pair")
                for table, name, columns in LOOKUPS:
                    db.execute(f"DROP INDEX {name}")
                    suffix = "edge_id" if table is lineage_edge else "candidate_key"
                    prefix = ", ".join(columns)
                    db.execute(f"CREATE INDEX local_{name} ON {table.name} ({prefix}, {suffix})")
                db.execute("CREATE INDEX idx_p_lineage_edge_pair ON p_lineage_edge (target_node_id)")
                db.commit()
                attempted = _run_apply(config)
                self.assertNotEqual(0, attempted.returncode)
                self.assertIn("Conflicting definition", attempted.stderr)
                self.assertEqual((PREVIOUS,), db.execute("SELECT version_num FROM alembic_version").fetchone())
                db.execute("DROP INDEX idx_p_lineage_edge_pair")
                db.commit()
                for _ in range(2):
                    result = _run_apply(config)
                    self.assertEqual(0, result.returncode, result.stderr)
                    self.assertEqual((PAGE,), db.execute("SELECT version_num FROM alembic_version").fetchone())
                    for table, name, _ in LOOKUPS:
                        indexes = [r[1] for r in db.execute(f"PRAGMA index_list({table.name})")]
                        self.assertIn("local_" + name, indexes)
                        self.assertNotIn(name, indexes)
            with closing(connect(profile)) as db:
                verify_schema(db, profile, "sqlite")

    def test_dws_incompatible_collation_cannot_supply_a_lookup_prefix(self):
        from backend.app.migrations.schema import _reflection_metadata_queries

        config = {"type": "gaussdb", "schema": "dap"}
        sql = next(q.sql for q in _reflection_metadata_queries(config) if q.name == "indexes reflection")
        self.assertIn("'p_ref_source'", sql)
        self.assertIn("'p_lineage_edge'", sql)
        for ordinal in range(3):
            self.assertIn(f"ix.indcollation[{ordinal}]", sql)
        self.assertNotIn("ix.indcollation[3]", sql)
        for (table, name, _), revision in zip(LOOKUPS, (PAIR, PAGE), strict=True):
            with self.subTest(index=name):
                db = FakeDwsDatabase().seed_from_baseline()
                db.table(table.name).indexes[name].usable = False
                self.assertIs(RevisionState.CONFLICT, inspect_revision(db, config, revision).state)

    def test_dws_adoption_missing_tables_and_retry_after_page_conflict(self):
        config = {"type": "gaussdb", "schema": "dap"}
        db = FakeDwsDatabase().seed_from_baseline()
        apply_revisions(db, config, "0001_baseline", PREVIOUS)
        db.remove_index("p_lineage_edge", "idx_p_lineage_edge_pair")
        db.add_index("p_lineage_edge", "local_edge", (*LOOKUPS[0][2], "edge_id"))
        db.remove_table("p_ref_pair")
        db.remove_table("p_ref_directory")
        db.remove_index("p_ref_source", "idx_ref_source_page")
        db.add_index("p_ref_source", "idx_ref_source_page", ("position_no", "scope_key"))
        self.assertIs(RevisionState.APPLIED, inspect_revision(db, config, PAIR).state)
        with self.assertRaises(DwsMigrationError):
            apply_revisions(db, config, PREVIOUS, PAGE)
        self.assertEqual(TABLES_REV, db.ledger)
        self.assertIs(RevisionState.CONFLICT, inspect_revision(db, config, PAGE).state)
        db.remove_index("p_ref_source", "idx_ref_source_page")
        self.assertEqual(["apply"], [v.action for v in apply_revisions(db, config, TABLES_REV, PAGE)])
        self.assertFalse(apply_revisions(db, config, PAGE, PAGE))
        self.assertIs(RevisionState.APPLIED, inspect_revision(db, config, PAGE).state)
