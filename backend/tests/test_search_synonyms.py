"""Regression tests for #670: search synonym/alias expansion and non-empty default hot keywords."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend.app.db.facade import clear_engine_cache, connect_with_profile
from backend.app.migrations.schema import initialize
from backend.app.migrations.search_hot_keyword_seed import DEFAULT_SEARCH_HOT_KEYWORD_SEEDS
from backend.app.services.search_provider import KeywordSearchProvider
from backend.app.services.search_synonyms import expand_search_query
from demo.seed_sqlite import seed


class SearchSynonymsAndHotKeywordsTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory(prefix="dap-search-synonyms-")
        self.addCleanup(self.temp_dir.cleanup)
        self.database = Path(self.temp_dir.name) / "community.sqlite"
        self.config_path = Path(self.temp_dir.name) / "database.yaml"
        self.config_path.write_text(
            "profiles:\n"
            "  search_synonym_test:\n"
            "    type: sqlite\n"
            f"    database: '{self.database.as_posix()}'\n",
            encoding="utf-8",
        )
        self.env = patch.dict(
            os.environ,
            {
                "ASSET_DB_CONFIG_PATH": str(self.config_path),
                "ASSET_DB_PROFILE": "search_synonym_test",
                "APP_ENV": "production",
                "APP_SECRET_KEY": os.urandom(24).hex(),
            },
            clear=False,
        )
        self.env.start()
        self.addCleanup(self.env.stop)
        self.addCleanup(clear_engine_cache)
        connection = connect_with_profile("search_synonym_test")
        try:
            initialize(connection, {"type": "sqlite", "database": str(self.database)}, "sqlite")
        finally:
            if connection is not None:
                connection.close()
        seed(self.database)
        self.provider = KeywordSearchProvider()

    def test_expand_search_query_covers_generic_synonyms_and_aliases(self):
        user_exp = expand_search_query("用户")
        self.assertIsNotNone(user_exp)
        self.assertEqual("synonym", user_exp.kind)
        self.assertIn("会员", user_exp.terms)

        gmv_exp = expand_search_query("GMV")
        self.assertIsNotNone(gmv_exp)
        self.assertEqual("alias", gmv_exp.kind)
        self.assertIn("销售额", gmv_exp.terms)

        self.assertIsNone(expand_search_query("不存在的专有词"))

    def test_local_ask_does_not_expand_a_portal_alias(self):
        from backend.app.services.retrieval_provider import LocalSearchProvider

        provider = LocalSearchProvider(self.provider, lambda *_args, **_kwargs: [])
        with patch("backend.app.services.search_provider.expand_search_query", wraps=expand_search_query) as expand:
            result = provider.recommend("成交额", profile="strict")
            self.assertEqual(result.status, "available")
            self.assertEqual(result.recommendations, [])
            expand.assert_not_called()
            self.assertGreater(self.provider.search("成交额")["total"], 0)
            expand.assert_called_once_with("成交额")

    def test_search_alias_expansion_fills_gap_when_exact_term_absent(self):
        # "GMV" now appears verbatim in the retail demo catalog, so the exact pass
        # already returns hits and expansion is (by design) skipped. Use a
        # vocabulary alias that the corpus does not contain to exercise the
        # expansion fallback.
        result = self.provider.search("成交额", scope="all", limit=10)
        self.assertGreater(result["total"], 0)
        self.assertEqual("成交额", result.get("expandedFrom"))
        self.assertTrue(result.get("expandedTerms"))
        all_items = [item for group in result["groups"] for item in group["items"]]
        self.assertTrue(
            any(
                any(m["label"] == "别名扩展" for m in item.get("matchedFields", []))
                for item in all_items
            )
        )

    def test_search_synonym_expansion_fills_gap_when_exact_term_absent(self):
        # "用户" now appears verbatim in the retail demo catalog; "存货" is a
        # synonym-group member the corpus does not contain.
        result = self.provider.search("存货", scope="all", limit=10)
        self.assertGreater(result["total"], 0)
        self.assertEqual("存货", result.get("expandedFrom"))
        self.assertIn("库存", result.get("expandedTerms", []))
        all_items = [item for group in result["groups"] for item in group["items"]]
        self.assertTrue(
            any(
                any(m["label"] == "同义词扩展" for m in item.get("matchedFields", []))
                for item in all_items
            )
        )

    def test_exact_search_does_not_regress_or_trigger_expansion(self):
        result = self.provider.search("订单", scope="all", limit=10)
        self.assertGreaterEqual(result["total"], 20)
        self.assertNotIn("expandedFrom", result)
        field_only = self.provider.search("订单", scope="field", limit=10)
        self.assertGreater(field_only["total"], 0)
        self.assertEqual(["field"], [group["type"] for group in field_only["groups"]])

    def test_every_default_hot_keyword_returns_positive_results(self):
        self.assertTrue(DEFAULT_SEARCH_HOT_KEYWORD_SEEDS)
        for seed_item in DEFAULT_SEARCH_HOT_KEYWORD_SEEDS:
            keyword = seed_item["keyword"]
            result = self.provider.search(keyword, scope="all", limit=5)
            self.assertGreater(
                result["total"],
                0,
                f"default hot keyword '{keyword}' returned 0 results",
            )


if __name__ == "__main__":
    unittest.main()
