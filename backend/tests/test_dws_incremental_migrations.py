"""Incremental GaussDB/DWS migration contract tests.

These tests drive the real DWS runner and revision adapters against an
in-memory simulation of the DWS catalog surface.  They cover the legacy
``0001_baseline`` ambiguity (released baselines represent a *prefix* of the
revision chain), adoption of an already-satisfied schema, fail-closed partial
states, ledger advancement ordering and data preservation.

Real GaussDB/DWS 8.1.3 execution is intentionally NOT RUN here; see
``backend/alembic/REAL_DWS_VALIDATION.md``.
"""

from __future__ import annotations

import contextlib
import io
import json
import unittest
from types import SimpleNamespace
from unittest import mock

from backend.app.migrations import dws_revisions, dws_runner
from backend.app.migrations.dws_revisions import (
    DwsMigrationError,
    RevisionState,
    get_adapter,
)
from backend.app.migrations.dws_runner import (
    apply_revisions,
    inspect_revision,
    plan_revisions,
    repository_head,
    revision_chain,
)
from backend.app.migrations.schema import (
    baseline_table_statements,
    initialize,
    verify_database,
)
from backend.app.migrations.search_hot_keyword_seed import (
    DEFAULT_SEARCH_HOT_KEYWORD_SEEDS,
    plan_example_upgrade,
)
from backend.tests.dws_fake_database import (
    FakeDwsDatabase,
    OPEN_MODULE_TABLES,
    REVISION_ORDER,
    downgrade_to_prefix,
)

CONFIG = {"type": "gaussdb", "schema": "dap"}


def _seed_platform_option_rows(database: FakeDwsDatabase) -> None:
    apply_revisions(
        database,
        CONFIG,
        "0008_indicator_semantic_contract",
        "0009_upstream_option_contract",
    )


def _seed_required_rows_through_0012(database: FakeDwsDatabase) -> None:
    _seed_platform_option_rows(database)
    database.ledger = "0011_push_job_freq_desc_capacity"
    apply_revisions(
        database,
        CONFIG,
        "0011_push_job_freq_desc_capacity",
        "0012_search_hot_keywords",
    )


def _seed_required_rows_through_0014(database: FakeDwsDatabase) -> None:
    _seed_required_rows_through_0012(database)
    database.ledger = "0013_field_filter_index"
    apply_revisions(
        database,
        CONFIG,
        "0013_field_filter_index",
        "0014_rag_search_config",
    )


def _seed_legacy_business_rows(
    database: FakeDwsDatabase, *, include_upstream: bool = True
) -> None:
    if include_upstream:
        database.table("p_data_source").add_row(
            {
                "source_id": 1,
                "source_code": "MEM",
                "source_name": "Member",
                "source_type": "relational",
                "status_code": "enabled",
                "is_deleted": "N",
            }
        )
        database.table("p_upstream_system").add_row(
            {
                "system_pk": 101,
                "data_source_id": 1,
                "system_id": "up_member",
                "system_abbr": "MEM",
                "system_name": "Member",
                "db_type": "PostgreSQL",
                "host_name": "member.demo.invalid",
                "status_code": "enabled",
                "is_deleted": "N",
            }
        )
        database.table("p_field_mapping_table").add_row(
            {
                "table_pk": 201,
                "data_source_id": 1,
                "upstream_system_id": None,
                "source_table_name": "MEMBER_A",
                "target_layer_code": "DWD",
                "target_table_name": "DWD_MEMBER_A",
                "load_mode": "incr",
                "is_deleted": "N",
            }
        )
    database.table("p_asset_table").add_row(
        {
            "asset_id": 1,
            "table_name": "orders",
            "schema_name": "sales",
            "qualified_name": None,
            "layer_code": "DWD",
            "domain_code": "TRADE",
            "is_deleted": "N",
        }
    )
    database.table("p_asset_field").add_row(
        {"field_id": 11, "asset_id": 1, "field_name": "amount", "is_deleted": "N"}
    )
    database.table("p_indicator_item").add_row(
        {
            "indicator_pk": 1,
            "indicator_id": "SALES_AMT",
            "result_table_name": "orders",
            "result_field_name": "amount",
            "dimension_code": "ord",
            "status_code": "enabled",
            "registrar_name": "migration-test",
            "registered_date": "2026-01-01",
            "is_deleted": "N",
        }
    )
    database.table("p_code_category").add_row(
        {"category_id": 1, "category_code": "UPSTREAM_DB_TYPE", "category_name": "自定义"}
    )
    database.table("p_code_item").add_row(
        {
            "item_id": 1,
            "category_code": "UPSTREAM_DB_TYPE",
            "item_code": "CUSTOM",
            "item_name": "自定义项",
            "item_value": "自定义项",
        }
    )


class DwsAdapterRegistryTests(unittest.TestCase):
    def test_every_alembic_revision_has_a_dws_adapter(self):
        script = dws_runner._script_directory()
        revisions = [
            item.revision
            for item in script.walk_revisions()
            if item.revision != "0001_baseline"
        ]
        missing = [revision for revision in revisions if get_adapter(revision) is None]
        self.assertEqual([], missing)
        self.assertEqual(set(REVISION_ORDER), set(dws_revisions.registered_revisions()))

    def test_push_audit_capacity_only_adopts_compatible_dws_columns(self):
        revision = "0029_push_audit_capacity"
        for table, column in (("p_push_change_log", "before_json"), ("p_push_change_log", "after_json"),
                              ("p_operation_log", "request_params")):
            with self.subTest(table=table, column=column):
                database = FakeDwsDatabase().seed_from_baseline()
                self.assertIs(RevisionState.APPLIED, inspect_revision(database, CONFIG, revision).state)
                database.set_nullable(table, column, False)
                self.assertIs(RevisionState.CONFLICT, inspect_revision(database, CONFIG, revision).state)
                database.remove_column(table, column)
                self.assertIs(RevisionState.CONFLICT, inspect_revision(database, CONFIG, revision).state)

    def test_catalog_capacity_checks_all_five_dws_columns_without_widening(self):
        revision = "0030_catalog_write_capacity"
        for table, column, nullable in (
            ("p_report_asset", "related_tables_json", False),
            ("p_report_asset", "related_indicators_json", False),
            ("p_indicator_item", "caliber_sql", True),
            ("p_indicator_change_log", "before_json", True),
            ("p_indicator_change_log", "after_json", True),
        ):
            with self.subTest(table=table, column=column):
                database = FakeDwsDatabase().seed_from_baseline()
                self.assertIs(RevisionState.APPLIED, inspect_revision(database, CONFIG, revision).state)
                database.set_nullable(table, column, not nullable)
                self.assertIs(RevisionState.CONFLICT, inspect_revision(database, CONFIG, revision).state)
                database.set_nullable(table, column, nullable)
                database.set_default(table, column, "unexpected")
                self.assertIs(RevisionState.CONFLICT, inspect_revision(database, CONFIG, revision).state)
                database.set_default(table, column, None if nullable else "[]")
                database.table(table).columns[column].type_name = "VARCHAR(4000)"
                self.assertIs(RevisionState.CONFLICT, inspect_revision(database, CONFIG, revision).state)
                database.remove_column(table, column)
                self.assertIs(RevisionState.CONFLICT, inspect_revision(database, CONFIG, revision).state)

    def test_unknown_revision_fails_closed(self):
        database = FakeDwsDatabase().seed_from_baseline()
        with self.assertRaises(DwsMigrationError) as error:
            inspect_revision(database, CONFIG, "9999_not_a_revision")
        self.assertIn("no DWS adapter is registered", str(error.exception))

    def test_revision_chain_is_ordered_and_rejects_unknown_start(self):
        head = repository_head()
        chain = revision_chain("0001_baseline", head)
        self.assertEqual(list(REVISION_ORDER), chain)
        self.assertEqual([], revision_chain(head, head))
        with self.assertRaises(DwsMigrationError) as error:
            revision_chain("legacy_unknown", head)
        self.assertIn("not known to this repository", str(error.exception))

    def test_unknown_start_does_not_write_an_empty_ledger(self):
        database = FakeDwsDatabase().seed_from_baseline()
        with self.assertRaises(DwsMigrationError):
            apply_revisions(database, CONFIG, "unknown_revision", repository_head())
        self.assertFalse(database.ledger_table)
        self.assertIsNone(database.ledger)


class DwsBaselineStatementTests(unittest.TestCase):
    def test_baseline_table_statements_extract_only_requested_tables(self):
        statements = baseline_table_statements(
            "dws", ["p_role", "p_permission", "p_role_permission"]
        )
        joined = "\n".join(statements)
        for table in ("p_role", "p_permission", "p_role_permission"):
            self.assertIn(f"CREATE TABLE IF NOT EXISTS dap.{table} ", joined)
        self.assertIn("idx_p_role_permission_permission", joined)
        self.assertNotIn("p_asset_table", joined)
        self.assertNotIn("p_indicator_item", joined)
        self.assertFalse(any(sql.lstrip().upper().startswith("ALTER TABLE") for sql in statements))

    def test_open_module_statements_cover_all_twelve_tables(self):
        statements = baseline_table_statements("dws", list(OPEN_MODULE_TABLES))
        joined = "\n".join(statements)
        for table in OPEN_MODULE_TABLES:
            self.assertIn(f"CREATE TABLE IF NOT EXISTS dap.{table} ", joined)
        self.assertIn("DISTRIBUTE BY REPLICATION", joined)
        self.assertNotIn("p_field_mapping_table", joined)


