"""Reproducible SQLite read measurements and DWS parameter compilation for P2."""

from collections import Counter
from contextlib import closing
from statistics import median
from time import perf_counter
from unittest.mock import patch
import json
import sqlite3
import unittest

from sqlalchemy.dialects import postgresql

from backend.app.authorization.permissions import PUBLIC_PERMISSION_CODES
from backend.app.db.service import CoreAccess
from backend.app.services.lineage_impact import get_impact
from backend.tests import test_lineage_impact


class ImpactScaleTests(unittest.TestCase):
    def test_real_bounded_reads(self):
        fixture = test_lineage_impact.ImpactTests()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        fixture.publish(test_lineage_impact.retail_fixture())
        with closing(sqlite3.connect(fixture.db.database)) as conn, conn:
            (sid,) = conn.execute(
                "SELECT snapshot_id FROM p_lineage_snapshot WHERE status_code='ACTIVE'"
            ).fetchone()
            attrs = json.dumps({"environment": "DEMO", "sourceProfile": "fixture"})
            # One disconnected 4k-wide star and a separate 4k-link chain.
            conn.executemany(
                "INSERT INTO p_lineage_node VALUES(?,?,?,?,?,?,?)",
                ((sid, f"T{i}", "table", f"T{i}", f"T{i}", "demo", attrs) for i in range(8002)),
            )
            edges = [(0, i) for i in range(1, 4001)] + [(i, i + 1) for i in range(4001, 8001)]
            conn.executemany(
                "INSERT INTO p_lineage_edge(snapshot_id, edge_id, source_node_id, target_node_id, kind_code, "
                "evidence_type, source_record_id, evidence_description, confidence_code, generated_at, diagnostics_json) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (
                    (
                        sid,
                        f"scale-{dst}",
                        f"T{src}",
                        f"T{dst}",
                        "business_fact_v1",
                        "business_fact_program",
                        "BUILD_ORDERS",
                        "",
                        "unknown",
                        "2026-01-01",
                        "[]",
                    )
                    for src, dst in edges
                ),
            )
            conn.execute("ANALYZE")
        rows = Counter()
        fetch = CoreAccess.fetch_rows

        connect = sqlite3.connect

        def counted_connection(*args, **kwargs):
            conn = connect(*args, **kwargs)

            def count_ops():
                rows["vmSteps100"] += 1
                return 0

            conn.set_progress_handler(count_ops, 100)
            return conn

        def measure(db, statement):
            # Same parameter dialect as the GaussDB JDBC adapter.
            self.assertTrue(str(statement.compile(dialect=postgresql.dialect(paramstyle="qmark"))))
            result = fetch(db, statement)
            rows["calls"] += 1
            rows["rows"] += len(result)
            if any(c.key == "program_attributes_json" for c in statement.selected_columns):
                rows["factRows"] += len(result)
            return result

        with patch.object(CoreAccess, "fetch_rows", measure), patch.object(
            sqlite3, "connect", counted_connection
        ):
            for root, expected_count, fact_limit in [("3", 10, 7), ("T0", 10, 161), ("T4001", 3, 3)]:
                times = []
                for _ in range(5):
                    rows.clear()
                    start = perf_counter()
                    result = get_impact(root, sid, 2, 10, PUBLIC_PERMISSION_CODES, False, "internal")
                    times.append((perf_counter() - start) * 1000)
                self.assertEqual(expected_count, len(result["assets"]))
                self.assertLessEqual(rows["factRows"], fact_limit)
                self.assertLess(rows["rows"], 220)
                self.assertLess(rows["calls"], 28)
                if root == "T0":
                    self.assertEqual({"edgeBudget", "maxNodes"}, set(result["reasons"]))
                if root == "T4001":
                    self.assertEqual(["depth"], result["reasons"])
                print(
                    f"impact scale root={root} nodes={len(result['assets'])} reads={dict(rows)} "
                    f"median_ms={median(times):.2f} max_ms={max(times):.2f}"
                )
