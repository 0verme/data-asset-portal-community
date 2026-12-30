"""Report save and read budgets against the shared real catalog fixtures."""

import json
from contextlib import contextmanager
from unittest.mock import patch

from sqlalchemy import insert, update

from backend.app.contracts.models import ReportItem
from backend.app.db.core import execute_statements_core, next_pk
from backend.app.db.facade import database_transaction
from backend.app.db.tables import asset_domain, asset_field, asset_table, indicator_item, report_asset
from backend.app.services.operation_log_service import AuditLogError, operation_log_service
from backend.app.services.report_service import (
    ReportAlreadyExistsError, ReportDataSourceError, ReportNotFoundError, ReportValidationError,
)
from backend.app.services.write_conflicts import ConcurrentWriteError
from backend.tests.catalog_write_checks import assert_row_locked


class _Rollback(Exception):
    pass


class ReportWriteContract:
    def _report_body(self, **values):
        return dict({
            "code": self.prefix + "NEW", "name": "测试", "type": "经营分析", "statPeriod": "日",
            "statCaliber": "当日", "status": "enabled", "ownerDept": "运营管理部", "ownerName": "operator",
            "relatedTables": [], "relatedIndicators": [],
        }, **values)

    @contextmanager
    def _report_codes(self):
        # Only replace the small configured dictionaries. Historical membership,
        # ownership, key checks and snapshot resolution use real statements.
        with patch.object(self.report, "_allowed_status_values", return_value={"enabled"}), patch.object(
            self.report, "_allowed_code_values", return_value={"经营分析", "日", "运营管理部"},
        ):
            yield

    @contextmanager
    def _report_transaction(self):
        with self.assertRaises(_Rollback), database_transaction(), self._report_codes():
            yield
            raise _Rollback()

    def test_report_write_is_independent_of_directory_size_and_unrelated_snapshots(self):
        service = self.report
        fetch = service._db.fetch_rows
        reads = []

        def record(statement):
            rows = fetch(statement)
            reads.append(len(rows))
            return rows

        def bounded(fn, expected):
            reads.clear()
            self.executed_sql.clear()
            result = fn()
            self.assertEqual(expected, reads)
            # Include key allocation and DML, excluding the provider's write-target check.
            business = [sql for sql, _, _ in self.executed_sql if "p_report_asset" in sql]
            self.assertLessEqual(len(business), len(expected) + 2)
            return result

        with self._report_transaction(), patch.object(service._db, "fetch_rows", side_effect=record):
            start = next_pk(self.profile, report_asset, report_asset.c.report_pk)
            for lower, upper in ((0, 3), (3, 65)):
                service._db.insert_rows(report_asset, [
                    dict(report_pk=start + i * 2, report_code=self.prefix + "X" + str(i),
                         report_type=self.prefix + str(i), report_name="独立", owner_name="owner",
                         owner_dept_name="department", status_code="enabled",
                         related_tables_json="[]", related_indicators_json="[]")
                    for i in range(lower, upper)
                ])
                with self.assertRaises(AssertionError):
                    bounded(lambda: [r for r in service.get_reports() if r["code"] == self.prefix], [0])
                body = self._report_body(code=self.prefix + "NEW" + str(upper))
                code = body["code"]
                saved = bounded(lambda: service._create_report(body), [0, 1])
                self.assertEqual(code, saved["code"])
                with self.assertRaises(ReportAlreadyExistsError):
                    service._create_report(body)
                self.assertEqual([0, 1, 1], reads)
                before, same = bounded(lambda: service._update_report(code, body), [1, 1])
                self.assertEqual((code, code), (before["code"], same["code"]))
                renamed = dict(body, code=code + "X")
                _, after = bounded(lambda: service._update_report(code, renamed), [1, 0, 1])
                self.assertEqual(renamed["code"], after["code"])
                removed = bounded(lambda: service._delete_report(after["code"]), [1])
                self.assertEqual(after, removed)
                with self.assertRaises(ReportNotFoundError):
                    service._delete_report(after["code"])
                with self.assertRaises(ReportAlreadyExistsError):
                    service._create_report(renamed)
                with self.assertRaises(ReportAlreadyExistsError):
                    service._update_report(self.report_codes[0], renamed)
            bad = update(report_asset).where(report_asset.c.report_pk == start).values(related_tables_json="broken")
            execute_statements_core(self.profile, [bad])
            with self.assertRaises(ReportDataSourceError):
                service.get_report_detail(self.prefix + "X0")
            bounded(lambda: service._create_report(self._report_body()), [0, 1])

    def test_report_write_batches_only_requested_refs_and_collapses_ambiguous_names(self):
        service = self.report
        rows_read = []
        fetch = service._db.fetch_rows

        def record(statement):
            rows = fetch(statement)
            rows_read.append(len(rows))
            return rows

        with self._report_transaction():
            start = next_pk(self.profile, asset_table, asset_table.c.asset_id)
            names = [self.prefix + str(i) for i in range(401)]
            names.extend(self.prefix + suffix for suffix in ("Cafe", "Café", "CAFE", "padded "))
            names.extend([self.live_name] * 38)
            service._db.insert_rows(asset_table, [
                dict(asset_id=start + i, table_name=name, schema_name=f"test_{i}",
                     qualified_name=f"test_{i}.{name}", table_cn_name="名称", is_deleted="N")
                for i, name in enumerate(names)
            ])
            code = self.indicator_codes[0]
            with patch.object(service._db, "fetch_rows", side_effect=record):
                # An ID always wins, even when a different name or an ambiguous name is supplied.
                data = service._normalize_payload(self._report_body(
                    relatedTables=[{"assetId": str(start + 1), "tableName": self.live_name}] * 402,
                    relatedIndicators=[{"indicatorId": " " + code.lower() + " "}] * 402,
                ))
                self.assertEqual([start + 1], [r["assetId"] for r in data["relatedTables"]])
                self.assertEqual([code], [r["indicatorId"] for r in data["relatedIndicators"]])
                self.assertEqual([1, 1], rows_read)
                for refs in (
                    [{"assetId": start + i} for i in range(403, -1, -1)],
                    [{"tableName": " " + name} for name in reversed(names[:404])],
                ):
                    rows_read.clear()
                    data = service._normalize_payload(self._report_body(relatedTables=refs))
                    self.assertEqual(list(range(start + 403, start - 1, -1)), [r["assetId"] for r in data["relatedTables"]])
                    self.assertEqual([400, 4], rows_read)
                rows_read.clear()
                with self.assertRaises(ReportValidationError) as raised:
                    service._normalize_payload(self._report_body(
                        relatedTables=[
                            {"assetId": "bad", "tableName": names[0]}, {"tableName": self.live_name},
                            {"tableName": names[404]}, {"assetId": 2**80, "tableName": names[0]},
                        ],
                        relatedIndicators=[{"indicatorId": self.indicator_codes[-1]}, {"indicatorId": code + "\0"}],
                    ))
                self.assertEqual([
                    "relatedTables[0].assetId", "relatedTables[1].tableName", "relatedTables[2].tableName",
                    "relatedTables[3].assetId", "relatedIndicators[0].indicatorId", "relatedIndicators[1].indicatorId",
                ], [r["field"] for r in raised.exception.details])
                self.assertIn("ambiguous", raised.exception.details[1]["message"])
                self.assertEqual(1, sum(rows_read))

    def test_report_write_resolves_every_link_across_parameter_batches(self):
        service = self.report
        with self._report_transaction():
            aid = next_pk(self.profile, asset_table, asset_table.c.asset_id)
            fid = next_pk(self.profile, asset_field, asset_field.c.field_id)
            mid = next_pk(self.profile, indicator_item, indicator_item.c.indicator_pk)
            codes = [self.prefix + "LINK" + str(i) for i in range(401)]
            service._db.insert_rows(asset_table, [
                dict(asset_id=aid + i, table_name=code, schema_name="fixture", qualified_name="fixture." + code)
                for i, code in enumerate(codes)
            ])
            service._db.insert_rows(asset_field, [
                dict(field_id=fid + i, asset_id=aid + i, field_name=code, field_order=1)
                for i, code in enumerate(codes)
            ])
            service._db.insert_rows(indicator_item, [
                dict(indicator_pk=mid + i, indicator_id=code, indicator_name=code, dimension_code="prd",
                     status_code="enabled", registered_date="2026-01-01", registrar_name="tester",
                     source_asset_id=aid + i, result_field_id=fid + i)
                for i, code in enumerate(codes)
            ])
            fetch = service._db.fetch_rows
            counts = []

            def record(statement):
                rows = fetch(statement)
                counts.append(len(rows))
                return rows

            refs = [{"indicatorId": code} for code in reversed(codes)]
            with patch.object(service._db, "fetch_rows", side_effect=record):
                data = service._create_report(self._report_body(relatedIndicators=refs))
            self.assertLessEqual(max(counts), 400)
            self.assertLessEqual(len(counts), 12)
            self.assertEqual(401, data["relatedIndicatorCount"])
            for i, metric in enumerate(reversed(data["relatedIndicators"])):
                self.assertEqual(codes[i], metric["indicatorId"])
                self.assertEqual(1, metric["sourceCount"])
                self.assertEqual(fid + i, metric["sources"][0]["fieldId"])

    def test_report_write_legacy_membership_and_stale_refs(self):
        service = self.report
        legacy = self.prefix + "~%_É"
        domain = self.prefix + "域"
        code = self.report_codes[0]
        missing = self.prefix + "OLD"
        with self._report_transaction():
            execute_statements_core(self.profile, [
                insert(asset_domain).values(domain_code=self.prefix, domain_name="　" + domain + "\t",
                                            display_order=0, is_active="Y", is_deleted="N"),
                update(report_asset).where(report_asset.c.report_pk == self.report_ids[0]).values(
                    report_type="\t" + legacy + "　", owner_dept_name=legacy + "\n",
                    related_tables_json=json.dumps([{"assetId": 2**80, "tableName": missing}, {"tableName": missing}]),
                    related_indicators_json=json.dumps([{"indicatorId": missing}]),
                ),
            ])
            body = self._report_body(code=code, type=legacy, ownerDept=legacy, domain=domain)
            del body["relatedTables"], body["relatedIndicators"]
            with self.assertRaises(ReportValidationError) as invalid:
                service._normalize_payload(dict(body, type=legacy.lower(), ownerDept=legacy[:-1],
                                                statPeriod="日\0", domain=domain.lower()))
            self.assertEqual(["type", "domain", "statPeriod", "ownerDept", "relatedTables", "relatedIndicators"],
                             [r["field"] for r in invalid.exception.details])
            _, retained = service._update_report(code, body)
            self.assertEqual(2, retained["relatedTableUnknownCount"])
            self.assertEqual(1, retained["relatedIndicatorUnknownCount"])
            _, empty = service._update_report(code, dict(body, relatedTables=[], relatedIndicators=[]))
            self.assertEqual(([], []), (empty["relatedTables"], empty["relatedIndicators"]))

    def test_report_write_preserves_bigint_keys_and_sources(self):
        with self._report_transaction():
            aid = 2**40 + next_pk(self.profile, asset_table, asset_table.c.asset_id)
            fid = 2**40 + next_pk(self.profile, asset_field, asset_field.c.field_id)
            pk = 2**40 + next_pk(self.profile, report_asset, report_asset.c.report_pk)
            execute_statements_core(self.profile, [
                insert(asset_table).values(asset_id=aid, table_name=self.prefix + "high", schema_name="synthetic"),
                insert(asset_field).values(field_id=fid, asset_id=aid, field_name="high", field_order=1),
                insert(report_asset).values(report_pk=pk, report_code=self.prefix + "HIGH", report_type="经营分析",
                                            report_name="原有报表", owner_name="owner", owner_dept_name="部门",
                                            related_tables_json="[]", related_indicators_json="[]"),
            ])
            self.assertEqual(fid, self.report._field_lookup([fid])[fid]["field_id"])
            body = self._report_body(relatedTables=[{"assetId": aid}])
            created = self.report._create_report(body)
            self.assertEqual(aid, created["relatedTables"][0]["assetId"])
            self.report._update_report(body["code"], body)
            self.report._delete_report(body["code"])

    def test_report_write_locks_the_before_image_and_rolls_back_on_audit_failure(self):
        service = self.report
        code = self.report_codes[0]
        body = self._report_body(code=code)

        def stop(_):
            assert_row_locked(self, report_asset.c.report_pk, self.report_ids[0])
            raise _Rollback()

        with self._report_codes():
            for mutate in (lambda: service.update_report(code, body), lambda: service.delete_report(code)):
                with self.assertRaises(_Rollback), patch.object(service, "_execute", side_effect=stop):
                    mutate()
            original = service.get_report_detail(code)
            with patch.object(operation_log_service, "record_required_audit", side_effect=AuditLogError("audit")):
                with self.assertRaises(AuditLogError):
                    service.update_report(code, body)
            self.assertEqual(original, service.get_report_detail(code))

    def test_report_write_proxy_key_collision_is_not_a_business_duplicate(self):
        with self._report_codes(), patch.object(self.report, "_next_id", return_value=self.report_ids[0]):
            with self.assertRaises(ConcurrentWriteError):
                self.report.create_report(self._report_body())
            with self.assertRaises(ReportNotFoundError):
                self.report.get_report_detail(self.prefix + "NEW")

    def test_report_write_rejects_lossy_ids_and_never_rebinds_broken_keys(self):
        service = self.report
        code = self.report_codes[0]
        name = self.prefix + "UNIQUE"
        with self._report_transaction():
            aid = next_pk(self.profile, asset_table, asset_table.c.asset_id)
            execute_statements_core(self.profile, [
                insert(asset_table).values(asset_id=aid, table_name=name, schema_name="fixture"),
            ])
            body = self._report_body(code=code)
            del body["relatedTables"]
            invalid = [True, False, aid + 0.5, "1_0", "²", "9" * 4310]
            refs = [{"assetId": value, "tableName": name} for value in invalid]
            with self.assertRaises(ReportValidationError) as raised:
                service._normalize_payload(dict(body, relatedTables=refs))
            self.assertEqual([f"relatedTables[{i}].assetId" for i in range(len(refs))],
                             [item["field"] for item in raised.exception.details])
            for ref in refs:
                execute_statements_core(self.profile, [
                    update(report_asset).where(report_asset.c.report_pk == self.report_ids[0]).values(
                        related_tables_json=json.dumps([ref]),
                    ),
                ])
                current = service.get_report_detail(code)
                self.assertEqual(1, current["relatedTableUnknownCount"])
                for edits in (body, dict(body, relatedTables=current["relatedTables"])):
                    with self.assertRaises(ReportValidationError):
                        service._update_report(code, edits)
            _, repaired = service._update_report(code, dict(body, relatedTables=[{"assetId": f" +{aid} "}]))
            self.assertEqual(aid, repaired["relatedTables"][0]["assetId"])
            execute_statements_core(self.profile, [
                update(report_asset).where(report_asset.c.report_pk == self.report_ids[0]).values(
                    related_tables_json=json.dumps([{"assetId": "-9000001", "tableName": name}]),
                ),
            ])
            _, retained = service._update_report(code, body)
            self.assertEqual(-9000001, retained["relatedTables"][0]["assetId"])
            self.assertEqual("unknown", retained["relatedTables"][0]["availability"])

    def test_report_write_unknown_snapshot_is_a_valid_response_without_a_table_name(self):
        service = self.report
        code = self.report_codes[0]
        with self._report_transaction():
            refs = [
                {"assetId": 2**49}, {"assetId": 2**49 + 1, "tableName": None},
                {"assetId": 2**49 + 2, "tableName": 5}, {"assetId": "²"},
            ]
            execute_statements_core(self.profile, [
                update(report_asset).where(report_asset.c.report_pk == self.report_ids[0]).values(
                    related_tables_json=json.dumps(refs),
                ),
            ])
            result = ReportItem.model_validate(service.get_report_detail(code))
            self.assertEqual(4, result.relatedTableUnknownCount)
            self.assertEqual([2**49, 2**49 + 1, 2**49 + 2, None],
                             [ref.assetId for ref in result.relatedTables])
            self.assertTrue(all(ref.tableName == "" and ref.availability == "unknown"
                                for ref in result.relatedTables))
            _, cleared = service._update_report(code, self._report_body(code=code))
            self.assertEqual([], cleared["relatedTables"])