class DwsFreshAndAdoptionTests(unittest.TestCase):
    def test_rbac_adoption_rejects_default_or_key_drift(self):
        database = FakeDwsDatabase().seed_from_baseline()
        database.set_default("p_role", "enabled", "N")

        inspection = inspect_revision(database, CONFIG, "0005_rbac_persistence")

        self.assertIs(RevisionState.CONFLICT, inspection.state)
        self.assertIn("default", " ".join(inspection.details))

    def test_fresh_canonical_baseline_adopts_structure_and_seeds_options(self):
        database = FakeDwsDatabase().seed_from_baseline()
        results = apply_revisions(database, CONFIG, "0001_baseline", repository_head())
        actions = {result.revision: result.action for result in results}
        self.assertEqual(
            {
                revision: (
                    "apply"
                    if revision in {
                        "0009_upstream_option_contract",
                        "0012_search_hot_keywords",
                        "0022_portal_examples",
                        "0014_rag_search_config",
                        "0015_ai_llm_daily_quota",
                    }
                    else "adopt"
                )
                for revision in REVISION_ORDER
            },
            actions,
        )
        self.assertEqual(repository_head(), database.ledger)
        categories = {row["category_code"] for row in database.table("p_code_category").rows}
        self.assertEqual(
            {"UPSTREAM_DB_TYPE", "RAG_SEARCH_CONFIG", "AI_LLM_QUOTA_CONFIG"}, categories
        )
        self.assertEqual(10, len(database.table("p_code_item").rows))
        usage = database.table("p_ai_llm_daily_usage").rows
        self.assertEqual([("GLOBAL", "1970-01-01", 0)], [
            (row["scope_key"], row["business_date"], row["used_count"]) for row in usage
        ])
        rag_category = next(
            row for row in database.table("p_code_category").rows
            if row["category_code"] == "RAG_SEARCH_CONFIG"
        )
        rag_item = next(
            row for row in database.table("p_code_item").rows
            if row["category_code"] == "RAG_SEARCH_CONFIG"
        )
        self.assertEqual("N", rag_category["is_active"])
        self.assertEqual("N", rag_item["is_active"])
        self.assertFalse(json.loads(rag_item["ext_json"])["enabled"])

    def test_nearly_head_legacy_only_applies_missing_revision_and_seed(self):
        database = FakeDwsDatabase().seed_from_baseline()
        satisfied = set(REVISION_ORDER) - {"0002_portable_asset_filter"}
        downgrade_to_prefix(database, satisfied)
        before_rows = {
            name: [dict(row) for row in table.rows]
            for name, table in database.tables.items()
        }

        results = apply_revisions(database, CONFIG, "0001_baseline", repository_head())

        actions = {result.revision: result.action for result in results}
        self.assertEqual("apply", actions["0002_portable_asset_filter"])
        self.assertEqual("apply", actions["0009_upstream_option_contract"])
        self.assertEqual("apply", actions["0012_search_hot_keywords"])
        self.assertEqual("apply", actions["0014_rag_search_config"])
        self.assertEqual("apply", actions["0015_ai_llm_daily_quota"])
        for revision in satisfied - {
            "0009_upstream_option_contract",
            "0012_search_hot_keywords",
            "0014_rag_search_config",
            "0015_ai_llm_daily_quota",
            "0022_portal_examples",
        }:
            self.assertEqual("adopt", actions[revision], revision)
        self.assertEqual(repository_head(), database.ledger)

        # No structural replay: only the missing index and additive option /
        # hot-keyword/RAG config seeds were written; configured values are preserved.
        structural_ddl = [
            sql
            for sql, _ in database.executed
            if sql.lower().startswith(
                ("create table", "alter table", "create unique index", "drop index")
            )
            and "alembic_version" not in sql
        ]
        self.assertEqual([], structural_ddl)
        index_ddl = [
            sql
            for sql, _ in database.executed
            if sql.startswith("CREATE INDEX idx_p_asset_table_filter")
        ]
        self.assertEqual(1, len(index_ddl))

        for name in ("p_asset_table", "p_field_mapping_table", "p_indicator_item"):
            self.assertEqual(before_rows[name], [dict(row) for row in database.table(name).rows])

    def test_initialize_executes_verified_baseline_then_runner_reaches_head(self):
        database = FakeDwsDatabase()
        self.assertTrue(initialize(database, CONFIG, "dws"))
        self.assertEqual("0001_baseline", database.ledger)
        results = apply_revisions(database, CONFIG, "0001_baseline", repository_head())
        self.assertEqual(repository_head(), database.ledger)
        self.assertEqual(
            [r for r in REVISION_ORDER], [result.revision for result in results]
        )
        self.assertEqual(repository_head(), verify_database(database, CONFIG, "dws"))


class DwsIndicatorSourceLineageTests(unittest.TestCase):
    REVISION = "0017_indicator_source_lineage"

    def test_additive_lineage_migration_copies_only_stable_ids_and_is_adoptable(self):
        database = FakeDwsDatabase().seed_from_baseline()
        downgrade_to_prefix(database, set(REVISION_ORDER[:REVISION_ORDER.index(self.REVISION)]))
        _seed_legacy_business_rows(database)
        _seed_required_rows_through_0014(database)
        database.ledger = "0014_rag_search_config"
        apply_revisions(database, CONFIG, "0014_rag_search_config", "0015_ai_llm_daily_quota")
        indicator = database.table("p_indicator_item").rows[0]
        indicator.update(
            source_asset_id=1,
            result_field_id=11,
            semantic_state="candidate",
        )
        database.table("p_indicator_item").add_row({
            "indicator_pk": 2,
            "indicator_id": "NO_SOURCE",
            "indicator_name": "No source",
            "result_table_name": "snapshot_only",
            "result_field_name": "field_only",
            "dimension_code": "ord",
            "semantic_state": "candidate",
            "aggregation_code": "SUM",
            "status_code": "enabled",
            "registrar_name": "migration-test",
            "registered_date": "2026-01-01",
            "is_deleted": "N",
        })
        database.ledger = "0015_ai_llm_daily_quota"

        result = apply_revisions(
            database, CONFIG, "0015_ai_llm_daily_quota", self.REVISION
        )

        self.assertEqual(
            [("0016_root_example", "adopt"), (self.REVISION, "apply")],
            [(item.revision, item.action) for item in result],
        )
        self.assertNotIn("idx_p_indicator_source_field", database.table("p_indicator_source").indexes)
        source_rows = database.table("p_indicator_source").rows
        self.assertEqual(1, len(source_rows))
        self.assertEqual((1, 1, 11), (
            source_rows[0]["source_pk"],
            source_rows[0]["indicator_pk"],
            source_rows[0]["source_field_id"],
        ))
        self.assertEqual("candidate", indicator["semantic_state"])
        self.assertIsNone(indicator.get("caliber_formula"))
        self.assertIsNone(indicator.get("caliber_sql"))

        database.ledger = "0015_ai_llm_daily_quota"
        adopted = apply_revisions(
            database, CONFIG, "0015_ai_llm_daily_quota", self.REVISION
        )
        self.assertEqual(
            [("0016_root_example", "adopt"), (self.REVISION, "adopt")],
            [(item.revision, item.action) for item in adopted],
        )
        self.assertEqual(1, len(database.table("p_indicator_source").rows))

    def test_incompatible_formula_column_fails_closed(self):
        database = FakeDwsDatabase().seed_from_baseline()
        downgrade_to_prefix(database, set(REVISION_ORDER[:REVISION_ORDER.index(self.REVISION)]))
        database.add_column("p_indicator_item", "caliber_formula", "VARCHAR(512)")

        inspection = inspect_revision(database, CONFIG, self.REVISION)

        self.assertIs(RevisionState.CONFLICT, inspection.state)
        self.assertIn("caliber_formula", " ".join(inspection.details))

    def test_head_apply_is_a_no_op(self):
        database = FakeDwsDatabase().seed_from_baseline()
        apply_revisions(database, CONFIG, "0001_baseline", repository_head())
        executed_before = len(database.executed)
        ledger_before = database.ledger
        code_categories_before = [dict(row) for row in database.table("p_code_category").rows]
        code_items_before = [dict(row) for row in database.table("p_code_item").rows]
        search_keywords_before = [dict(row) for row in database.table("p_search_hot_keyword").rows]

        results = apply_revisions(database, CONFIG, repository_head(), repository_head())

        self.assertEqual([], results)
        self.assertEqual(ledger_before, database.ledger)
        self.assertEqual(code_categories_before, database.table("p_code_category").rows)
        self.assertEqual(code_items_before, database.table("p_code_item").rows)
        self.assertEqual(search_keywords_before, database.table("p_search_hot_keyword").rows)
        mutations = [
            sql
            for sql, _ in database.executed[executed_before:]
            if sql.upper().startswith(
                ("CREATE", "ALTER", "DROP", "UPDATE", "INSERT", "DELETE")
            )
        ]
        self.assertEqual([], mutations)


