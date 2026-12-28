"""Exercise the DAP relationship checks independently of candidate discovery."""

import json
import sqlite3
import unittest
from contextlib import closing

from backend.app.contracts.ai_ask import AiAskCandidate
from backend.app.db.facade import get_db_profile
from backend.app.services.ai_ask_service import local_retrieval_provider
from backend.app.services.answer_evidence import RegisteredEdges, answer_scope, identity
from scripts.retail_eval.catalog import load_gold
from scripts.retail_eval.fixtures import sqlite_catalog


class RetailRegisteredTraceTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(sqlite_catalog())
        self.db = self.enterContext(closing(sqlite3.connect(get_db_profile("retail_eval")["database"])))
        gold = load_gold()[0]
        case = next(c for c in gold["cases"] if c["id"] == "daily-gmv-lineage")
        self.queries = case["questions"]
        self.refs = {gold["assets"][key]["assetType"]: gold["assets"][key] for key in case["assets"]}
        self.report = self.refs["report"]["assetId"]
        self.metric = self.refs["indicator"]["assetId"]
        self.table = self.refs["table"]["assetId"]
        self.field = self.refs["field"]["fieldId"]
        # Hold the same four candidates fixed, even when a relationship disappears.
        self.nodes = [
            AiAskCandidate(
                assetType=kind, assetId=ref["assetId"], fieldId=ref.get("fieldId"),
                name=ref.get("name", ref["assetId"]), displayName=ref["displayName"],
                tableName=ref.get("parent", ref.get("name")), fieldName=ref["name"] if kind == "field" else None,
                matchReason="金标候选",
            )
            for kind, ref in self.refs.items()
        ]
        self.targets = {identity(node) for node in self.nodes}

    def read_edges(self, profile="strict"):
        edges = RegisteredEdges()
        for kind in ("indicator", "report"):
            local_retrieval_provider.verify_candidate_detail(
                kind, self.refs[kind]["assetId"], profile=profile, verified_targets=self.targets, edges=edges,
            )
        return edges

    def assert_gap(self, edges):
        for query in self.queries:
            scope = answer_scope(query, self.nodes, edges)
            self.assertEqual("trace", scope.intent)
            self.assertTrue(scope.gap)
            self.assertFalse(scope.allowed or scope.required or scope.relation)

    def test_both_questions_require_three_edges_and_four_visible_identities(self):
        for profile in ("internal", "strict"):
            edges = self.read_edges(profile)
            self.assertEqual({(self.report, self.metric)}, edges.report_indicators)
            self.assertEqual({(self.metric, self.table)}, edges.source_tables)
            self.assertEqual({(self.metric, self.table, self.field)}, edges.result_fields)
            for query in self.queries:
                scope = answer_scope(query, self.nodes, edges)
                self.assertEqual(self.targets, {identity(node) for node in scope.required})
                self.assertTrue(scope.relation)
                self.assertFalse(scope.gap)
        for missing in list(self.targets):
            with self.subTest(missing=missing):
                # An unverified report is excluded before scope assembly.
                visible = [node for node in self.nodes if identity(node) != missing]
                self.targets.remove(missing)
                edges = self.read_edges()
                for query in self.queries:
                    self.assertFalse(answer_scope(query, visible, edges).relation)
                self.targets.add(missing)

    def test_name_on_a_different_report_link_cannot_prove_the_metric(self):
        other = self.db.execute(
            "SELECT indicator_id FROM p_indicator_item WHERE indicator_id <> ? AND is_deleted='N' LIMIT 1",
            (self.metric,),
        ).fetchone()[0]
        with self.db:
            self.db.execute("UPDATE p_report_asset SET related_indicators_json=? WHERE report_code=?", (
                json.dumps([{"indicatorId": other, "indicatorName": self.refs["indicator"]["displayName"]}]),
                self.report,
            ))
        edges = self.read_edges()
        self.assertFalse(edges.report_indicators)
        self.assertTrue(edges.result_fields)
        self.assert_gap(edges)

    def test_table_only_source_and_formula_input_do_not_bind_a_result_field(self):
        with self.db:
            self.db.execute(
                "UPDATE p_indicator_source SET source_field_id=NULL WHERE indicator_pk="
                "(SELECT indicator_pk FROM p_indicator_item WHERE indicator_id=?)", (self.metric,),
            )
        edges = self.read_edges()
        self.assertTrue(edges.report_indicators)
        self.assertEqual({(self.metric, self.table)}, edges.source_tables)
        self.assertFalse(edges.result_fields)
        edges.formula_inputs.add((self.metric, self.table, self.field))
        self.assert_gap(edges)

    def test_no_sources_or_legacy_binding_cannot_be_repaired_from_names(self):
        # Removing just a source row would leave the supported single-source IDs intact.
        with self.db:
            self.db.execute(
                "UPDATE p_indicator_source SET is_deleted='Y' WHERE indicator_pk="
                "(SELECT indicator_pk FROM p_indicator_item WHERE indicator_id=?)", (self.metric,),
            )
            self.db.execute(
                "UPDATE p_indicator_item SET source_asset_id=NULL, result_field_id=NULL WHERE indicator_id=?",
                (self.metric,),
            )
        edges = self.read_edges()
        self.assertTrue(edges.report_indicators)
        self.assertFalse(edges.source_tables or edges.result_fields)
        self.assert_gap(edges)
