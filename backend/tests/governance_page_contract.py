"""Execution bounds on all three CI providers, with rollback-only synthetic rows."""

from contextlib import contextmanager
from datetime import datetime
from unittest.mock import patch
from uuid import uuid4

from backend.app.db.core import next_pk
from backend.app.db.facade import database_transaction
from backend.app.db.manual_governance import registration, standard
from backend.app.db.mapping_reference import reference
from backend.app.db.tables import manual_code_table as header
from backend.app.services.mapping_reference import MappingReferenceService


class _Rollback(Exception):
    pass


class GovernancePageContract:
    @contextmanager
    def _registrations(self):
        with self.assertRaises(_Rollback), database_transaction():
            yield MappingReferenceService(), next_pk(self.profile, header, header.c.table_id)
            raise _Rollback()

    @contextmanager
    def _governance_reads(self, service, calls, rows):
        fetch = service._db.fetch_rows
        result_sizes = []
        queries = []

        def measure(statement):
            values = fetch(statement)
            result_sizes.append(len(values))
            return values

        self.executed_sql.clear()
        with patch.object(service._db, "fetch_rows", side_effect=measure):
            yield queries
        queries.extend(sql.lower() for sql, _, _ in self.executed_sql
                       if sql.lstrip().lower().startswith(("select", "with")))
        self.assertEqual(len(queries), len(result_sizes), queries)
        self.assertLessEqual(len(queries), calls, queries)
        self.assertLessEqual(max(result_sizes, default=0), rows, result_sizes)

    def test_registration_counts_and_lookups_do_not_grow_with_catalog(self):
        with self._registrations() as (service, start):
            for low, high in ((0, 3), (3, 65)):
                service._db.insert_rows(header, [
                    dict(table_id=start + i, table_code=self.prefix + str(i), table_name="条目",
                         table_style="enum", status_code="enabled" if i % 2 else "disabled")
                    for i in range(low, high)
                ])
                service._db.insert_rows(registration, [
                    dict(table_id=start + i, governance_kind="MAPPING", purpose="用途",
                         maintenance_source_kind="UPSTREAM", maintainer_principal="tester", row_version=1)
                    for i in range(low, high) if i % 2
                ])
                with self._governance_reads(service, 3, 16) as queries:
                    result = service.workspace_page(self.prefix, "LEGACY", "disabled", 2**72, 2)
                self.assertEqual(1, sum("group by" in sql for sql in queries))
                self.assertEqual((high + 1) // 2, result["total"])
                self.assertEqual((result["total"] + 1) // 2, result["page"])
                self.assertEqual({"LEGACY": result["total"]}, result["facets"]["styles"])
                self.assertEqual({"enabled": 0, "disabled": result["total"]}, result["facets"]["statuses"])
                with self._governance_reads(service, 3, 16) as queries:
                    plain = service.workspace_page("", "", "", 1, 2)
                self.assertGreaterEqual(plain["stats"]["total"], high)
                self.assertFalse(any("p_asset_table" in q for q in queries if "group by" in q))
                with self._governance_reads(service, 1, 2):
                    hits = service.registrations(keyword=self.prefix, page=2, page_size=2)
                self.assertEqual(high, hits["total"])
                self.assertEqual([start + i for i in range(high - 3, max(-1, high - 5), -1)],
                                 [item["tableId"] for item in hits["items"]])
                # Match the provider's comparison rules, including non-binary MySQL.
                upper = service.workspace_page(self.prefix, "MAPPING", "ENABLED", 1, 2)
                exported = list(service.export_rows(self.prefix, "MAPPING", "ENABLED"))
                self.assertEqual(len(exported), upper["total"])
                self.assertEqual([r[0] for r in exported[:2]], [int(r["id"]) for r in upper["items"]])
                self.assertEqual(high // 2, upper["facets"]["statusTotal"])
                # styleCount belongs to the style sidebar and still observes status.
                self.assertEqual(int(bool(exported)), upper["stats"]["styleCount"])
                self.assertEqual({**result["stats"], "styleCount": len(upper["facets"]["styles"])},
                                 upper["stats"])
                for page in (high + 1, 2**72):
                    with self._governance_reads(service, 1, 1):
                        empty = service.registrations(keyword=self.prefix, kind="MAPPING", page=page, page_size=2)
                    self.assertEqual((page, high // 2, []), (empty["page"], empty["total"], empty["items"]))

    def test_registration_category_across_statuses_uses_the_database_collation(self):
        with self._registrations() as (service, start):
            categories = ("MAPPING", "mápping", "LEGACY", "legacy", None, "Other", "OTHER")
            service._db.insert_rows(header, [
                dict(table_id=start + i, table_code=self.prefix + str(i), table_name="历史",
                     table_style="enum", status_code="disabled" if i % 2 else "enabled")
                for i in range(len(categories))
            ])
            service._db.insert_rows(registration, [
                dict(table_id=start + i, governance_kind=kind, purpose="历史类别",
                     maintenance_source_kind="UNKNOWN", maintainer_principal="tester", row_version=1)
                for i, kind in enumerate(categories) if kind is not None
            ])
            with self._governance_reads(service, 3, 20):
                page = service.workspace_page(self.prefix, "", "", 1, 20)
            styles = page["facets"]["styles"]
            self.assertEqual(7, page["total"])
            self.assertEqual(7, page["facets"]["styleTotal"])
            # The default MySQL CI collation ignores case and accents. Both
            # known and imported categories must match the filter's scope.
            if self.provider == "mysql":
                self.assertEqual(3, page["stats"]["styleCount"], styles)
                self.assertEqual((2, 3), (styles["MAPPING"], styles["LEGACY"]))
            else:
                self.assertEqual(6, page["stats"]["styleCount"], styles)
                self.assertEqual((1, 2), (styles["MAPPING"], styles["LEGACY"]))
            for category, expected in styles.items():
                selected = service.workspace_page(self.prefix, category, "", 1, 20)
                self.assertEqual(expected, selected["total"])
                self.assertEqual(expected, len(list(service.export_rows(self.prefix, category, ""))))
            # Only the sidebar has normalized labels. Preserve the actual
            # governance values on detail rows, including unknown kinds.
            self.assertCountEqual(categories, (item["governance"]["governanceKind"] for item in page["items"]))

    def test_standard_and_mapping_pages_bound_payload_before_joins(self):
        with self._registrations() as (service, pk):
            service._db.insert_rows(header, [dict(table_id=pk, table_code=self.prefix + "X",
                                                  table_name="历史", table_style="enum", status_code="enabled")])
            version = next_pk(self.profile, standard, standard.c.standard_version_id)
            keys = sorted(str(uuid4()) for _ in range(65))
            for low, high in ((0, 4), (4, 65)):
                service._db.insert_rows(standard, [
                    dict(standard_version_id=version + i, table_id=pk, authority="发布者", standard_code="标准",
                         scheme="X", edition=str(i), edition_key=str(i), evidence_ref="x" * 2048,
                         status="active" if i % 2 else "retired", created_at=datetime(2026, 1, 1))
                    for i in range(low, high)
                ])
                service._db.insert_rows(reference, [
                    dict(reference_id=keys[i], field_pk=123, table_id=pk, asset_id=self.asset_ids[0],
                         source_role="AUX_LOOKUP", join_condition="", processing_note="y" * 2048,
                         mapping_snapshot="{}", status="REVOKED") for i in range(low, high)
                ])
                # Negative control runs the retained full-list contract.
                with self.assertRaises(AssertionError):
                    with self._governance_reads(service, 2, 3):
                        service.standards(pk)
                with self._governance_reads(service, 2, 3) as queries:
                    choices = service.standard_page(pk, 1, 2, status="active", summary=True)
                self.assertEqual([version + i for i in reversed(range(1, high, 2))][:2],
                                 [x["id"] for x in choices["items"]])
                self.assertEqual(high > 4, choices["hasMore"])
                self.assertNotIn("evidence_ref", " ".join(queries))
                self.assertNotIn("p_asset_table", " ".join(queries))
                with self._governance_reads(service, 1, 3) as queries:
                    reverse = service.items(reference.c.table_id == pk, page=2, size=2)
                self.assertEqual(keys[2:4], [r["id"] for r in reverse["items"]])
                self.assertEqual(high > 4, reverse["hasMore"])
                self.assertLess(queries[0].index("limit"), queries[0].index("left outer join"))
                with self._governance_reads(service, 0, 0):
                    self.assertEqual({"items": [], "hasMore": False},
                                     service.items(reference.c.table_id == pk, page=2**72, size=2))