class DwsLegacyUpgradeTests(unittest.TestCase):
    def test_truly_old_0001_upgrades_to_head_and_preserves_data(self):
        database = FakeDwsDatabase().seed_from_baseline()
        downgrade_to_prefix(database, set())
        # p_upstream_system is created by 0003, so the 0001-era data source
        # cannot have a matching upstream system yet.  This test covers the
        # structural upgrade and the asset/indicator/code data preservation.
        _seed_legacy_business_rows(database, include_upstream=False)

        results = apply_revisions(database, CONFIG, "0001_baseline", repository_head())

        self.assertEqual([r for r in REVISION_ORDER], [r.revision for r in results])
        actions = {result.revision: result.action for result in results}
        # The DWS baseline already has the wider push description and TEXT snapshots.
        self.assertEqual("adopt", actions["0011_push_job_freq_desc_capacity"])
        self.assertEqual("adopt", actions["0029_push_audit_capacity"])
        self.assertEqual("adopt", actions["0030_catalog_write_capacity"])
        # 0003 creates the current upstream table when it was absent.
        self.assertEqual("adopt", actions["0034_upstream_interval"])
        for revision, action in actions.items():
            if revision not in {
                "0034_upstream_interval",
                "0011_push_job_freq_desc_capacity", "0013_field_filter_index",
                "0018_lineage_impact_index", "0029_push_audit_capacity", "0030_catalog_write_capacity",
            }:
                self.assertEqual("apply", action, revision)
        self.assertEqual(repository_head(), database.ledger)

        asset_columns = set(database.table("p_asset_table").columns)
        self.assertTrue(
            {
                "catalog_name",
                "database_name",
                "source_key",
                "asset_type",
                "external_id",
                "qualified_name",
            }
            <= asset_columns
        )
        self.assertNotIn(
            ("table_name",), database.table("p_asset_table").unique_constraints
        )
        self.assertIn(
            ("source_key", "asset_type", "external_id"),
            database.table("p_asset_table").unique_constraints,
        )
        self.assertTrue(
            {"source_key", "content_hash", "ingestion_id"}
            <= set(database.table("p_lineage_snapshot").columns)
        )
        self.assertTrue(
            {
                "source_asset_id",
                "result_field_id",
                "aggregation_code",
                "semantic_state",
            }
            <= set(database.table("p_indicator_item").columns)
        )
        self.assertIn(
            "idx_p_indicator_semantic_ref",
            database.table("p_indicator_item").indexes,
        )
        self.assertIn(
            "idx_p_field_mapping_table_identity",
            database.table("p_field_mapping_table").indexes,
        )
        self.assertNotIn(
            "idx_p_field_mapping_table_uk_01",
            database.table("p_field_mapping_table").indexes,
        )

        indicator = database.table("p_indicator_item").rows[0]
        self.assertEqual(1, indicator["source_asset_id"])
        self.assertEqual(11, indicator["result_field_id"])
        self.assertEqual("orders", indicator["result_table_name"])
        self.assertEqual("amount", indicator["result_field_name"])
        self.assertEqual(1, database.table("p_asset_table").rows[0]["asset_id"])
        # The upgraded physical schema must satisfy the repository head
        # contract used by `schema_migrate.py verify`.
        self.assertEqual(repository_head(), verify_database(database, CONFIG, "dws"))

    def test_existing_0005_upgrades_in_order_and_preserves_business_rows(self):
        database = FakeDwsDatabase().seed_from_baseline()
        downgrade_to_prefix(database, set(REVISION_ORDER[:4]))
        _seed_legacy_business_rows(database)
        database.ledger_table = True
        database.ledger = "0005_rbac_persistence"
        original_mapping = dict(database.table("p_field_mapping_table").rows[0])
        original_indicator = dict(database.table("p_indicator_item").rows[0])
        original_asset = dict(database.table("p_asset_table").rows[0])

        results = apply_revisions(
            database, CONFIG, "0005_rbac_persistence", repository_head()
        )

        self.assertEqual(list(REVISION_ORDER[4:]), [result.revision for result in results])
        self.assertEqual(repository_head(), database.ledger)
        mapping = database.table("p_field_mapping_table").rows[0]
        indicator = database.table("p_indicator_item").rows[0]
        asset = database.table("p_asset_table").rows[0]
        self.assertEqual(original_mapping["table_pk"], mapping["table_pk"])
        self.assertEqual(original_mapping["source_table_name"], mapping["source_table_name"])
        self.assertEqual(101, mapping["upstream_system_id"])
        self.assertTrue(
            database.table("p_field_mapping_table").columns["data_source_id"].nullable
        )
        self.assertEqual(original_indicator["indicator_pk"], indicator["indicator_pk"])
        self.assertEqual(1, indicator["source_asset_id"])
        self.assertEqual(11, indicator["result_field_id"])
        self.assertEqual(original_asset["asset_id"], asset["asset_id"])
        self.assertEqual(original_asset["table_name"], asset["table_name"])
        self.assertEqual(repository_head(), verify_database(database, CONFIG, "dws"))

    def test_existing_0009_upgrades_to_head_without_duplicate_seed_data(self):
        database = FakeDwsDatabase().seed_from_baseline()
        downgrade_to_prefix(database, set(REVISION_ORDER[:7]))
        _seed_legacy_business_rows(database)
        database.ledger_table = True
        database.ledger = "0007_binary_status_contract"
        apply_revisions(
            database,
            CONFIG,
            "0007_binary_status_contract",
            "0009_upstream_option_contract",
        )
        self.assertEqual("0009_upstream_option_contract", database.ledger)
        original_mapping = dict(database.table("p_field_mapping_table").rows[0])
        original_indicator = dict(database.table("p_indicator_item").rows[0])
        original_asset = dict(database.table("p_asset_table").rows[0])
        original_code_items = [dict(row) for row in database.table("p_code_item").rows]

        results = apply_revisions(
            database, CONFIG, "0009_upstream_option_contract", repository_head()
        )

        self.assertEqual(list(REVISION_ORDER[8:]), [result.revision for result in results])
        self.assertEqual(repository_head(), database.ledger)
        self.assertEqual(original_mapping["table_pk"], database.table("p_field_mapping_table").rows[0]["table_pk"])
        self.assertEqual(original_indicator["indicator_pk"], database.table("p_indicator_item").rows[0]["indicator_pk"])
        self.assertEqual(original_asset["asset_id"], database.table("p_asset_table").rows[0]["asset_id"])
        all_code_items = database.table("p_code_item").rows
        self.assertEqual(original_code_items, all_code_items[: len(original_code_items)])
        self.assertEqual(len(original_code_items) + 2, len(all_code_items))
        self.assertEqual(
            1,
            sum(row.get("category_code") == "RAG_SEARCH_CONFIG" for row in all_code_items),
        )
        self.assertEqual(
            1,
            sum(row.get("category_code") == "AI_LLM_QUOTA_CONFIG" for row in all_code_items),
        )
        self.assertEqual(
            (len(DEFAULT_SEARCH_HOT_KEYWORD_SEEDS) + len(plan_example_upgrade([]))),
            len(database.table("p_search_hot_keyword").rows),
        )
        self.assertEqual(repository_head(), verify_database(database, CONFIG, "dws"))

    def test_mixed_legacy_resumes_from_first_gap(self):
        database = FakeDwsDatabase().seed_from_baseline()
        satisfied = set(REVISION_ORDER[:4])
        downgrade_to_prefix(database, satisfied)
        _seed_legacy_business_rows(database)
        # 0002-0005 are satisfied, so the upstream system table exists.
        database.table("p_field_mapping_table").rows[0]["upstream_system_id"] = None

        plan = plan_revisions(database, CONFIG, "0001_baseline", repository_head())
        actions = {item.revision: item.action for item in plan}
        for revision in satisfied:
            self.assertEqual("adopt", actions[revision], revision)
        self.assertEqual("apply", actions["0006_field_mapping_upstream_id"])
        self.assertEqual("apply", actions["0007_binary_status_contract"])
        self.assertEqual("apply", actions["0008_indicator_semantic_contract"])
        self.assertEqual("apply", actions["0009_upstream_option_contract"])
        self.assertEqual("pending", actions["0010_field_mapping_identity"])

        results = apply_revisions(database, CONFIG, "0001_baseline", repository_head())
        result_actions = {result.revision: result.action for result in results}
        self.assertEqual("apply", result_actions["0006_field_mapping_upstream_id"])
        self.assertEqual("apply", result_actions["0010_field_mapping_identity"])
        self.assertEqual(repository_head(), database.ledger)

        mapping = database.table("p_field_mapping_table").rows[0]
        self.assertEqual(201, mapping["table_pk"])
        self.assertEqual(101, mapping["upstream_system_id"])
        self.assertEqual("DWD_MEMBER_A", mapping["target_table_name"])
        self.assertEqual("incr", mapping["load_mode"])
        self.assertTrue(
            database.table("p_field_mapping_table").columns["data_source_id"].nullable
        )
        self.assertFalse(
            database.table("p_field_mapping_table").columns["upstream_system_id"].nullable
        )
        self.assertEqual(repository_head(), verify_database(database, CONFIG, "dws"))

    def test_0009_adds_only_missing_items_and_preserves_customized_rows(self):
        database = FakeDwsDatabase().seed_from_baseline()
        satisfied = set(REVISION_ORDER[:7])
        downgrade_to_prefix(database, satisfied)
        database.table("p_code_category").add_row(
            {"category_id": 7, "category_code": "UPSTREAM_DB_TYPE", "category_name": "自定义"}
        )
        database.table("p_code_item").add_row(
            {
                "item_id": 9,
                "category_code": "UPSTREAM_DB_TYPE",
                "item_code": "POSTGRESQL",
                "item_name": "自定义 PostgreSQL",
                "item_value": "自定义 PostgreSQL",
            }
        )
        database.table("p_code_category").add_row(
            {"category_id": 8, "category_code": "UPSTREAM_DEPT", "category_name": "历史部门"}
        )
        database.table("p_code_item").add_row(
            {
                "item_id": 10,
                "category_code": "UPSTREAM_DEPT",
                "item_code": "LEGACY_DEPT",
                "item_name": "历史部门项",
                "item_value": "历史部门项",
            }
        )

        apply_revisions(database, CONFIG, "0001_baseline", repository_head())

        customized = next(
            row
            for row in database.table("p_code_item").rows
            if row["item_code"] == "POSTGRESQL"
        )
        self.assertEqual("自定义 PostgreSQL", customized["item_value"])
        self.assertEqual(
            1,
            sum(
                1
                for row in database.table("p_code_item").rows
                if row["item_code"] == "POSTGRESQL"
            ),
        )
        category = next(
            row
            for row in database.table("p_code_category").rows
            if row["category_code"] == "UPSTREAM_DB_TYPE"
        )
        self.assertEqual("自定义", category["category_name"])
        department_items = [
            (row["item_code"], row["item_value"])
            for row in database.table("p_code_item").rows
            if row["category_code"] == "UPSTREAM_DEPT"
        ]
        self.assertEqual([("LEGACY_DEPT", "历史部门项")], department_items)
        self.assertEqual(
            "历史部门",
            next(
                row["category_name"]
                for row in database.table("p_code_category").rows
                if row["category_code"] == "UPSTREAM_DEPT"
            ),
        )


class DwsPushJobCapacityTests(unittest.TestCase):
    def test_0011_widens_legacy_freq_desc_and_verifies(self):
        database = FakeDwsDatabase().seed_from_baseline()
        downgrade_to_prefix(database, set(REVISION_ORDER[:9]))
        _seed_platform_option_rows(database)
        self.assertEqual(
            "VARCHAR(200)",
            database.table("p_push_job").columns["freq_desc"].type_name,
        )
        database.ledger = "0010_field_mapping_identity"

        results = apply_revisions(
            database, CONFIG, "0010_field_mapping_identity", repository_head()
        )

        actions = {result.revision: result.action for result in results}
        self.assertEqual("apply", actions["0011_push_job_freq_desc_capacity"])
        self.assertEqual(
            "VARCHAR(1000)",
            database.table("p_push_job").columns["freq_desc"].type_name,
        )
        self.assertEqual(repository_head(), database.ledger)
        self.assertEqual(repository_head(), verify_database(database, CONFIG, "dws"))

    def test_0011_unknown_column_type_fails_closed(self):
        database = FakeDwsDatabase().seed_from_baseline()
        downgrade_to_prefix(database, set(REVISION_ORDER[:9]))
        database.table("p_push_job").columns["freq_desc"].type_name = "BYTEA"
        database.ledger = "0010_field_mapping_identity"

        inspection = inspect_revision(
            database, CONFIG, "0011_push_job_freq_desc_capacity"
        )
        self.assertIs(RevisionState.CONFLICT, inspection.state)
        self.assertIn("unsupported type", inspection.summary)


class DwsSearchHotKeywordMigrationTests(unittest.TestCase):
    def test_0012_seeds_only_missing_values_and_preserves_customized_rows(self):
        database = FakeDwsDatabase().seed_from_baseline()
        _seed_platform_option_rows(database)
        database.ledger = "0011_push_job_freq_desc_capacity"
        database.table("p_search_hot_keyword").add_row(
            {
                "id": 91,
                "keyword": "资产",
                "category": "all",
                "sort_order": 5,
                "enabled": "N",
            }
        )

        results = apply_revisions(
            database, CONFIG, "0011_push_job_freq_desc_capacity", repository_head()
        )

        self.assertEqual("apply", results[0].action)
        rows = database.table("p_search_hot_keyword").rows
        self.assertEqual(1 + (len(DEFAULT_SEARCH_HOT_KEYWORD_SEEDS) + len(plan_example_upgrade([]))), len(rows))
        self.assertEqual("N", rows[0]["enabled"])
        self.assertEqual(91, rows[0]["id"])
        self.assertEqual(
            [seed["keyword"] for seed in DEFAULT_SEARCH_HOT_KEYWORD_SEEDS],
            [row["keyword"] for row in rows[1:] if row["category"] == "all"],
        )
        self.assertEqual(repository_head(), database.ledger)

    def test_0012_creates_a_missing_table_from_canonical_dws_ddl(self):
        database = FakeDwsDatabase().seed_from_baseline()
        _seed_platform_option_rows(database)
        database.ledger = "0011_push_job_freq_desc_capacity"
        database.remove_table("p_search_hot_keyword")

        apply_revisions(
            database, CONFIG, "0011_push_job_freq_desc_capacity", repository_head()
        )

        self.assertTrue(database.has_table("p_search_hot_keyword"))
        self.assertEqual(
            [seed["keyword"] for seed in DEFAULT_SEARCH_HOT_KEYWORD_SEEDS],
            [row["keyword"] for row in database.table("p_search_hot_keyword").rows if row["category"] == "all"],
        )
        self.assertTrue(
            any(
                sql.startswith("CREATE TABLE IF NOT EXISTS dap.p_search_hot_keyword")
                for sql, _ in database.executed
            )
        )

    def test_0012_rejects_a_partially_created_table(self):
        database = FakeDwsDatabase().seed_from_baseline()
        database.remove_column("p_search_hot_keyword", "category")

        inspection = inspect_revision(
            database, CONFIG, "0012_search_hot_keywords"
        )

        self.assertIs(RevisionState.CONFLICT, inspection.state)
        self.assertIn("does not match", inspection.summary)

    def test_0012_rejects_default_or_check_constraint_drift(self):
        for drift in ("default", "check"):
            with self.subTest(drift=drift):
                database = FakeDwsDatabase().seed_from_baseline()
                if drift == "default":
                    database.set_default("p_search_hot_keyword", "category", "custom")
                else:
                    database.remove_check(
                        "p_search_hot_keyword",
                        "ck_p_search_hot_keyword_keyword_nonempty",
                    )
                inspection = inspect_revision(
                    database, CONFIG, "0012_search_hot_keywords"
                )
                self.assertIs(RevisionState.CONFLICT, inspection.state)
                self.assertIn("does not match", inspection.summary)


