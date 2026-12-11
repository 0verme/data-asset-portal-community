"""Regression cases for the retail catalog and its synthetic business definitions."""

import hashlib
import json
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path

from demo.validate_demo_data import contains_sensitive_value, load_datasets, validate_relations
from scripts.retail_eval.catalog import DATASET, load_gold


class RetailIntegrityTests(unittest.TestCase):
    def setUp(self):
        _, self.data = load_datasets()

    def test_missing_or_misparented_contracts_are_rejected(self):
        cases = (
            ("api_assets", lambda rows: rows[0].update(params=[]), "empty params"),
            ("api_assets", lambda rows: rows[0].update(responseFields=[]), "empty responseFields"),
            ("api_assets", lambda rows: rows[0]["params"][0].update(required=False), "optional path"),
            ("api_assets", lambda rows: rows[0]["params"][0].update(name="unknown"), "path template"),
            ("api_assets", lambda rows: rows[0]["relations"][0].update(code="missing"), "invalid relation"),
            ("api_assets", lambda rows: rows[0]["responseFields"][0].update(sourceFields=["DWD_TRADE_ORDER.order_id"]), "response source"),
            ("mappings", lambda rows: rows[0].update(targetLayer="DWS"), "target schema"),
            ("mappings", lambda rows: rows[0].update(upstreamSystemId=1), "upstream"),
            ("mappings", lambda rows: rows[0]["fields"][2].update(target="product_name"), "PIM_SKU.PRODUCT_NAME"),
            ("mappings", lambda rows: rows[1]["fields"][0].update(id=1), "duplicate id"),
            ("indicators", lambda rows: rows[0].update(field="sku_id"), "unresolved source"),
            ("reports", lambda rows: rows[0]["relatedIndicators"][0].update(indicatorId="missing"), "invalid relatedIndicators"),
            ("fields", lambda rows: rows[1]["fields"][0].update(id=1), "duplicate id"),
            ("lineage", lambda rows: rows[0].update(source="missing"), "invalid endpoints"),
            ("lineage", lambda rows: rows[0].update(program=""), "missing fixture program"),
        )
        for file, mutate, reason in cases:
            with self.subTest(file=file, reason=reason):
                _, data = load_datasets()
                mutate(data[file + ".json"])
                self.assertIn(reason, "\n".join(validate_relations(data)))

    def test_seed_shared_program_preserves_pairs_and_rejects_bad_scope(self):
        from backend.app.services.metadata_ingestion_service import MetadataValidationError
        from demo.retail_lineage import SCOPE, lineage_seed_rows

        nodes = {code: dict(externalId=code, name=code, type="table", namespace="dwd",
                            attributes={**SCOPE, "schema": "dwd", "displayName": code})
                 for code in ("A", "B", "X", "Y")}
        facts = [dict(source=src, target=dst, type="business_fact_v1", desc="合成归因",
                      program="FIXTURE_SHARED", programName="共享演示程序")
                 for src, dst in (("A", "X"), ("B", "Y"))]
        snapshot, _, edges = lineage_seed_rows(facts, nodes)
        replay_snapshot, _, replay_edges = lineage_seed_rows(list(reversed(facts)), nodes)
        self.assertEqual(snapshot, replay_snapshot)
        self.assertEqual(edges, replay_edges)
        self.assertEqual({("A", "X"), ("B", "Y")}, {(e[2], e[3]) for e in edges if e[4] == "business_fact_v1"})
        self.assertEqual(6, len(edges))
        nodes["Y"]["attributes"]["sourceProfile"] = "another-fixture"
        with self.assertRaisesRegex(MetadataValidationError, "environment/profile"):
            lineage_seed_rows(facts, nodes)

    def test_sql_binds_catalog_names_and_reports_unsupported_dialect(self):
        item = self.data["indicators.json"][0]
        source = "dws." + item["table"]
        for sql, reason in (
            (f"SELECT COUNT(DISTINCT sku_id) FROM {source}", "no such column: sku_id"),
            ("SELECT SUM(on_sale_count) FROM dwd.DWS_PRODUCT_LISTING_STATUS_DD", "no such table"),
            ("SELECT sku_id FROM dwd.DWD_PRODUCT_SKU", "differ from sources"),
            (f"SELECT vendor_udf(on_sale_count) FROM {source}", "requires manual review"),
            (f'SELECT "unknown_column" FROM {source}', "requires manual review"),
        ):
            with self.subTest(sql=sql):
                item["caliberSql"] = sql
                self.assertIn(reason, "\n".join(validate_relations(self.data)))

    def test_documented_only_mapping_must_match_its_declared_endpoints(self):
        reference = next(item["reference"] for item in self.data["manual_code_governance.json"] if "reference" in item)
        error = "STORE_MARKET_CALENDAR: upstream, data source or lineage mismatch"
        reference["mappingFieldId"] = 50
        self.assertIn(error, validate_relations(self.data))
        reference["mappingFieldId"] = 49
        mapping = next(m for m in self.data["mappings.json"] if m["sourceTable"] == "STORE_MARKET_CALENDAR")
        mapping.update(upstreamSystemId=1, dataSourceId=1)
        self.assertIn(error, validate_relations(self.data))

    def test_original_identities_and_gold_expectations(self):
        plans = self.data["fields.json"]
        old = sorted((f["id"], p["table"], f["name"]) for p in plans for f in p["fields"] if f["id"] <= 251)
        self.assertEqual(list(range(1, 252)), [row[0] for row in old])
        # Ordered (parent table, field name) projection from the retail-v1 acceptance seed.
        payload = json.dumps([row[1:] for row in old], separators=(",", ":"))
        self.assertEqual("cff5ab95634cfbd03301cae314b3f4c52308438583ca15625fdc46c2d693430d",
                         hashlib.sha256(payload.encode()).hexdigest())
        gold, _, _ = load_gold()
        previous = json.loads(Path(DATASET).with_name("retail-v3.json").read_text())
        self.assertEqual(previous["assets"], gold["assets"])
        self.assertEqual((40, 300), (gold["counts"]["table"], gold["counts"]["field"]))
        revised_counts = {"table-count": 40, "domain-count": 8}
        for case in previous["cases"]:
            if case["id"] in revised_counts:
                case["count"]["value"] = revised_counts[case["id"]]
        self.assertEqual(previous["cases"], gold["cases"])

    def test_synthetic_metadata_excludes_credential_values(self):
        self.assertFalse(contains_sensitive_value(self.data))
        self.assertTrue(contains_sensitive_value([{"params": [{"api_key": "example"}]}]))

    def test_calibers_on_small_discriminating_fixtures(self):
        indicators = {i["code"]: i["caliberSql"] for i in self.data["indicators.json"]}
        with closing(sqlite3.connect(":memory:")) as db:
            db.execute("ATTACH ':memory:' AS dws")

            def populate(name, columns, rows):
                db.execute(f"CREATE TABLE dws.{name} ({columns}, dt)")
                params = ", ".join("?" for _ in rows[0])
                db.executemany(f"INSERT INTO dws.{name} VALUES ({params}, 'test-day')", rows)

            populate("DWS_PRODUCT_LISTING_STATUS_DD", "listing_status, on_sale_count", [("ON_SALE", 4), ("OFF_SHELF", 0)])
            populate("DWS_PRODUCT_SKU_DETAIL_DI", "sku_id, sales_qty, listing_status",
                     [(1, 6, "ON_SALE"), (2, 0, "ON_SALE"), (3, 4, "OFF_SHELF")])
            populate("DWS_SERVICE_RETURN_REQUEST_DI", "return_qty, return_status, return_amount",
                     [(1, "APPROVED", 20), (2, "REFUNDED", 40), (6, "REJECTED", 0)])
            populate("DWS_FULFILLMENT_DELIVERY_STAT_1D", "on_time_count, delivered_package_count, package_count",
                     [(8, 10, 25), (1, 2, 3)])
            populate("DWS_MARKETING_CONVERSION_STAT_1D", "order_count, click_count", [(2, 10), (8, 30)])
            populate("DWS_STORE_TARGET_PROGRESS_1D", "actual_amount, target_amount", [(80, 100), (220, 300)])
            populate("DWS_TRADE_SALES_STAT_1D", "gross_sales_amount, sales_amount", [(120, 100), (180, 140)])
            populate("DWS_FULFILLMENT_ROUTE_EVENT_DI", "package_id, exception_flag", [(1, True), (1, True), (2, False)])
            populate("DWS_SERVICE_REVIEW_DI", "rating_score, valid_review", [(1, True), (3, True), (5, False)])
            populate("DWS_INVENTORY_STOCK_SNAP_DD", "sku_id, available_qty, listing_status",
                     [(1, 0, "ON_SALE"), (1, -1, "ON_SALE"), (2, 0, "OFF_SHELF")])
            for code, expected in {"PRD00001": 4, "PRD00002": .25, "SVC00002": .3, "FUL00002": .75,
                                   "MKT00003": .25, "STR00002": .75, "ORD00001": 300, "FUL00004": 1,
                                   "SVC00005": 2, "INV00002": 1}.items():
                with self.subTest(code=code):
                    self.assertEqual(expected, db.execute(indicators[code].replace("${biz_date}", "test-day")).fetchone()[0])
            db.execute("DELETE FROM dws.DWS_PRODUCT_LISTING_STATUS_DD")
            self.assertIsNone(db.execute(indicators["PRD00002"].replace("${biz_date}", "test-day")).fetchone()[0])
