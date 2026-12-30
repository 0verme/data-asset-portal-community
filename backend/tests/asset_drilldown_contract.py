"""Asset keyword pages, with the real catalog on every supported CI database."""
from __future__ import annotations

import os
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import update
from sqlalchemy.sql import visitors
from sqlalchemy.sql.selectable import Exists

from backend.app.authorization.core import AuthorizationService
from backend.app.db.core import execute_statements_core
from backend.app.db.facade import database_transaction
from backend.app.db.tables import asset_field, asset_table
from backend.app.fastapi_app import create_fastapi_app
from backend.app.services.assets_service import AssetsService


class AssetDrilldownContract:
    def _drilldown_catalog(self):
        self.drill_layer = self.prefix.replace("_", "Z")
        a, b = self.asset_ids
        first, second, deleted = self.field_ids
        with database_transaction():
            execute_statements_core(self.profile, [
                update(asset_table).where(asset_table.c.asset_id == key).values(
                    layer_code=self.drill_layer, owner_name=owner, schema_name=schema, table_cn_name=label,
                ) for key, owner, schema, label in (
                    (a, "two", "second", r"other %_! \a~b"),
                    (b, "one", "first", "member xy!"),
                )
            ] + [
                update(asset_field).where(asset_field.c.field_id == key).values(
                    field_order=1, field_name="common", field_cn_name=label, field_desc=description,
                    is_deleted="Y" if key == deleted else "N",
                ) for key, label, description in (
                    (first, "\t\u3000", "  customer  "),
                    (second, "会员", "alias"),
                    (deleted, "removed", "客户"),
                )
            ])

    def test_asset_drilldown_expansion_paginates_the_union_once(self):
        self._drilldown_catalog()
        service = AssetsService()
        client = TestClient(create_fastapi_app(
            assets_service_instance=service, identity_resolver=lambda _request: None,
            authorization_service_instance=AuthorizationService(),
        ))
        options = dict(keyword="客户", layer=self.drill_layer, pageSize=1, summary=True)
        with client:
            def get(**params):
                response = client.get("/api/assets/tables", params={**options, **params})
                self.assertEqual(200, response.status_code)
                return response.json()

            for extra in ({}, {"keywordMode": "unknown", "terms": "member"}):
                self.assertEqual(0, get(**extra)["total"])
            reads = []
            fetch = service._fetch_rows

            def record(statement):
                rows = fetch(statement)
                reads.append((statement, len(rows)))
                return rows

            with patch.object(service, "_fetch_rows", side_effect=record):
                for page, expected in enumerate(([self.asset_ids[0]], [self.asset_ids[1]], []), 1):
                    reads.clear()
                    self.executed_sql.clear()
                    data = get(page=page, keywordMode="expanded")
                    self.assertEqual((2, page, 1), (data["total"], data["page"], data["pageSize"]))
                    self.assertEqual(expected, [item["assetId"] for item in data["items"]])
                    self.assertEqual(2, len(self.executed_sql))  # Domain dictionary and one page.
                    self.assertEqual(2, len(reads))
                    query, fetched = reads[-1]
                    self.assertLessEqual(fetched, 1)
                    # The select list and JOIN can refer to the same subquery.
                    predicates = {id(node) for node in visitors.iterate(query) if isinstance(node, Exists)}
                    self.assertEqual(1, len(predicates))
                    statement = self.executed_sql[-1][0].upper()
                    self.assertEqual(1, statement.count("EXISTS"))
                    if self.provider == "postgres":
                        self.assertIn("LIKE ANY", statement)
                    if expected:
                        self.assertEqual(2 if page == 1 else 0, data["items"][0]["fieldCount"])
                        self.assertEqual([], data["items"][0]["fields"])
            full = get(keywordMode="expanded", summary=False, pageSize=20)
            self.assertEqual(self.asset_ids, [item["assetId"] for item in full["items"]])
            self.assertEqual([2, 0], [len(item["fields"]) for item in full["items"]])

    def test_asset_drilldown_literal_patterns_and_ordered_field_preview(self):
        self._drilldown_catalog()
        service = AssetsService()
        for word, count in (
            ("%", 1), ("_", 2), ("_!", 1), ("!", 2), ("%_!", 1), ("~", 1), ("\\", 1), ("removed", 0),
        ):
            with self.subTest(word=word):
                page = service.get_asset_table_page(layer=self.drill_layer, keyword=word)
                self.assertEqual(count, page["total"])
                self.assertEqual(self.asset_ids[:count], [item["assetId"] for item in page["items"]])
        self.executed_sql.clear()
        row = service.get_asset_table_page(layer=self.drill_layer, keyword="common")["items"][0]
        self.assertEqual("common customer", row["_fieldMatch"])
        # PostgreSQL generic plans can evaluate LIKE_ESCAPE for every row.
        # A literal without a wildcard, escape character or backslash needs no conversion.
        self.assertNotIn(" ESCAPE ", self.executed_sql[-1][0].upper())

    def test_asset_drilldown_overflow_does_not_repeat_field_search(self):
        self._drilldown_catalog()
        service = AssetsService()
        for word, count in ((self.live_name, 2), ("common", 1), ("missing", 0)):
            for page in (3, 2**65):
                with self.subTest(word=word, page=page):
                    self.executed_sql.clear()
                    data = service.get_asset_table_page(
                        page=page, page_size=1, layer=self.drill_layer, keyword=word, order_by="domain desc",
                    )
                    self.assertEqual(([], page, count), (data["items"], data["page"], data["total"]))
                    self.assertEqual(2, len(self.executed_sql))
                    self.assertEqual([], service.get_asset_tables(
                        page=page, page_size=1, layer=self.drill_layer, keyword=word,
                    ))

    def test_asset_drilldown_visibility_controls_filters_sort_and_output(self):
        self._drilldown_catalog()
        app = create_fastapi_app(
            assets_service_instance=AssetsService(), identity_resolver=lambda _request: None,
            authorization_service_instance=AuthorizationService(),
        )
        with TestClient(app) as client:
            for strict in (False, True):
                for summary in (False, True):
                    with patch.dict(os.environ, {"PUBLIC_CATALOG_PROFILE": "strict" if strict else "internal"}):
                        def rows(**filters):
                            response = client.get("/api/assets/tables", params={
                                "layer": self.drill_layer, "summary": summary, **filters,
                            })
                            self.assertEqual(200, response.status_code)
                            data = response.json()
                            if summary:
                                self.assertEqual(len(data["items"]), data["total"])
                            for item in data["items"]:
                                self.assertEqual(strict, not (item.get("owner") or item.get("schema")))
                                self.assertEqual(2 if item["assetId"] == self.asset_ids[0] else 0, item["fieldCount"])
                            return [row["assetId"] for row in data["items"]]

                        for key, value in (("owner", "one"), ("schema", "first")):
                            expected = [] if strict else self.asset_ids[1:]
                            self.assertEqual(expected, rows(keyword=value))
                            self.assertEqual(expected, rows(**{key: value}))
                            for alias in (key, key + "_name"):
                                self.assertEqual(
                                    self.asset_ids if strict else self.asset_ids[::-1],
                                    rows(orderBy=alias.upper() + " asc"),
                                )

    def test_asset_drilldown_uses_visible_text_for_counts_and_evidence(self):
        self._drilldown_catalog()
        visible, host, path = (self.drill_layer + word for word in ("public", "host", "path"))
        hidden = self.drill_layer + "account"
        with database_transaction():
            execute_statements_core(self.profile, [
                update(asset_table).where(asset_table.c.asset_id.in_(self.asset_ids)).values(
                    table_cn_name="catalog", table_desc=f"{visible} host={host} https://{hidden}@{host}.invalid",
                    cycle_desc="salesXamount",
                ),
                update(asset_table).where(asset_table.c.asset_id == self.asset_ids[0]).values(
                    cycle_desc="sales_amount",
                ),
                update(asset_field).where(asset_field.c.field_id.in_(self.field_ids)).values(
                    field_cn_name="", field_desc=f"path={path} host=member",
                ),
                update(asset_field).where(asset_field.c.field_id == self.field_ids[1]).values(
                    field_desc=f"{visible} path={path} host=member",
                ),
            ])
        client = TestClient(create_fastapi_app(
            assets_service_instance=AssetsService(), identity_resolver=lambda _request: None,
            authorization_service_instance=AuthorizationService(),
        ))
        self.addCleanup(client.close)

        def warehouse(word, profile, **extra):
            with patch.dict(os.environ, {"PUBLIC_CATALOG_PROFILE": profile}):
                response = client.get("/api/assets/tables", params={
                    "layer": self.drill_layer, "keyword": word, "summary": True, **extra,
                })
            self.assertEqual(200, response.status_code)
            return response.json()

        for profile in ("strict", "internal"):
            for word, count in ((host, 0 if profile == "strict" else 2), (path, 0), (hidden, 0), (visible, 2)):
                with self.subTest(profile=profile, word=word, route="search"):
                    result, _ = self._keyword(word, "asset", profile=profile)
                    self.assertEqual(count, result["total"])
                    if word == visible:
                        item = result["groups"][0]["items"][0]
                        fields = [x for x in item["matchedFields"] if x["label"] == "字段"]
                        self.assertEqual(1, len(fields))
                        self.assertIn(visible, fields[0]["value"])
                        self.assertNotIn(path, str(item))
                with self.subTest(profile=profile, word=word, route="warehouse"):
                    page = warehouse(word, profile)
                    self.assertEqual(count, page["total"])
                    self.assertNotIn(hidden, str(page))
                    self.assertNotIn(path, str(page))
            expected = int(profile == "internal")
            with self.subTest(profile=profile, expanded="search"):
                result, _ = self._keyword(
                    self.drill_layer + "unused", "asset", terms=(path, host), profile=profile,
                )
                self.assertEqual(expected * 2, result["total"])
                self.assertNotIn(path, result.get("expandedTerms", []))
            with self.subTest(profile=profile, expanded="warehouse"):
                self.assertEqual(expected, warehouse("客户", profile, keywordMode="expanded")["total"])
            with self.subTest(profile=profile, expanded="literal alias"):
                aliases = warehouse("gmv", profile, keywordMode="expanded")
                self.assertEqual(1, aliases["total"])
                self.assertEqual(self.asset_ids[0], aliases["items"][0]["assetId"])