class DwsFieldMappingQueryIndexTests(unittest.TestCase):
    INDEX = "idx_p_field_mapping_field_table_deleted"
    REVISION = "0013_field_filter_index"

    def test_0013_creates_the_non_unique_field_lookup_index_when_absent(self):
        database = FakeDwsDatabase().seed_from_baseline()
        apply_revisions(
            database, CONFIG, "0008_indicator_semantic_contract", "0012_search_hot_keywords"
        )
        database.remove_index("p_field_mapping_field", self.INDEX)
        database.ledger = "0012_search_hot_keywords"

        result = apply_revisions(
            database, CONFIG, "0012_search_hot_keywords", repository_head()
        )

        self.assertEqual(
            [
                (self.REVISION, "apply"),
                ("0014_rag_search_config", "apply"),
                ("0015_ai_llm_daily_quota", "apply"),
                ("0016_root_example", "adopt"),
                ("0017_indicator_source_lineage", "adopt"),
                ("0018_lineage_impact_index", "adopt"),
                ("0019_reconciliation", "adopt"),
                ("0020_lineage_audit", "adopt"),
                ("0021_lineage_coverage", "adopt"),
                ("0022_portal_examples", "apply"),
                ("0023_manual_governance", "adopt"),
                ("0024_reference_candidates", "adopt"),
                ("0025_mapping_reference", "adopt"),
                ("0026_asset_field_lookup", "adopt"),
                ("0027_governance_todos", "adopt"),
                ("0028_indicator_source_field", "adopt"),
                ("0029_push_audit_capacity", "adopt"),
                ("0030_catalog_write_capacity", "adopt"),
                ("0031_health_reports", "adopt"),
                ("0032_account_activity", "adopt"),
                ("0033_ai_credentials", "adopt"),
                ("0034_upstream_interval", "adopt"),
                ("0035_log_filters", "adopt"),
                ("0036_lineage_clock", "adopt"),
                ("0037_lineage_pair", "adopt"),
                ("0038_ref_directory", "adopt"),
                ("0039_ref_source_page", "adopt"),
            ],
            [(item.revision, item.action) for item in result],
        )
        index = database.table("p_field_mapping_field").indexes[self.INDEX]
        self.assertEqual(("table_pk", "is_deleted"), index.columns)
        self.assertFalse(index.unique)
        self.assertEqual(repository_head(), database.ledger)

    def test_0013_rejects_same_name_index_with_wrong_definition(self):
        database = FakeDwsDatabase().seed_from_baseline()
        database.add_index(
            "p_field_mapping_field",
            self.INDEX,
            ("is_deleted", "table_pk"),
        )
        database.ledger = "0012_search_hot_keywords"

        inspection = inspect_revision(database, CONFIG, self.REVISION)

        self.assertIs(RevisionState.CONFLICT, inspection.state)
        self.assertIn("unexpected definition", inspection.summary)


class DwsRagSearchConfigSeedTests(unittest.TestCase):
    REVISION = "0014_rag_search_config"

    def test_0014_adds_one_inactive_reserved_config_and_repeat_apply_is_noop(self):
        database = FakeDwsDatabase().seed_from_baseline()
        _seed_required_rows_through_0012(database)
        database.ledger = "0013_field_filter_index"

        result = apply_revisions(
            database, CONFIG, "0013_field_filter_index", repository_head()
        )

        self.assertEqual(
            [
                (self.REVISION, "apply"),
                ("0015_ai_llm_daily_quota", "apply"),
                ("0016_root_example", "adopt"),
                ("0017_indicator_source_lineage", "adopt"),
                ("0018_lineage_impact_index", "adopt"),
                ("0019_reconciliation", "adopt"),
                ("0020_lineage_audit", "adopt"),
                ("0021_lineage_coverage", "adopt"),
                ("0022_portal_examples", "apply"),
                ("0023_manual_governance", "adopt"),
                ("0024_reference_candidates", "adopt"),
                ("0025_mapping_reference", "adopt"),
                ("0026_asset_field_lookup", "adopt"),
                ("0027_governance_todos", "adopt"),
                ("0028_indicator_source_field", "adopt"),
                ("0029_push_audit_capacity", "adopt"),
                ("0030_catalog_write_capacity", "adopt"),
                ("0031_health_reports", "adopt"),
                ("0032_account_activity", "adopt"),
                ("0033_ai_credentials", "adopt"),
                ("0034_upstream_interval", "adopt"),
                ("0035_log_filters", "adopt"),
                ("0036_lineage_clock", "adopt"),
                ("0037_lineage_pair", "adopt"),
                ("0038_ref_directory", "adopt"),
                ("0039_ref_source_page", "adopt"),
            ],
            [(item.revision, item.action) for item in result],
        )
        categories = [
            row
            for row in database.table("p_code_category").rows
            if row.get("category_code") == "RAG_SEARCH_CONFIG"
        ]
        items = [
            row
            for row in database.table("p_code_item").rows
            if row.get("category_code") == "RAG_SEARCH_CONFIG"
        ]
        self.assertEqual(1, len(categories))
        self.assertEqual(1, len(items))
        self.assertEqual("N", categories[0]["is_active"])
        self.assertEqual("N", items[0]["is_active"])
        self.assertFalse(json.loads(items[0]["ext_json"])["enabled"])
        before = (len(categories), len(items))

        self.assertEqual(
            [], apply_revisions(database, CONFIG, repository_head(), repository_head())
        )
        self.assertEqual(
            before,
            (
                sum(
                    row.get("category_code") == "RAG_SEARCH_CONFIG"
                    for row in database.table("p_code_category").rows
                ),
                sum(
                    row.get("category_code") == "RAG_SEARCH_CONFIG"
                    for row in database.table("p_code_item").rows
                ),
            ),
        )

    def test_0014_preserves_an_existing_disabled_configuration(self):
        database = FakeDwsDatabase().seed_from_baseline()
        _seed_required_rows_through_0012(database)
        database.table("p_code_category").add_row(
            {
                "category_id": 100,
                "category_code": "RAG_SEARCH_CONFIG",
                "category_name": "RAG 搜索配置",
                "is_active": "N",
            }
        )
        custom_json = '{"enabled":false,"strategy":"keyword","serviceUrl":"https://rag.example.invalid"}'
        database.table("p_code_item").add_row(
            {
                "item_id": 100,
                "category_code": "RAG_SEARCH_CONFIG",
                "item_code": "DEFAULT",
                "item_name": "RAG 相关资产推荐",
                "ext_json": custom_json,
                "is_active": "N",
            }
        )
        database.ledger = "0013_field_filter_index"

        result = apply_revisions(
            database, CONFIG, "0013_field_filter_index", repository_head()
        )

        self.assertEqual(
            [
                (self.REVISION, "adopt"),
                ("0015_ai_llm_daily_quota", "apply"),
                ("0016_root_example", "adopt"),
                ("0017_indicator_source_lineage", "adopt"),
                ("0018_lineage_impact_index", "adopt"),
                ("0019_reconciliation", "adopt"),
                ("0020_lineage_audit", "adopt"),
                ("0021_lineage_coverage", "adopt"),
                ("0022_portal_examples", "apply"),
                ("0023_manual_governance", "adopt"),
                ("0024_reference_candidates", "adopt"),
                ("0025_mapping_reference", "adopt"),
                ("0026_asset_field_lookup", "adopt"),
                ("0027_governance_todos", "adopt"),
                ("0028_indicator_source_field", "adopt"),
                ("0029_push_audit_capacity", "adopt"),
                ("0030_catalog_write_capacity", "adopt"),
                ("0031_health_reports", "adopt"),
                ("0032_account_activity", "adopt"),
                ("0033_ai_credentials", "adopt"),
                ("0034_upstream_interval", "adopt"),
                ("0035_log_filters", "adopt"),
                ("0036_lineage_clock", "adopt"),
                ("0037_lineage_pair", "adopt"),
                ("0038_ref_directory", "adopt"),
                ("0039_ref_source_page", "adopt"),
            ],
            [(item.revision, item.action) for item in result],
        )
        item = next(
            row
            for row in database.table("p_code_item").rows
            if row.get("category_code") == "RAG_SEARCH_CONFIG"
        )
        self.assertEqual(custom_json, item["ext_json"])

    def test_0014_rejects_active_reserved_category_without_advancing_ledger(self):
        database = FakeDwsDatabase().seed_from_baseline()
        _seed_required_rows_through_0012(database)
        database.table("p_code_category").add_row(
            {
                "category_id": 100,
                "category_code": "RAG_SEARCH_CONFIG",
                "category_name": "RAG 搜索配置",
                "is_active": "Y",
            }
        )
        database.ledger = "0013_field_filter_index"

        with self.assertRaises(DwsMigrationError) as error:
            apply_revisions(
                database, CONFIG, "0013_field_filter_index", repository_head()
            )

        self.assertEqual(self.REVISION, error.exception.revision)
        self.assertEqual("0013_field_filter_index", database.ledger)
        self.assertEqual(
            [],
            [
                row
                for row in database.table("p_code_item").rows
                if row.get("category_code") == "RAG_SEARCH_CONFIG"
            ],
        )


