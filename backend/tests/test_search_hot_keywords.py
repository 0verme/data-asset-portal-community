from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from sqlalchemy import create_engine, func, insert, select
from sqlalchemy.exc import IntegrityError

from backend.app.db.metadata import LOGICAL_SCHEMA
from backend.app.contracts.recommendation_groups import default_recommendation_groups
from backend.app.db.tables import code_category, code_item, search_hot_keyword
from backend.app.migrations.search_hot_keyword_seed import plan_search_hot_keyword_seed
from backend.app.repositories.search_hot_keyword_repository import (
    SearchHotKeywordRepository,
)
from backend.app.services.search_hot_keyword_service import (
    SearchHotKeywordAlreadyExistsError,
    SearchHotKeywordNotFoundError,
    SearchHotKeywordService,
    SearchHotKeywordValidationError,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
MIGRATE = REPO_ROOT / "backend" / "scripts" / "schema_migrate.py"
PREVIOUS_REVISION = "0011_push_job_freq_desc_capacity"


class _SqliteCoreAccess:
    def __init__(self, connection):
        self.connection = connection

    def fetch_rows(self, statement):
        return [dict(row._mapping) for row in self.connection.execute(statement)]

    def next_pk(self, table, column):
        return self.connection.scalar(select(func.coalesce(func.max(column), 0) + 1).select_from(table))

    def execute_statements(self, statements):
        total = 0
        for statement in statements:
            result = self.connection.execute(statement)
            total += int(getattr(result, "rowcount", 0) or 0)
        self.connection.commit()
        return total


class SearchHotKeywordRepositoryTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite://")
        self.connection = self.engine.connect().execution_options(
            schema_translate_map={LOGICAL_SCHEMA: None}
        )
        for table in (code_category, code_item, search_hot_keyword):
            table.create(self.connection)
        self.repository = SearchHotKeywordRepository(_SqliteCoreAccess(self.connection))
        self.service = SearchHotKeywordService(self.repository)

    def tearDown(self):
        self.connection.close()
        self.engine.dispose()

    def _insert(self, **values):
        defaults = {
            "created_at": datetime(2026, 1, 1),
            "updated_at": datetime(2026, 1, 1),
        }
        defaults.update(values)
        self.connection.execute(insert(search_hot_keyword).values(**defaults))

    def test_enabled_rows_are_sorted_by_order_then_id_and_disabled_rows_are_hidden(self):
        self._insert(id=12, keyword="同序后", category="all", sort_order=10, enabled="Y")
        self._insert(id=3, keyword="同序先", category="all", sort_order=10, enabled="Y")
        self._insert(id=1, keyword="靠后", category="all", sort_order=20, enabled="Y")
        self._insert(id=2, keyword="已停用", category="all", sort_order=0, enabled="N")

        items = self.service.get_hot_keywords()

        self.assertEqual(
            ["同序先", "同序后", "靠后"],
            [item["keyword"] for item in items],
        )
        self.assertEqual([3, 12, 1], [item["id"] for item in items])
        self.assertEqual(
            {"id", "keyword", "category", "sortOrder"},
            set(items[0]),
        )

    def test_empty_table_returns_an_empty_list(self):
        self.assertEqual([], self.service.get_hot_keywords())

    def test_same_keyword_can_be_reused_by_category_but_not_duplicated_within_one_category(self):
        self._insert(id=1, keyword="资产", category="asset", sort_order=10, enabled="Y")
        self.connection.commit()

        with self.assertRaises(IntegrityError):
            self._insert(id=2, keyword="资产", category="asset", sort_order=20, enabled="Y")
        self.connection.rollback()

        self._insert(id=3, keyword="资产", category="field", sort_order=30, enabled="Y")
        self.connection.commit()
        self.assertEqual(
            ["资产", "资产"],
            [item["keyword"] for item in self.service.get_hot_keywords()],
        )

    def test_keyword_must_not_be_empty_and_long_boundary_values_are_supported(self):
        with self.assertRaises(IntegrityError):
            self._insert(id=1, keyword="", category="all", sort_order=10, enabled="Y")
        self.connection.rollback()

        keyword = "长" * 255
        self._insert(id=2, keyword=keyword, category="all", sort_order=10, enabled="Y")
        self.connection.commit()
        self.assertEqual(keyword, self.service.get_hot_keywords()[0]["keyword"])

    def test_admin_crud_and_ai_example_seeding_share_p_search_hot_keyword(self):
        self._insert(id=1, keyword="资产", category="all", sort_order=10, enabled="Y")
        self.connection.commit()

        admin_items = self.service.restore_defaults("ai_example")
        ai_items = [item for item in admin_items if item["category"] == "ai_example"]
        hot_items = [item for item in admin_items if item["category"] != "ai_example"]
        self.assertEqual(5, len(ai_items))
        self.assertEqual(1, len(hot_items))

        created_ai = self.service.create_item(
            {
                "keyword": "月度GMV口径怎么算？",
                "category": "ai_example",
                "sortOrder": 5,
                "enabled": "Y",
            }
        )
        self.assertEqual("ai_example", created_ai["category"])
        self.assertEqual("ai_example", created_ai["itemType"])
        self.assertEqual(5, created_ai["sortOrder"])

        with self.assertRaises(SearchHotKeywordAlreadyExistsError):
            self.service.create_item(
                {
                    "keyword": "月度GMV口径怎么算？",
                    "category": "ai_example",
                    "sortOrder": 15,
                }
            )

        with self.assertRaises(SearchHotKeywordValidationError):
            self.service.create_item({"keyword": "测试", "category": "invalid_cat"})

        updated = self.service.update_item(
            created_ai["id"],
            {
                "keyword": "季度GMV口径怎么算？",
                "category": "ai_example",
                "sortOrder": 12,
                "enabled": "N",
            },
        )
        self.assertEqual("季度GMV口径怎么算？", updated["keyword"])
        self.assertEqual("N", updated["enabled"])
        self.assertEqual("disabled", updated["status"])

        toggled = self.service.update_item_status(created_ai["id"], {"status": "enabled"})
        self.assertEqual("Y", toggled["enabled"])

        self.service.delete_item(created_ai["id"])
        with self.assertRaises(SearchHotKeywordNotFoundError):
            self.service.delete_item(created_ai["id"])

        restored = self.service.restore_defaults("all")
        self.assertGreaterEqual(len(restored), 8)


    def test_each_type_crud_conversion_and_audit(self):
        with patch.object(self.service, "_audit", wraps=self.service._audit) as audit:
            for source in ("ai_example", "indicator_development", "metric"):
                item = self.service.create_item({"keyword": "共同内容", "category": source})
                for target in ("metric", "ai_example", "indicator_development"):
                    item = self.service.update_item(item["id"], {"category": target, "sortOrder": -7})
                    self.assertEqual("hot_keyword" if target == "metric" else target, item["itemType"])
                    self.assertEqual(-7, item["sortOrder"])
                    self.service.update_item_status(item["id"], False)
                    self.assertEqual([], self.service.get_hot_keywords())
                    self.service.update_item_status(item["id"], True)
                    self.assertEqual(target, self.service.get_hot_keywords()[0]["category"])
                self.service.delete_item(item["id"])
            self.assertTrue(all(call.kwargs["module_name"] == "首页推荐配置" for call in audit.call_args_list))
            self.assertEqual(33, audit.call_count)

    def test_scoped_restore_and_restart_preserve_choices(self):
        items = self.service.restore_defaults("indicator_development")
        self.assertEqual({"indicator_development"}, {item["itemType"] for item in items})
        kept = self.service.update_item(items[0]["id"], {"sortOrder": -99, "status": "disabled"})
        self.service.delete_item(items[1]["id"])
        self.service.restore_defaults("ai_example")
        restored = self.service.restore_defaults("all")
        self.assertEqual(13, len(restored))
        self.assertEqual(kept, restored[0])
        self.assertEqual(restored, self.service.restore_defaults("all"))
        for item in restored:
            if item["itemType"] != "hot_keyword":
                self.service.delete_item(item["id"])
        restarted = SearchHotKeywordService(self.repository)
        self.assertEqual({"hot_keyword"}, {item["itemType"] for item in restarted.list_admin_items()})
        for payload in ({"category": "bad"}, {"itemType": "bad"},
                        {"itemType": "hot_keyword", "category": "indicator_development"}):
            with self.assertRaises(SearchHotKeywordValidationError):
                restarted.create_item({"keyword": "目标", **payload})
        with self.assertRaises(SearchHotKeywordValidationError):
            restarted.restore_defaults("bad")

    def test_group_settings_preserve_items_and_restore_defaults(self):
        default = default_recommendation_groups()
        self.assertEqual(default, self.service.get_groups())
        self.assertEqual([], self.repository.group_settings())
        item = self.service.create_item({
            "keyword": "Custom", "category": "ai_example", "sortOrder": -5, "enabled": False,
        })
        groups = [
            {**default[2], "sortOrder": 5, "visible": False},
            {**default[0], "sortOrder": 12, "visible": False},
            default[1],
        ]
        self.assertEqual(groups, self.service.update_groups(groups[::-1], system_actor="test"))
        self.assertEqual(groups, SearchHotKeywordService(self.repository).get_groups())
        self.assertEqual([item], self.service.list_admin_items())
        self.assertEqual(6, len(self.service.restore_defaults("ai_example", system_actor="test")))
        self.assertEqual(default, self.service.get_groups())
        self.assertEqual(item, self.service.list_admin_items()[0])

    def test_group_settings_reject_invalid_batch_without_mutating_state(self):
        defaults = default_recommendation_groups()
        for payload in (
            defaults[:-1],
            defaults[:-1] + [defaults[0]],
            defaults[:-1] + [{**defaults[2], "itemType": "all"}],
            defaults[:-1] + [{**defaults[2], "sortOrder": defaults[0]["sortOrder"]}],
            defaults[:-1] + [{**defaults[2], "sortOrder": 1.5}],
            defaults[:-1] + [{**defaults[2], "sortOrder": True}],
            defaults[:-1] + [{**defaults[2], "sortOrder": -5}],
            defaults[:-1] + [{**defaults[2], "visible": "false"}],
            defaults[:-1] + [{**defaults[2], "extra": 1}],
        ):
            with self.subTest(payload=payload), self.assertRaises(SearchHotKeywordValidationError):
                self.service.update_groups(payload, system_actor="test")
        self.assertEqual(defaults, self.service.get_groups())
        self.assertEqual([], self.repository.group_settings())


class SearchHotKeywordSeedPlanTests(unittest.TestCase):
    def test_seed_is_additive_and_preserves_disabled_customization(self):
        plan = plan_search_hot_keyword_seed(
            [
                {"id": 41, "keyword": "订单", "category": "all", "enabled": "N"},
                {"id": 90, "keyword": "业务自定义", "category": "asset", "enabled": "Y"},
            ]
        )

        self.assertEqual(["会员", "库存", "销售额", "商品"], [item["keyword"] for item in plan])
        self.assertEqual([91, 92, 93, 94], [item["id"] for item in plan])
        self.assertTrue(all(item["enabled"] == "Y" for item in plan))


class SearchHotKeywordMigrationTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(prefix="search-hot-keywords-321-")
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.database = self.root / "portal.sqlite"
        self.config = self.root / "database.yaml"
        self.config.write_text(
            "profiles:\n  hot_keywords_test:\n    type: sqlite\n"
            f"    database: {self.database.as_posix()}\n",
            encoding="utf-8",
        )
        self.profile_config = {"type": "sqlite", "database": str(self.database)}

    def _run_apply(self):
        environment = dict(os.environ)
        environment["APP_SECRET_KEY"] = "search-hot-keyword-test-secret"
        environment["ASSET_DB_CONFIG_PATH"] = str(self.config)
        environment["ASSET_DB_PROFILE"] = "hot_keywords_test"
        return subprocess.run(
            [
                sys.executable,
                str(MIGRATE),
                "apply",
                "--profile",
                "hot_keywords_test",
                "--config",
                str(self.config),
            ],
            cwd=REPO_ROOT,
            env=environment,
            capture_output=True,
            text=True,
            timeout=180,
        )

    def _rows(self):
        from backend.app.db.sqlite_adapter import connect

        connection = connect(self.profile_config)
        try:
            return connection.execute(
                "SELECT id, keyword, category, sort_order, enabled "
                "FROM dwp.p_search_hot_keyword ORDER BY sort_order, id"
            ).fetchall()
        finally:
            connection.close()

    def test_fresh_sqlite_apply_seeds_neutral_defaults_idempotently(self):
        result = self._run_apply()
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual(
            [
                ("订单", "all", 10),
                ("会员", "all", 20),
                ("库存", "all", 30),
                ("销售额", "all", 40),
                ("商品", "all", 50),
            ],
            [(row[1], row[2], row[3]) for row in self._rows() if row[2] == "all"],
        )

        repeated = self._run_apply()
        self.assertEqual(0, repeated.returncode, repeated.stderr)
        self.assertEqual(13, len(self._rows()))

    def test_previous_head_upgrade_preserves_partial_groups_and_disabled_rows(self):
        self.assertEqual(0, self._run_apply().returncode)
        from backend.app.db.sqlite_adapter import connect
        connection = connect(self.profile_config)
        try:
            connection.execute("DELETE FROM dwp.p_search_hot_keyword WHERE category = 'indicator_development'")
            connection.execute("DELETE FROM dwp.p_search_hot_keyword WHERE category = 'ai_example' AND sort_order > 10")
            connection.execute("UPDATE dwp.p_search_hot_keyword SET sort_order=-8, enabled='N' WHERE category='ai_example'")
            connection.execute("UPDATE dwp.alembic_version SET version_num='0021_lineage_coverage'")
            connection.commit()
        finally:
            connection.close()
        before = self._rows()
        self.assertEqual(0, self._run_apply().returncode)
        after = self._rows()
        self.assertEqual(before, [row for row in after if row[2] != "indicator_development"])
        self.assertEqual(3, len(after) - len(before))
        self.assertEqual(0, self._run_apply().returncode)
        self.assertEqual(after, self._rows())

    def test_0011_sqlite_upgrade_creates_a_missing_table_and_seeds_it(self):
        initial = self._run_apply()
        self.assertEqual(0, initial.returncode, initial.stderr)

        from backend.app.db.sqlite_adapter import connect

        connection = connect(self.profile_config)
        try:
            connection.execute("DROP TABLE dwp.p_search_hot_keyword")
            connection.execute(
                "UPDATE dwp.alembic_version SET version_num = ?",
                (PREVIOUS_REVISION,),
            )
            connection.commit()
        finally:
            connection.close()

        upgraded = self._run_apply()
        self.assertEqual(0, upgraded.returncode, upgraded.stderr)
        self.assertEqual(13, len(self._rows()))


if __name__ == "__main__":
    unittest.main()
