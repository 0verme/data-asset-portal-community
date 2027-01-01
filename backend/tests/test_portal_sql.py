"""Observe SQL and response contracts at two sizes; durations are diagnostic only."""

import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest

from backend.scripts.benchmark_portal_sql import cases, check_response, instrument, SIZES


def violations(label, case, sample, scale):
    """Allow more work for wider fields and exact totals, not an unbounded page."""
    if label == "mapping-stats":
        statements, rows = 1, 1
    elif label.startswith("search-"):
        # Include visibility reads. Nine group result sets contain at most 45 items.
        statements = {"search-客户": 21, "search-zzsyntheticmiss": 10}.get(label, 12)
        rows = min(45, case["total"]) + 9
    else:
        statements = 2 if label.startswith("assets-") else 1
        rows = case["rows"]
    errors = set()
    if not case["correct"]:
        errors.add("response")
    if not 0 < sample["queries"] <= statements:
        errors.add("queries")
    if not 0 < sample["rows"] <= rows:
        errors.add("rows")
    if label.startswith("assets-"):
        # Both the indexed and the old correlated scan return the same
        # number of rows. Bound SQLite work by tables plus page-local fields,
        # with room for different versions of SQLite and ordering plans.
        tables, width, *_ = SIZES[scale]
        work = sample["vm_steps"]
        if not 0 < work <= 120 * tables + 60 * 20 * width:
            errors.add("work")
    return errors


class PortalSqlTests(unittest.TestCase):
    def test_two_sizes_through_http(self):
        small = {}
        with tempfile.TemporaryDirectory() as folder:
            for scale in ("smoke", "check"):
                result = subprocess.run(
                    [
                        sys.executable, "-m", "backend.scripts.benchmark_portal_sql",
                        "--scale", scale, "--scratch-dir", folder, "--samples", "1", "--steps",
                    ],
                    cwd=Path(__file__).resolve().parents[2], capture_output=True, check=False,
                    env={**os.environ, "PYTHONIOENCODING": "ascii"},
                )
                self.assertEqual(0, result.returncode, result.stderr)
                self.assertEqual([], list(Path(folder).iterdir()))
                report = json.loads(result.stdout)
                self.assertEqual(9, report["entities"])
                expected = {label for label, _, _ in cases(scale)}
                self.assertEqual(16, len(expected))
                self.assertEqual(expected, report["results"].keys())
                for label, row in report["results"].items():
                    with self.subTest(scale=scale, case=label):
                        self.assertEqual(2, len(row["work"]))  # first and warm request
                        for sample in row["work"]:
                            self.assertEqual(set(), violations(label, row, sample, scale))
                        self.assertEqual(row["sql_count"], len(row["last_sample"]))
                        self.assertEqual(row["sql_rows"], sum(s["rows"] for s in row["last_sample"]))
                        queries = max(s["queries"] for s in row["work"])
                        if scale == "smoke":
                            small[label] = queries
                        else:
                            self.assertLessEqual(queries, small.get(label, 0))

    def test_partial_search_cannot_count_as_a_healthy_miss(self):
        params = {"q": "zzsyntheticmiss", "scope": "all", "limit": 5}
        empty = {
            "query": params["q"], "scope": "all", "groups": [],
            "total": 0, "estimatedTotal": 0, "hasMore": False,
        }

        def valid(**changes):
            return check_response("search-zzsyntheticmiss", params, {**empty, **changes}, "smoke")

        self.assertTrue(valid())
        self.assertFalse(valid(partial=True, failedGroups=["indicator"]))
        self.assertFalse(valid(partial=True))
        self.assertFalse(valid(failedGroups=["indicator"]))

    def test_progress_stays_with_the_cursor_across_interleaved_reads(self):
        calls = []
        db = sqlite3.connect(":memory:", factory=instrument(calls, steps=True).Connection)
        self.addCleanup(db.close)
        db.execute("CREATE TABLE synthetic (n INTEGER)")
        db.executemany("INSERT INTO synthetic VALUES (?)", [(i,) for i in range(2000)])
        first = db.execute("SELECT n FROM synthetic")
        first.fetchmany(3)
        db.execute("PRAGMA foreign_keys").fetchall()
        before = calls[0]["vm_steps"]
        first.fetchmany(1000)
        self.assertGreater(calls[0]["vm_steps"], before)
        db.execute("SELECT 1").fetchone()
        other = calls[1]["vm_steps"]
        before = calls[0]["vm_steps"]
        first.fetchall()
        self.assertGreater(calls[0]["vm_steps"], before)
        self.assertEqual(other, calls[1]["vm_steps"])
        self.assertEqual([2000, 1], [call["rows"] for call in calls])

    def test_full_read_then_slice_and_repeated_count_both_fail(self):
        calls = []
        recorder = instrument(calls, steps=True)
        db = sqlite3.connect(":memory:", factory=recorder.Connection)
        self.addCleanup(db.close)
        db.execute("CREATE TABLE synthetic (n INTEGER PRIMARY KEY)")
        db.executemany("INSERT INTO synthetic VALUES (?)", [(i,) for i in range(100)])
        cursor = db.execute("SELECT n FROM synthetic ORDER BY n")
        page = cursor.fetchmany(20)
        self.assertEqual(list(range(20)), [row[0] for row in page])
        self.assertEqual(20, calls[0]["rows"])
        self.assertIsNotNone(cursor.fetchone())
        self.assertEqual(79, len(list(cursor)))
        self.assertEqual(100, calls[0]["rows"])

        def check():
            return violations("mapping-tables-first", {"correct": True, "rows": len(page)}, {
                "queries": len(calls), "rows": sum(q["rows"] for q in calls),
            }, "smoke")

        self.assertEqual({"rows"}, check())
        calls.clear()
        db.execute("SELECT n FROM synthetic ORDER BY n LIMIT 20").fetchall()
        self.assertEqual(set(), check())
        db.execute("SELECT COUNT(*) FROM synthetic").fetchone()
        self.assertEqual({"queries", "rows"}, check())

    def test_field_scan_changes_work_even_when_query_and_page_counts_are_equal(self):
        calls = []
        db = sqlite3.connect(":memory:", factory=instrument(calls, steps=True).Connection)
        self.addCleanup(db.close)
        db.execute("PRAGMA automatic_index=OFF")
        db.execute("CREATE TABLE assets (id INTEGER PRIMARY KEY)")
        db.execute("CREATE TABLE fields (owner INTEGER)")
        db.executemany("INSERT INTO assets VALUES (?)", [(i,) for i in range(60)])
        db.execute("INSERT INTO fields SELECT id FROM assets")
        for _ in range(3):
            db.execute("INSERT INTO fields SELECT * FROM fields")

        def measure():
            calls.clear()
            page = db.execute(
                "SELECT id, (SELECT count(*) FROM fields WHERE owner = assets.id) "
                "FROM assets ORDER BY id LIMIT 20"
            ).fetchall()
            self.assertEqual([(i, 8) for i in range(20)], page)
            self.assertEqual(1, len(calls))
            return violations("assets-first", {"correct": True, "rows": len(page)}, {
                "queries": 1, "rows": calls[0]["rows"], "vm_steps": calls[0]["vm_steps"],
            }, "smoke")

        self.assertEqual({"work"}, measure())
        db.execute("CREATE INDEX by_owner ON fields(owner)")
        self.assertEqual(set(), measure())