class DwsAiLlmDailyQuotaTests(unittest.TestCase):
    REVISION = "0015_ai_llm_daily_quota"

    def test_0015_seeds_inactive_config_and_one_global_usage_row(self):
        database = FakeDwsDatabase().seed_from_baseline()
        _seed_required_rows_through_0014(database)
        database.ledger = "0014_rag_search_config"

        result = apply_revisions(
            database, CONFIG, "0014_rag_search_config", repository_head()
        )

        self.assertEqual([(self.REVISION, "apply"), ("0016_root_example", "adopt"), ("0017_indicator_source_lineage", "adopt"), ("0018_lineage_impact_index", "adopt"), ("0019_reconciliation", "adopt"), ("0020_lineage_audit", "adopt"), ("0021_lineage_coverage", "adopt"), ("0022_portal_examples", "apply"), ("0023_manual_governance", "adopt"), ("0024_reference_candidates", "adopt"), ("0025_mapping_reference", "adopt"), ("0026_asset_field_lookup", "adopt"), ("0027_governance_todos", "adopt"), ("0028_indicator_source_field", "adopt"), ("0029_push_audit_capacity", "adopt"), ("0030_catalog_write_capacity", "adopt"), ("0031_health_reports", "adopt"), ("0032_account_activity", "adopt"), ("0033_ai_credentials", "adopt"), ("0034_upstream_interval", "adopt"), ("0035_log_filters", "adopt"), ("0036_lineage_clock", "adopt"), ("0037_lineage_pair", "adopt"), ("0038_ref_directory", "adopt"), ("0039_ref_source_page", "adopt")], [
            (item.revision, item.action) for item in result
        ])
        category = next(
            row for row in database.table("p_code_category").rows
            if row.get("category_code") == "AI_LLM_QUOTA_CONFIG"
        )
        item = next(
            row for row in database.table("p_code_item").rows
            if row.get("category_code") == "AI_LLM_QUOTA_CONFIG"
        )
        self.assertEqual("N", category["is_active"])
        self.assertEqual("N", item["is_active"])
        self.assertEqual("AI_LLM_DAILY_LIMIT", item["item_code"])
        self.assertEqual("50", item["item_value"])
        self.assertEqual(
            [("GLOBAL", "1970-01-01", 0)],
            [
                (row["scope_key"], row["business_date"], row["used_count"])
                for row in database.table("p_ai_llm_daily_usage").rows
            ],
        )
        self.assertEqual(RevisionState.APPLIED, inspect_revision(database, CONFIG, self.REVISION).state)

    def test_0015_preserves_a_valid_existing_daily_limit_and_usage(self):
        database = FakeDwsDatabase().seed_from_baseline()
        _seed_required_rows_through_0014(database)
        database.table("p_code_category").add_row({
            "category_id": 50,
            "category_code": "AI_LLM_QUOTA_CONFIG",
            "category_name": "AI 问答配置",
            "is_active": "N",
        })
        database.table("p_code_item").add_row({
            "item_id": 50,
            "category_code": "AI_LLM_QUOTA_CONFIG",
            "item_code": "AI_LLM_DAILY_LIMIT",
            "item_name": "每日 AI 问答上限",
            "item_value": "73",
            "is_active": "N",
        })
        database.table("p_ai_llm_daily_usage").add_row({
            "scope_key": "GLOBAL",
            "business_date": "2026-11-07",
            "used_count": 12,
        })
        database.ledger = "0014_rag_search_config"

        result = apply_revisions(
            database, CONFIG, "0014_rag_search_config", repository_head()
        )

        self.assertEqual([(self.REVISION, "adopt"), ("0016_root_example", "adopt"), ("0017_indicator_source_lineage", "adopt"), ("0018_lineage_impact_index", "adopt"), ("0019_reconciliation", "adopt"), ("0020_lineage_audit", "adopt"), ("0021_lineage_coverage", "adopt"), ("0022_portal_examples", "apply"), ("0023_manual_governance", "adopt"), ("0024_reference_candidates", "adopt"), ("0025_mapping_reference", "adopt"), ("0026_asset_field_lookup", "adopt"), ("0027_governance_todos", "adopt"), ("0028_indicator_source_field", "adopt"), ("0029_push_audit_capacity", "adopt"), ("0030_catalog_write_capacity", "adopt"), ("0031_health_reports", "adopt"), ("0032_account_activity", "adopt"), ("0033_ai_credentials", "adopt"), ("0034_upstream_interval", "adopt"), ("0035_log_filters", "adopt"), ("0036_lineage_clock", "adopt"), ("0037_lineage_pair", "adopt"), ("0038_ref_directory", "adopt"), ("0039_ref_source_page", "adopt")], [
            (item.revision, item.action) for item in result
        ])
        self.assertEqual("73", next(
            row["item_value"] for row in database.table("p_code_item").rows
            if row.get("item_code") == "AI_LLM_DAILY_LIMIT"
        ))
        self.assertEqual(12, database.table("p_ai_llm_daily_usage").rows[0]["used_count"])

    def test_0015_rejects_noncanonical_existing_usage_date(self):
        database = FakeDwsDatabase().seed_from_baseline()
        database.table("p_ai_llm_daily_usage").add_row({
            "scope_key": "GLOBAL",
            "business_date": "20261107",
            "used_count": 1,
        })
        database.ledger = "0014_rag_search_config"

        inspection = inspect_revision(database, CONFIG, self.REVISION)

        self.assertIs(RevisionState.CONFLICT, inspection.state)
        self.assertIn("usage row is invalid", inspection.summary)
        with self.assertRaises(DwsMigrationError):
            apply_revisions(database, CONFIG, "0014_rag_search_config", repository_head())
        self.assertEqual("0014_rag_search_config", database.ledger)

    def test_0015_fails_closed_for_invalid_existing_setting(self):
        database = FakeDwsDatabase().seed_from_baseline()
        database.table("p_code_category").add_row({
            "category_id": 50,
            "category_code": "AI_LLM_QUOTA_CONFIG",
            "category_name": "AI 问答配置",
            "is_active": "N",
        })
        database.table("p_code_item").add_row({
            "item_id": 50,
            "category_code": "AI_LLM_QUOTA_CONFIG",
            "item_code": "AI_LLM_DAILY_LIMIT",
            "item_name": "每日 AI 问答上限",
            "item_value": "0",
            "is_active": "N",
        })
        database.ledger = "0014_rag_search_config"

        inspection = inspect_revision(database, CONFIG, self.REVISION)

        self.assertIs(RevisionState.CONFLICT, inspection.state)
        with self.assertRaises(DwsMigrationError):
            apply_revisions(database, CONFIG, "0014_rag_search_config", repository_head())
        self.assertEqual("0014_rag_search_config", database.ledger)


class DwsRootExampleColumnTests(unittest.TestCase):
    REVISION = "0016_root_example"

    def test_0016_adds_nullable_column_without_changing_existing_roots(self):
        database = FakeDwsDatabase().seed_from_baseline()
        _seed_required_rows_through_0014(database)
        apply_revisions(database, CONFIG, "0014_rag_search_config", "0015_ai_llm_daily_quota")
        database.remove_column("p_root_item", "root_example")
        database.table("p_root_item").add_row({
            "root_id": 5,
            "root_abbr": "ord",
            "root_en_name": "order",
            "root_cn_name": "订单",
            "category_name": "business",
            "root_desc": "订单相关字段",
            "is_deleted": "N",
        })
        database.ledger = "0015_ai_llm_daily_quota"

        result = apply_revisions(
            database, CONFIG, "0015_ai_llm_daily_quota", repository_head()
        )

        self.assertEqual([(self.REVISION, "apply"), ("0017_indicator_source_lineage", "adopt"), ("0018_lineage_impact_index", "adopt"), ("0019_reconciliation", "adopt"), ("0020_lineage_audit", "adopt"), ("0021_lineage_coverage", "adopt"), ("0022_portal_examples", "apply"), ("0023_manual_governance", "adopt"), ("0024_reference_candidates", "adopt"), ("0025_mapping_reference", "adopt"), ("0026_asset_field_lookup", "adopt"), ("0027_governance_todos", "adopt"), ("0028_indicator_source_field", "adopt"), ("0029_push_audit_capacity", "adopt"), ("0030_catalog_write_capacity", "adopt"), ("0031_health_reports", "adopt"), ("0032_account_activity", "adopt"), ("0033_ai_credentials", "adopt"), ("0034_upstream_interval", "adopt"), ("0035_log_filters", "adopt"), ("0036_lineage_clock", "adopt"), ("0037_lineage_pair", "adopt"), ("0038_ref_directory", "adopt"), ("0039_ref_source_page", "adopt")], [
            (item.revision, item.action) for item in result
        ])
        self.assertEqual("VARCHAR(2000)", database.table("p_root_item").columns["root_example"].type_name)
        self.assertTrue(database.table("p_root_item").columns["root_example"].nullable)
        row = database.table("p_root_item").rows[0]
        self.assertEqual(("ord", "订单相关字段", None), (
            row["root_abbr"], row["root_desc"], row["root_example"]
        ))

    def test_0016_adopts_an_existing_column_and_rejects_incompatible_shape(self):
        database = FakeDwsDatabase().seed_from_baseline()
        _seed_required_rows_through_0014(database)
        apply_revisions(database, CONFIG, "0014_rag_search_config", "0015_ai_llm_daily_quota")

        adopted = apply_revisions(
            database, CONFIG, "0015_ai_llm_daily_quota", repository_head()
        )

        self.assertEqual([(self.REVISION, "adopt"), ("0017_indicator_source_lineage", "adopt"), ("0018_lineage_impact_index", "adopt"), ("0019_reconciliation", "adopt"), ("0020_lineage_audit", "adopt"), ("0021_lineage_coverage", "adopt"), ("0022_portal_examples", "apply"), ("0023_manual_governance", "adopt"), ("0024_reference_candidates", "adopt"), ("0025_mapping_reference", "adopt"), ("0026_asset_field_lookup", "adopt"), ("0027_governance_todos", "adopt"), ("0028_indicator_source_field", "adopt"), ("0029_push_audit_capacity", "adopt"), ("0030_catalog_write_capacity", "adopt"), ("0031_health_reports", "adopt"), ("0032_account_activity", "adopt"), ("0033_ai_credentials", "adopt"), ("0034_upstream_interval", "adopt"), ("0035_log_filters", "adopt"), ("0036_lineage_clock", "adopt"), ("0037_lineage_pair", "adopt"), ("0038_ref_directory", "adopt"), ("0039_ref_source_page", "adopt")], [
            (item.revision, item.action) for item in adopted
        ])
        self.assertFalse(any("ADD COLUMN root_example" in sql for sql, _ in database.executed))

        database.ledger = "0015_ai_llm_daily_quota"
        database.table("p_root_item").columns["root_example"].type_name = "TEXT"
        inspection = inspect_revision(database, CONFIG, self.REVISION)
        self.assertIs(RevisionState.CONFLICT, inspection.state)
        with self.assertRaises(DwsMigrationError):
            apply_revisions(database, CONFIG, "0015_ai_llm_daily_quota", repository_head())
        self.assertEqual("0015_ai_llm_daily_quota", database.ledger)


class DwsGovernanceTodoTests(unittest.TestCase):
    def test_partial_install_repairs_missing_index_and_table_but_rejects_conflicts(self):
        previous = "0026_asset_field_lookup"
        revision = "0027_governance_todos"
        database = FakeDwsDatabase().seed_from_baseline()
        apply_revisions(database, CONFIG, "0001_baseline", previous)
        database.remove_table("p_governance_todo_asset")
        database.remove_index("p_governance_todo", "idx_todo_mine")
        database.add_index("p_governance_todo", "idx_todo_due", ("todo_id",))

        self.assertIs(RevisionState.CONFLICT, inspect_revision(database, CONFIG, revision).state)
        with self.assertRaises(DwsMigrationError):
            apply_revisions(database, CONFIG, previous, revision)
        self.assertEqual(previous, database.ledger)
        self.assertNotIn("p_governance_todo_asset", database.tables)
        database.remove_index("p_governance_todo", "idx_todo_due")

        result = apply_revisions(database, CONFIG, previous, revision)
        self.assertEqual(["apply"], [item.action for item in result])
        self.assertEqual(revision, database.ledger)
        self.assertIs(RevisionState.APPLIED, inspect_revision(database, CONFIG, revision).state)
        self.assertEqual([], apply_revisions(database, CONFIG, revision, revision))


class DwsHealthReportsTests(unittest.TestCase):
    def test_0030_upgrade_preserves_manual_tasks_and_history_on_repeat(self):
        previous = "0030_catalog_write_capacity"
        revision = "0031_health_reports"
        database = FakeDwsDatabase().seed_from_baseline()
        downgrade_to_prefix(database, REVISION_ORDER[:REVISION_ORDER.index(revision)])
        apply_revisions(database, CONFIG, "0001_baseline", previous)
        database.table("p_governance_todo").add_row(
            {"todo_id": "existing", "source": "manual", "row_version": 2, "note": "Keep"})
        database.table("p_governance_todo_event").add_row(
            {"todo_id": "existing", "row_version": 2, "action": "ignore", "reason": "Accepted"})
        before = {name: [dict(row) for row in database.table(name).rows]
                  for name in ("p_governance_todo", "p_governance_todo_event")}

        self.assertIs(RevisionState.NOT_APPLIED, inspect_revision(database, CONFIG, revision).state)
        result = apply_revisions(database, CONFIG, previous, revision)
        self.assertEqual([(revision, "apply")], [(item.revision, item.action) for item in result])
        self.assertEqual(revision, database.ledger)
        self.assertIs(RevisionState.APPLIED, inspect_revision(database, CONFIG, revision).state)
        self.assertEqual([], apply_revisions(database, CONFIG, revision, revision))
        for name, rows in before.items():
            self.assertEqual(rows, database.table(name).rows)

    def test_partial_install_repairs_missing_index_and_table_but_rejects_conflicts(self):
        previous = "0030_catalog_write_capacity"
        revision = "0031_health_reports"
        database = FakeDwsDatabase().seed_from_baseline()
        apply_revisions(database, CONFIG, "0001_baseline", previous)
        database.remove_table("p_health_tracking")
        database.remove_index("p_health_report", "idx_health_subject")
        database.add_index("p_health_finding", "idx_health_binding", ("position",))

        self.assertIs(RevisionState.CONFLICT, inspect_revision(database, CONFIG, revision).state)
        with self.assertRaises(DwsMigrationError):
            apply_revisions(database, CONFIG, previous, revision)
        self.assertEqual(previous, database.ledger)
        self.assertNotIn("p_health_tracking", database.tables)
        database.remove_index("p_health_finding", "idx_health_binding")

        result = apply_revisions(database, CONFIG, previous, revision)
        self.assertEqual(["apply"], [item.action for item in result])
        self.assertEqual(revision, database.ledger)
        self.assertIs(RevisionState.APPLIED, inspect_revision(database, CONFIG, revision).state)
        self.assertEqual([], apply_revisions(database, CONFIG, revision, revision))


class DwsAccountActivityTests(unittest.TestCase):
    def test_existing_activity_table_and_account_survive_partial_upgrade(self):
        previous = "0031_health_reports"
        revision = "0032_account_activity"
        database = FakeDwsDatabase().seed_from_baseline()
        apply_revisions(database, CONFIG, "0001_baseline", previous)
        database.remove_column("p_admin_user", "session_version")
        database.table("p_admin_user").add_row({"id": 12, "username": "alice"})
        saved = {"user_id": 12, "category": "saved", "resource": "report", "resource_id": "3", "sequence_no": 9}
        database.table("p_account_activity").add_row(saved)

        apply_revisions(database, CONFIG, previous, revision)
        self.assertEqual(0, database.table("p_admin_user").rows[0]["session_version"])
        self.assertEqual([saved], database.table("p_account_activity").rows)
        self.assertEqual(revision, database.ledger)

    def test_conflicting_session_version_stops_before_creating_activity(self):
        previous = "0031_health_reports"
        revision = "0032_account_activity"
        database = FakeDwsDatabase().seed_from_baseline()
        apply_revisions(database, CONFIG, "0001_baseline", previous)
        database.remove_table("p_account_activity")
        database.set_default("p_admin_user", "session_version", "1")
        with self.assertRaises(DwsMigrationError):
            apply_revisions(database, CONFIG, previous, revision)
        self.assertEqual(previous, database.ledger)
        self.assertNotIn("p_account_activity", database.tables)

        database.set_default("p_admin_user", "session_version", "0")
        result = apply_revisions(database, CONFIG, previous, revision)
        self.assertEqual(["apply"], [item.action for item in result])
        self.assertIs(RevisionState.APPLIED, inspect_revision(database, CONFIG, revision).state)
        self.assertEqual([], apply_revisions(database, CONFIG, revision, revision))
        database.table("p_account_activity").primary_key = ("user_id",)
        self.assertIs(RevisionState.CONFLICT, inspect_revision(database, CONFIG, revision).state)


class DwsAiCredentialsTests(unittest.TestCase):
    def test_upgrade_creates_empty_store_and_adopts_existing_ciphertext_on_retry(self):
        previous = "0032_account_activity"
        revision = "0033_ai_credentials"
        database = FakeDwsDatabase().seed_from_baseline()
        downgrade_to_prefix(database, REVISION_ORDER[:REVISION_ORDER.index(revision)])
        apply_revisions(database, CONFIG, "0001_baseline", previous)
        self.assertIs(RevisionState.NOT_APPLIED, inspect_revision(database, CONFIG, revision).state)
        result = apply_revisions(database, CONFIG, previous, revision)
        self.assertEqual(["apply"], [item.action for item in result])
        self.assertEqual([], database.table("p_ai_credential").rows)
        row = {"kind": "llm", "ciphertext": "synthetic"}
        database.table("p_ai_credential").add_row(row)
        self.assertEqual([], apply_revisions(database, CONFIG, revision, revision))
        self.assertEqual([row], database.table("p_ai_credential").rows)
        self.assertEqual(revision, database.ledger)

    def test_conflicting_store_stops_without_ledger_advance(self):
        previous = "0032_account_activity"
        revision = "0033_ai_credentials"
        database = FakeDwsDatabase().seed_from_baseline()
        apply_revisions(database, CONFIG, "0001_baseline", previous)
        database.table("p_ai_credential").columns["ciphertext"].type_name = "VARCHAR(32)"
        self.assertIs(RevisionState.CONFLICT, inspect_revision(database, CONFIG, revision).state)
        with self.assertRaises(DwsMigrationError):
            apply_revisions(database, CONFIG, previous, revision)
        self.assertEqual(previous, database.ledger)


class DwsUpstreamIntervalTests(unittest.TestCase):
    def test_partial_upgrade_checks_existing_columns_before_extending_and_preserves_fixed_schedule(self):
        previous, revision = "0033_ai_credentials", "0034_upstream_interval"
        database = FakeDwsDatabase().seed_from_baseline()
        apply_revisions(database, CONFIG, "0001_baseline", previous)
        database.remove_column("p_upstream_system", "unload_interval_minutes")
        database.remove_column("p_upstream_system", "unload_end_time")
        database.table("p_upstream_system").add_row({"system_pk": 7, "unload_count": 1})
        time = {"time_pk": 5, "system_pk": 7, "unload_time": "08:15"}
        database.table("p_upstream_unload_time").add_row(time)
        before = dict(database.table("p_upstream_unload_time").rows[0])
        start = database.table("p_upstream_system").columns["unload_start_time"]
        start.nullable = False
        with self.assertRaises(DwsMigrationError):
            apply_revisions(database, CONFIG, previous, revision)
        self.assertEqual(previous, database.ledger)
        self.assertNotIn("unload_interval_minutes", database.table("p_upstream_system").columns)

        database.table("p_upstream_system").columns["unload_start_time"].nullable = True
        result = apply_revisions(database, CONFIG, previous, revision)
        self.assertEqual(["apply"], [item.action for item in result])
        self.assertIs(RevisionState.APPLIED, inspect_revision(database, CONFIG, revision).state)
        self.assertEqual([], apply_revisions(database, CONFIG, revision, revision))
        self.assertEqual([before], database.table("p_upstream_unload_time").rows)
        row = database.table("p_upstream_system").rows[0]
        self.assertEqual(1, row["unload_count"])
        self.assertIsNone(row["unload_interval_minutes"])
        self.assertIsNone(row["unload_end_time"])


class DwsFailClosedTests(unittest.TestCase):
    def _assert_conflict(self, database, revision, start_revision):
        with self.assertRaises(DwsMigrationError) as error:
            apply_revisions(database, CONFIG, start_revision, repository_head())
        self.assertEqual(revision, error.exception.revision)
        self.assertIn("why unsafe", str(error.exception))
        # The ledger must never advance past the conflicting revision; earlier
        # revisions may legitimately have completed first.
        self.assertIn(database.ledger, (start_revision, *REVISION_ORDER))
        if database.ledger in REVISION_ORDER and revision in REVISION_ORDER:
            self.assertLess(
                REVISION_ORDER.index(database.ledger),
                REVISION_ORDER.index(revision),
            )

    def test_0004_wrong_identity_column_type_fails_closed(self):
        database = FakeDwsDatabase().seed_from_baseline()
        database.table("p_asset_table").columns["external_id"].type_name = "VARCHAR(32)"

        inspection = inspect_revision(
            database, CONFIG, "0004_metadata_ingestion_identity"
        )

        self.assertIs(RevisionState.CONFLICT, inspection.state)
        self.assertIn("external_id type", " ".join(inspection.details))

    def test_0008_wrong_semantic_default_fails_closed(self):
        database = FakeDwsDatabase().seed_from_baseline()
        database.set_default("p_indicator_item", "semantic_state", "ready")

        inspection = inspect_revision(
            database, CONFIG, "0008_indicator_semantic_contract"
        )

        self.assertIs(RevisionState.CONFLICT, inspection.state)
        self.assertIn("semantic_state default", " ".join(inspection.details))

    def test_partial_indicator_columns_fail_closed(self):
        database = FakeDwsDatabase().seed_from_baseline()
        downgrade_to_prefix(database, set(REVISION_ORDER[:6]))
        database.add_column("p_indicator_item", "source_asset_id", "BIGINT")
        database.add_column("p_indicator_item", "result_field_id", "BIGINT")
        database.ledger = "0007_binary_status_contract"

        inspection = inspect_revision(
            database, CONFIG, "0008_indicator_semantic_contract"
        )
        self.assertIs(RevisionState.CONFLICT, inspection.state)
        self.assertIn("partially present", inspection.summary)
        self._assert_conflict(
            database, "0008_indicator_semantic_contract", "0007_binary_status_contract"
        )

    def test_indicator_columns_without_index_fail_closed(self):
        database = FakeDwsDatabase().seed_from_baseline()
        downgrade_to_prefix(database, set(REVISION_ORDER[:6]))
        for column, type_name in (
            ("source_asset_id", "BIGINT"),
            ("result_field_id", "BIGINT"),
            ("aggregation_code", "VARCHAR(32)"),
            ("semantic_state", "VARCHAR(32)"),
        ):
            database.add_column("p_indicator_item", column, type_name)
        semantic_state = database.table("p_indicator_item").columns["semantic_state"]
        semantic_state.default = "candidate"
        semantic_state.nullable = False

        inspection = inspect_revision(
            database, CONFIG, "0008_indicator_semantic_contract"
        )
        self.assertIs(RevisionState.CONFLICT, inspection.state)
        self.assertIn("reference index is missing", inspection.summary)

    def test_0010_with_both_indexes_fail_closed(self):
        database = FakeDwsDatabase().seed_from_baseline()
        downgrade_to_prefix(database, set(REVISION_ORDER[:8]))
        database.add_index(
            "p_field_mapping_table",
            "idx_p_field_mapping_table_uk_01",
            ("upstream_system_id", "source_table_name"),
            unique=True,
        )
        database.add_index(
            "p_field_mapping_table",
            "idx_p_field_mapping_table_identity",
            (
                "upstream_system_id",
                "source_table_name",
                "target_layer_code",
                "target_table_name",
                "load_mode",
            ),
        )
        database.ledger = "0009_upstream_option_contract"

        inspection = inspect_revision(database, CONFIG, "0010_field_mapping_identity")
        self.assertIs(RevisionState.CONFLICT, inspection.state)
        self.assertIn("both the obsolete", inspection.summary)
        self._assert_conflict(
            database, "0010_field_mapping_identity", "0009_upstream_option_contract"
        )

    def test_0007_unknown_status_value_fails_closed(self):
        database = FakeDwsDatabase().seed_from_baseline()
        downgrade_to_prefix(database, set(REVISION_ORDER[:5]))
        database.table("p_manual_code_table").add_row(
            {
                "table_id": 1,
                "table_code": "T1",
                "table_name": "T1",
                "table_style": "enum",
                "status_code": "archived",
            }
        )
        database.ledger = "0005_rbac_persistence"

        inspection = inspect_revision(database, CONFIG, "0007_binary_status_contract")
        self.assertIs(RevisionState.CONFLICT, inspection.state)
        self.assertIn("outside the binary contract", inspection.summary)
        self._assert_conflict(
            database, "0007_binary_status_contract", "0005_rbac_persistence"
        )

    def test_0006_ambiguous_backfill_fails_closed_without_writes(self):
        database = FakeDwsDatabase().seed_from_baseline()
        downgrade_to_prefix(database, set(REVISION_ORDER[:4]))
        database.table("p_data_source").add_row(
            {"source_id": 1, "source_code": "MEM", "source_name": "Member", "source_type": "relational"}
        )
        for system_pk in (101, 102):
            database.table("p_upstream_system").add_row(
                {
                    "system_pk": system_pk,
                    "data_source_id": 1,
                    "system_id": f"up_member_{system_pk}",
                    "system_abbr": "MEM",
                    "system_name": "Member",
                    "db_type": "PostgreSQL",
                    "host_name": "member.demo.invalid",
                    "status_code": "enabled",
                }
            )
        database.table("p_field_mapping_table").add_row(
            {
                "table_pk": 201,
                "data_source_id": 1,
                "upstream_system_id": None,
                "source_table_name": "MEMBER_A",
                "target_layer_code": "DWD",
            }
        )
        database.ledger = "0005_rbac_persistence"

        inspection = inspect_revision(database, CONFIG, "0006_field_mapping_upstream_id")
        self.assertIs(RevisionState.CONFLICT, inspection.state)
        self.assertIn("cannot be backfilled deterministically", inspection.summary)
        self._assert_conflict(
            database, "0006_field_mapping_upstream_id", "0005_rbac_persistence"
        )
        self.assertIsNone(
            database.table("p_field_mapping_table").rows[0]["upstream_system_id"]
        )

    def test_partial_open_module_tables_fail_closed(self):
        database = FakeDwsDatabase().seed_from_baseline()
        downgrade_to_prefix(
            database,
            {"0002_portable_asset_filter", "0003_open_repository_modules"},
        )
        database.add_column("p_asset_table", "catalog_name", "VARCHAR(128)")
        database.ledger = "0003_open_repository_modules"

        inspection = inspect_revision(database, CONFIG, "0004_metadata_ingestion_identity")
        self.assertIs(RevisionState.CONFLICT, inspection.state)
        self.assertIn("partially applied", inspection.summary)

        database = FakeDwsDatabase().seed_from_baseline()
        downgrade_to_prefix(database, set())
        from backend.app.migrations.schema import baseline_schema

        spec = baseline_schema("dws").tables["p_upstream_system"]
        database.tables["p_upstream_system"] = database._table_from_spec(
            "p_upstream_system", spec
        )
        database.ledger = "0002_portable_asset_filter"
        inspection = inspect_revision(database, CONFIG, "0003_open_repository_modules")
        self.assertIs(RevisionState.CONFLICT, inspection.state)
        self.assertIn("partial open repository module", inspection.summary)


class DwsFailureRecoveryTests(unittest.TestCase):
    def test_head_is_not_stamped_when_full_schema_verification_fails(self):
        database = FakeDwsDatabase().seed_from_baseline()
        database.set_default("p_role", "enabled", "N")
        database.ledger_table = True
        database.ledger = "0011_push_job_freq_desc_capacity"

        with self.assertRaises(DwsMigrationError) as error:
            apply_revisions(
                database,
                CONFIG,
                "0011_push_job_freq_desc_capacity",
                repository_head(),
            )

        self.assertEqual(repository_head(), error.exception.revision)
        self.assertIn("full head schema verification failed", str(error.exception))
        self.assertEqual(REVISION_ORDER[-2], database.ledger)
        self.assertEqual(
            (len(DEFAULT_SEARCH_HOT_KEYWORD_SEEDS) + len(plan_example_upgrade([]))),
            len(database.table("p_search_hot_keyword").rows),
        )

    def test_head_stamp_waits_for_all_prior_revision_postconditions(self):
        database = FakeDwsDatabase().seed_from_baseline()
        database.ledger_table = True
        database.ledger = "0011_push_job_freq_desc_capacity"

        with self.assertRaises(DwsMigrationError) as error:
            apply_revisions(
                database, CONFIG, "0011_push_job_freq_desc_capacity", repository_head()
            )

        self.assertEqual("0009_upstream_option_contract", error.exception.revision)
        self.assertIn("post-condition", str(error.exception))
        self.assertEqual(REVISION_ORDER[-2], database.ledger)
        self.assertEqual(
            (len(DEFAULT_SEARCH_HOT_KEYWORD_SEEDS) + len(plan_example_upgrade([]))),
            len(database.table("p_search_hot_keyword").rows),
        )

    def test_ledger_update_failure_keeps_prior_revision_and_retry_adopts_ddl(self):
        database = FakeDwsDatabase().seed_from_baseline()
        downgrade_to_prefix(database, set())
        database.ledger_table = True
        database.ledger = "0001_baseline"
        database.fail_on = "UPDATE dap.alembic_version"

        with self.assertRaises(DwsMigrationError) as error:
            apply_revisions(database, CONFIG, "0001_baseline", repository_head())

        self.assertEqual("0002_portable_asset_filter", error.exception.revision)
        self.assertIn("previous ledger value is intact", str(error.exception))
        self.assertEqual("0001_baseline", database.ledger)
        self.assertIn(
            "idx_p_asset_table_filter", database.table("p_asset_table").indexes
        )

        database.fail_on = None
        results = apply_revisions(database, CONFIG, "0001_baseline", repository_head())

        actions = {result.revision: result.action for result in results}
        self.assertEqual("adopt", actions["0002_portable_asset_filter"])
        filter_creates = [
            sql
            for sql, _ in database.executed
            if sql.startswith("CREATE INDEX idx_p_asset_table_filter")
        ]
        self.assertEqual(1, len(filter_creates))
        self.assertEqual(repository_head(), database.ledger)

    def test_fresh_apply_recovers_empty_ledger_only_after_baseline_verifies(self):
        database = FakeDwsDatabase()
        database.fail_on = "INSERT INTO dap.alembic_version"

        with self.assertRaises(RuntimeError):
            initialize(database, CONFIG, "dws")

        self.assertTrue(database.ledger_table)
        self.assertIsNone(database.ledger)
        self.assertIn("p_asset_table", database.tables)
        database.fail_on = None

        exit_code, output = DwsSchemaMigrateCliTests()._run_cli(
            database, ["apply", "--profile", "dws_test"]
        )

        self.assertEqual(0, exit_code)
        self.assertEqual(repository_head(), database.ledger)
        self.assertIn(f"applied={repository_head()}", output)

    def test_empty_ledger_with_partial_schema_fails_closed(self):
        database = FakeDwsDatabase()
        database.fail_on = "INSERT INTO dap.alembic_version"
        with self.assertRaises(RuntimeError):
            initialize(database, CONFIG, "dws")
        database.fail_on = None
        database.remove_column("p_asset_table", "domain_code")

        with self.assertRaisesRegex(RuntimeError, "Schema verification failed"):
            DwsSchemaMigrateCliTests()._run_cli(
                database, ["apply", "--profile", "dws_test"]
            )

        self.assertIsNone(database.ledger)

    def test_failure_before_0008_index_leaves_ledger_at_0007_and_fails_closed(self):
        database = FakeDwsDatabase().seed_from_baseline()
        downgrade_to_prefix(database, set(REVISION_ORDER[:6]))
        database.ledger = "0007_binary_status_contract"
        database.fail_on = "CREATE INDEX idx_p_indicator_semantic_ref"

        with self.assertRaises(DwsMigrationError) as error:
            apply_revisions(
                database, CONFIG, "0007_binary_status_contract", repository_head()
            )
        self.assertEqual("0008_indicator_semantic_contract", error.exception.revision)
        self.assertEqual("0007_binary_status_contract", database.ledger)
        self.assertIn(
            "source_asset_id", set(database.table("p_indicator_item").columns)
        )
        self.assertNotIn(
            "idx_p_indicator_semantic_ref",
            database.table("p_indicator_item").indexes,
        )

        # The interrupted state is the explicitly unsafe partial shape: retry
        # must fail closed instead of rebuilding the index silently.
        database.fail_on = None
        with self.assertRaises(DwsMigrationError) as retry:
            apply_revisions(
                database, CONFIG, "0007_binary_status_contract", repository_head()
            )
        self.assertEqual("0008_indicator_semantic_contract", retry.exception.revision)
        self.assertIn("reference index is missing", str(retry.exception))
        self.assertEqual("0007_binary_status_contract", database.ledger)

    def test_failure_during_0008_backfill_resumes_safely(self):
        database = FakeDwsDatabase().seed_from_baseline()
        downgrade_to_prefix(database, set(REVISION_ORDER[:6]))
        _seed_legacy_business_rows(database)
        database.ledger = "0007_binary_status_contract"
        database.fail_on = "SET source_asset_id = ?"

        with self.assertRaises(DwsMigrationError):
            apply_revisions(
                database, CONFIG, "0007_binary_status_contract", repository_head()
            )
        self.assertEqual("0007_binary_status_contract", database.ledger)
        self.assertIn(
            "idx_p_indicator_semantic_ref",
            database.table("p_indicator_item").indexes,
        )
        self.assertIsNone(
            database.table("p_indicator_item").rows[0].get("source_asset_id")
        )
        database.fail_on = None
        results = apply_revisions(
            database, CONFIG, "0007_binary_status_contract", repository_head()
        )
        actions = {result.revision: result.action for result in results}
        self.assertEqual("apply", actions["0008_indicator_semantic_contract"])
        self.assertEqual(repository_head(), database.ledger)
        self.assertEqual(
            1, database.table("p_indicator_item").rows[0]["source_asset_id"]
        )
        self.assertEqual(
            11, database.table("p_indicator_item").rows[0]["result_field_id"]
        )

    def test_successful_revision_remains_recorded_when_following_revision_fails(self):
        database = FakeDwsDatabase().seed_from_baseline()
        downgrade_to_prefix(database, set(REVISION_ORDER[:7]))
        database.ledger_table = True
        database.ledger = "0008_indicator_semantic_contract"
        database.fail_on = "CREATE INDEX idx_p_field_mapping_table_identity"

        with self.assertRaises(DwsMigrationError) as error:
            apply_revisions(
                database, CONFIG, "0008_indicator_semantic_contract", repository_head()
            )

        self.assertEqual("0010_field_mapping_identity", error.exception.revision)
        self.assertEqual("0009_upstream_option_contract", database.ledger)
        self.assertTrue(
            any(
                row.get("category_code") == "UPSTREAM_DB_TYPE"
                for row in database.table("p_code_category").rows
            )
        )
        self.assertNotIn(
            "idx_p_field_mapping_table_identity",
            database.table("p_field_mapping_table").indexes,
        )

    def test_post_condition_failure_never_advances_ledger(self):
        database = FakeDwsDatabase().seed_from_baseline()
        downgrade_to_prefix(database, set(REVISION_ORDER[:8]))
        database.ledger = "0009_upstream_option_contract"

        original = dws_revisions.FieldMappingIdentity.inspect

        def broken_inspect(self, ctx):
            inspection = original(self, ctx)
            if inspection.state is RevisionState.APPLIED:
                return dws_revisions.RevisionInspection(
                    self.revision,
                    RevisionState.NOT_APPLIED,
                    "forced post-condition failure",
                )
            return inspection

        with mock.patch.object(
            dws_revisions.FieldMappingIdentity, "inspect", broken_inspect
        ):
            with self.assertRaises(DwsMigrationError) as error:
                apply_revisions(
                    database, CONFIG, "0009_upstream_option_contract", repository_head()
                )
        self.assertEqual("0010_field_mapping_identity", error.exception.revision)
        self.assertIn("ledger was not advanced", str(error.exception))
        self.assertEqual("0009_upstream_option_contract", database.ledger)


class DwsSchemaMigrateCliTests(unittest.TestCase):
    """Exercise the CLI wiring in-process against the DWS simulation."""

    def _run_cli(self, database, argv):
        from backend.scripts import schema_migrate

        output = io.StringIO()
        with mock.patch(
            "app.db.facade.get_db_profile",
            return_value={"type": "gaussdb", "schema": "dap"},
        ), mock.patch(
            "app.db.facade.connect_with_profile", return_value=database
        ), mock.patch(
            "app.authorization.persistence.seed_rbac_for_profile",
            return_value=SimpleNamespace(
                inserted=0,
                roles_inserted=0,
                permissions_inserted=0,
                mappings_inserted=0,
            ),
        ), mock.patch(
            "app.navigation.persistence.seed_menus_for_profile",
            return_value=SimpleNamespace(inserted=0, total=12),
        ), contextlib.redirect_stdout(output):
            exit_code = schema_migrate.main(argv)
        return exit_code, output.getvalue()

    def test_cli_apply_reaches_head_and_prints_last_applied_revision(self):
        database = FakeDwsDatabase()
        exit_code, output = self._run_cli(
            database, ["apply", "--profile", "dws_test"]
        )
        self.assertEqual(0, exit_code)
        self.assertEqual(repository_head(), database.ledger)
        self.assertIn(f"applied={repository_head()}", output)
        self.assertIn("rbac_seed=inserted:0", output)

    def test_cli_repeat_apply_at_head_does_not_duplicate_revision_seeds(self):
        database = FakeDwsDatabase()
        first_exit, _ = self._run_cli(database, ["apply", "--profile", "dws_test"])
        self.assertEqual(0, first_exit)
        before_categories = [dict(row) for row in database.table("p_code_category").rows]
        before_items = [dict(row) for row in database.table("p_code_item").rows]
        before_keywords = [dict(row) for row in database.table("p_search_hot_keyword").rows]

        second_exit, output = self._run_cli(
            database, ["apply", "--profile", "dws_test"]
        )

        self.assertEqual(0, second_exit)
        self.assertIn("applied=-", output)
        self.assertEqual(before_categories, database.table("p_code_category").rows)
        self.assertEqual(before_items, database.table("p_code_item").rows)
        self.assertEqual(before_keywords, database.table("p_search_hot_keyword").rows)

    def test_verify_allows_legitimate_unlinked_indicator_after_backfill(self):
        database = FakeDwsDatabase()
        exit_code, _ = self._run_cli(database, ["apply", "--profile", "dws_test"])
        self.assertEqual(0, exit_code)
        _seed_legacy_business_rows(database, include_upstream=False)
        # A post-migration application write may deliberately leave stable
        # references NULL even when the legacy names resolve uniquely.
        indicator = database.table("p_indicator_item").rows[-1]
        indicator["semantic_state"] = "candidate"
        indicator["source_asset_id"] = None
        indicator["result_field_id"] = None
        self.assertEqual(
            RevisionState.NOT_APPLIED,
            inspect_revision(database, CONFIG, "0008_indicator_semantic_contract").state,
        )
        exit_code, _ = self._run_cli(database, ["verify", "--profile", "dws_test"])
        self.assertEqual(0, exit_code)
        writes_before = len(database.executed)
        exit_code, output = self._run_cli(database, ["apply", "--profile", "dws_test"])
        self.assertEqual(0, exit_code)
        self.assertIn("applied=-", output)
        self.assertIsNone(indicator["source_asset_id"])
        self.assertIsNone(indicator["result_field_id"])
        writes = [
            sql
            for sql, _ in database.executed[writes_before:]
            if sql.lstrip().upper().startswith(
                ("INSERT", "UPDATE", "DELETE", "CREATE", "ALTER", "DROP")
            )
        ]
        self.assertEqual([], writes)

    def test_upgrade_from_0011_allows_legitimate_unlinked_indicator_references(self):
        database = FakeDwsDatabase().seed_from_baseline()
        downgrade_to_prefix(database, set(REVISION_ORDER[:10]))
        _seed_legacy_business_rows(database, include_upstream=False)
        _seed_platform_option_rows(database)
        database.ledger_table = True
        database.ledger = "0011_push_job_freq_desc_capacity"
        indicator = database.table("p_indicator_item").rows[-1]
        indicator["semantic_state"] = "candidate"
        indicator["source_asset_id"] = None
        indicator["result_field_id"] = None

        exit_code, output = self._run_cli(
            database, ["apply", "--profile", "dws_test"]
        )

        self.assertEqual(0, exit_code)
        self.assertIn(f"applied={repository_head()}", output)
        self.assertEqual(repository_head(), database.ledger)
        self.assertIsNone(indicator["source_asset_id"])
        self.assertIsNone(indicator["result_field_id"])
        self.assertEqual(0, self._run_cli(database, ["verify", "--profile", "dws_test"])[0])

    def test_cli_plan_lists_adopt_and_apply_actions(self):
        database = FakeDwsDatabase().seed_from_baseline()
        downgrade_to_prefix(database, set(REVISION_ORDER[:4]))
        database.ledger_table = True
        database.ledger = "0005_rbac_persistence"

        exit_code, output = self._run_cli(
            database, ["plan", "--profile", "dws_test"]
        )
        self.assertEqual(0, exit_code)
        lines = [line for line in output.splitlines() if line]
        # The ledger revision itself is already recorded; the plan starts after it.
        self.assertIn("0006_field_mapping_upstream_id apply", lines)
        self.assertIn("0009_upstream_option_contract apply", lines)
        self.assertIn("0010_field_mapping_identity pending", lines)

    def test_cli_plan_for_nearly_head_reports_adoption(self):
        database = FakeDwsDatabase().seed_from_baseline()
        satisfied = set(REVISION_ORDER) - {"0002_portable_asset_filter"}
        downgrade_to_prefix(database, satisfied)
        database.ledger_table = True
        database.ledger = "0001_baseline"

        exit_code, output = self._run_cli(
            database, ["plan", "--profile", "dws_test"]
        )
        self.assertEqual(0, exit_code)
        lines = [line for line in output.splitlines() if line]
        self.assertIn("0002_portable_asset_filter apply", lines)
        self.assertIn("0003_open_repository_modules adopt", lines)
        self.assertIn("0008_indicator_semantic_contract adopt", lines)
        self.assertIn("0009_upstream_option_contract apply", lines)
        self.assertIn("0010_field_mapping_identity adopt", lines)

    def test_cli_status_reports_head_for_dws(self):
        database = FakeDwsDatabase().seed_from_baseline()
        database.ledger_table = True
        database.ledger = "0005_rbac_persistence"

        exit_code, output = self._run_cli(
            database, ["status", "--profile", "dws_test"]
        )
        self.assertEqual(0, exit_code)
        self.assertIn("dialect=dws", output)
        self.assertIn("revision=0005_rbac_persistence", output)
        self.assertIn(f"head={repository_head()}", output)

    def test_cli_verify_rejects_stale_dws_ledger(self):
        database = FakeDwsDatabase().seed_from_baseline()
        database.ledger_table = True
        database.ledger = "0005_rbac_persistence"

        with self.assertRaisesRegex(RuntimeError, "behind repository head"):
            self._run_cli(database, ["verify", "--profile", "dws_test"])

    def test_verify_checks_every_revision_postcondition_at_head(self):
        database = FakeDwsDatabase()
        exit_code, _ = self._run_cli(database, ["apply", "--profile", "dws_test"])
        self.assertEqual(0, exit_code)
        database.table("p_search_hot_keyword").checks.clear()
        executed_before = len(database.executed)

        with self.assertRaisesRegex(RuntimeError, "post-condition"):
            self._run_cli(database, ["verify", "--profile", "dws_test"])

        writes = [
            sql
            for sql, _ in database.executed[executed_before:]
            if sql.lstrip().upper().startswith(
                ("INSERT", "UPDATE", "DELETE", "CREATE", "ALTER", "DROP")
            )
        ]
        self.assertEqual([], writes)


class DwsUnknownLedgerTests(unittest.TestCase):
    def test_unknown_ledger_revision_fails_closed(self):
        database = FakeDwsDatabase().seed_from_baseline()
        database.ledger_table = True
        database.ledger = "legacy_unknown"
        with self.assertRaises(DwsMigrationError) as error:
            apply_revisions(database, CONFIG, "legacy_unknown", repository_head())
        self.assertIn("not known to this repository", str(error.exception))
        self.assertEqual("legacy_unknown", database.ledger)


if __name__ == "__main__":
    unittest.main()
