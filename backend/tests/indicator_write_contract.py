"""Real indicator write SQL, identity and transaction checks on each catalog provider."""

import json
from contextlib import contextmanager
from unittest.mock import patch

from sqlalchemy import insert, select, update

from backend.app.db.core import next_pk
from backend.app.db.facade import database_transaction
from backend.app.db.tables import asset_field, asset_table, indicator_change_log, indicator_item, indicator_source
from backend.app.services.indicator_service import (
    IndicatorAlreadyExistsError, IndicatorNotFoundError, IndicatorValidationError,
)
from backend.app.services.operation_log_service import AuditLogError, operation_log_service
from backend.app.services.write_conflicts import ConcurrentWriteError
from backend.tests.catalog_write_checks import assert_row_locked
from backend.tests.test_system_list_pagination_integration import _RecordingCursor


class _Rollback(Exception):
    pass


class IndicatorWriteContract:
    def _indicator_body(self, **values):
        return dict({
            "id": self.prefix + "NEW", "name": "指标", "status": "enabled",
            "dimension": "prd", "registrar": "tester", "registeredAt": "2026-01-01",
        }, **values)

    def _indicator_codes(self):
        return patch.object(self.indicator, "_allowed_status_values", return_value={"enabled", "disabled"})

    @contextmanager
    def _indicator_transaction(self):
        with self.assertRaises(_Rollback), database_transaction(), self._indicator_codes():
            yield
            raise _Rollback()

    @contextmanager
    def _indicator_reads(self, *, calls, rows):
        fetch = self.indicator._db.fetch_rows
        counts = []

        def record(statement):
            result = fetch(statement)
            counts.append(len(result))
            return result

        self.executed_sql.clear()
        with patch.object(self.indicator._db, "fetch_rows", side_effect=record):
            yield counts
        self.assertLessEqual(len(counts), calls, counts[:20])
        self.assertLessEqual(sum(counts), rows, counts[:20])

    def test_indicator_write_does_not_read_the_catalog_or_unrelated_sources(self):
        service = self.indicator
        with self._indicator_transaction():
            start = next_pk(self.profile, indicator_item, indicator_item.c.indicator_pk)
            for lower, upper in ((0, 3), (3, 65)):
                service._db.insert_rows(indicator_item, [
                    dict(indicator_pk=start + i * 4, indicator_id=self.prefix + "X" + str(i),
                         indicator_name="独立指标", dimension_code="prd", status_code="disabled",
                         registered_date="2026-01-01", registrar_name="tester")
                    for i in range(lower, upper)
                ])
                with self.assertRaises(AssertionError):
                    with self._indicator_reads(calls=1, rows=1):
                        any(item["id"] == self.prefix for item in service.get_indicators())
                body = self._indicator_body(id=self.prefix + "NEW" + str(upper), sources=[])
                code = body["id"]
                with self._indicator_reads(calls=1, rows=1):
                    self.assertEqual(code, service._create_indicator(body)["id"])
                with self._indicator_reads(calls=1, rows=1), self.assertRaises(IndicatorAlreadyExistsError):
                    service._create_indicator(body)
                with self._indicator_reads(calls=3, rows=2):
                    before, same = service._update_indicator(code, body)
                    self.assertEqual((code, code), (before["id"], same["id"]))
                renamed = dict(body, id=code + "X")
                with self._indicator_reads(calls=4, rows=3):
                    _, saved = service._update_indicator(code, renamed)
                    self.assertEqual(renamed["id"], saved["id"])
                with self._indicator_reads(calls=1, rows=1):
                    self.assertEqual(code, service._create_indicator(body)["id"])
                with self._indicator_reads(calls=3, rows=2):
                    self.assertEqual(renamed["id"], service._delete_indicator(renamed["id"])["id"])
                with self.assertRaises(IndicatorNotFoundError):
                    service._delete_indicator(renamed["id"])
                with self.assertRaises(IndicatorAlreadyExistsError):
                    service._create_indicator(renamed)
                with self.assertRaises(IndicatorAlreadyExistsError):
                    service._update_indicator(code, renamed)

    def test_indicator_write_checks_occupied_and_own_keys_using_database_equality(self):
        service = self.indicator
        with self._indicator_transaction():
            code, other = self.indicator_codes[:2]
            for occupied in (other, self.indicator_codes[-1]):
                with self.assertRaises(IndicatorAlreadyExistsError):
                    service._update_indicator(code, self._indicator_body(id=occupied.lower()))
            # Some MySQL collations resolve differently cased paths to the same physical row.
            if service._fetch_rows(select(indicator_item.c.indicator_pk).where(
                indicator_item.c.indicator_id == code.lower()
            )):
                _, saved = service._update_indicator(code.lower(), self._indicator_body(id=code))
                self.assertEqual(code, saved["id"])
            else:
                with self.assertRaises(IndicatorNotFoundError):
                    service._update_indicator(code.lower(), self._indicator_body(id=code))
            self.assertEqual(1, len(service.get_indicator_detail(code)["sources"]))

    def test_indicator_write_batches_only_requested_keys_and_persists_order(self):
        service = self.indicator
        with self._indicator_transaction():
            aid = 2**53 + next_pk(self.profile, asset_table, asset_table.c.asset_id)
            fid = 2**53 + next_pk(self.profile, asset_field, asset_field.c.field_id)
            service._db.insert_rows(asset_table, [
                dict(asset_id=aid + i, table_name=self.prefix + "T" + str(i), schema_name="fixture",
                     qualified_name="fixture." + self.prefix + "T" + str(i))
                for i in range(401)
            ])
            service._db.insert_rows(asset_field, [
                dict(field_id=fid + i, asset_id=aid + i, field_name=self.prefix + "F" + str(i), field_order=1)
                for i in range(401)
            ])
            sources = [{"fieldId": str(fid + i)} for i in reversed(range(401))]
            sources.extend([{"sourceAssetId": aid, "sourceFieldId": fid}, {"assetId": aid}])
            body = self._indicator_body(sources=sources)
            batches = []
            many = _RecordingCursor.executemany

            def record(cursor, sql, rows):
                result = many(cursor, sql, rows)
                if "p_indicator_source" in sql.lower():
                    batches.append(len(rows))
                return result

            def check_budget(n, bound):
                self.assertEqual(n, sum(batches))
                self.assertLessEqual(max(batches), 400)
                self.assertLessEqual(len(batches), 2)
                single = sum("p_indicator_" in sql.lower() or "p_asset_" in sql.lower()
                             for sql, _, _ in self.executed_sql)
                self.assertLessEqual(single + len(batches), bound)
                batches.clear()

            with patch.object(_RecordingCursor, "executemany", record):
                with self._indicator_reads(calls=5, rows=803) as counts:
                    item = service._create_indicator(body)
                self.assertLessEqual(max(counts), 400)
                check_budget(402, 13)
                with self._indicator_reads(calls=7, rows=1206):
                    before, saved = service._update_indicator(body["id"], dict(body, sources=sources[:-1]))
                check_budget(401, 15)

            def pairs(metric):
                return [(s["assetId"], s["fieldId"]) for s in metric["sources"]]

            expected = [(aid + i, fid + i) for i in reversed(range(401))]
            self.assertEqual(expected + [(aid, None)], pairs(item))
            self.assertEqual(pairs(item), pairs(before))
            self.assertEqual(expected, pairs(saved))
            self.assertEqual(expected, pairs(service.get_indicator_detail(body["id"])))
            history = service._fetch_rows(select(
                indicator_change_log.c.before_json, indicator_change_log.c.after_json,
            ).where(indicator_change_log.c.indicator_id == body["id"]).order_by(indicator_change_log.c.change_id))
            self.assertEqual(2, len(history))
            self.assertEqual(pairs(item), pairs(json.loads(history[1]["before_json"])))
            self.assertEqual(expected, pairs(json.loads(history[1]["after_json"])))

    def test_indicator_write_deduplicates_before_lookup_and_reports_errors_in_input_order(self):
        service = self.indicator
        aid, other = self.asset_ids
        fid = self.field_ids[0]
        with self._indicator_transaction():
            sources = [{"fieldId": fid}, {"assetId": aid, "resultFieldId": fid}] * 501
            with self._indicator_reads(calls=2, rows=2):
                item = service._normalize_payload(self._indicator_body(sources=sources))
            self.assertEqual(1, len(item["sources"]))
            service._db.execute(update(asset_field).where(asset_field.c.field_id == fid).values(is_deleted="Y"))
            invalid = [{"assetId": other, "fieldId": self.field_ids[1]}, {"fieldId": False, "assetId": 0},
                       {"fieldId": fid}, {"fieldId": fid}, {"assetId": "1_2"}, {"assetId": 2**63}]
            with self._indicator_reads(calls=2, rows=4), self.assertRaises(IndicatorValidationError) as error:
                service._create_indicator(self._indicator_body(sources=invalid))
            self.assertEqual(["sources[0]", "sources[1].assetId", "sources[1].fieldId", "sources[2]",
                              "sources[4].assetId", "sources[5].assetId"], [e["field"] for e in error.exception.details])
            with self.assertRaises(IndicatorValidationError) as legacy:
                service._create_indicator(self._indicator_body(resultFieldId=fid))
            self.assertEqual(["resultFieldId"], [e["field"] for e in legacy.exception.details])
            with self.assertRaises(IndicatorNotFoundError):
                service.get_indicator_detail(self.prefix + "NEW")

    def test_indicator_write_preserves_legacy_edit_and_explicit_clear(self):
        service = self.indicator
        code = self.indicator_codes[0]
        with self._indicator_transaction():
            body = self._indicator_body(id=code)
            _, item = service._update_indicator(code, body)
            self.assertEqual(self.field_ids[0], item["resultFieldId"])
            _, replaced = service._update_indicator(code, dict(body, resultFieldId=str(self.field_ids[2])))
            self.assertEqual([(self.asset_ids[0], self.field_ids[2])], [
                (s["assetId"], s["fieldId"]) for s in replaced["sources"]
            ])
            first, second = self.asset_ids
            new_field = next_pk(self.profile, asset_field, asset_field.c.field_id)
            service._db.execute(insert(asset_field).values(
                field_id=new_field, asset_id=second, field_name=self.prefix + "OTHER", field_order=1,
            ))
            _, moved = service._update_indicator(code, dict(body, result_field_id=str(new_field)))
            self.assertEqual((second, new_field), (moved["sourceAssetId"], moved["resultFieldId"]))
            _, same = service._update_indicator(code, dict(body, sourceAssetId=f" +00{second} "))
            self.assertEqual(new_field, same["resultFieldId"])
            with self.assertRaises(IndicatorValidationError):
                service._update_indicator(code, dict(body, sourceAssetId=first, resultFieldId=new_field))
            _, table = service._update_indicator(code, dict(body, source_asset_id=first))
            self.assertEqual((first, None), (table["sourceAssetId"], table["resultFieldId"]))
            service._update_indicator(code, dict(body, resultFieldId=self.field_ids[0]))
            _, cleared = service._update_indicator(code, dict(body, resultFieldId=None))
            self.assertEqual((first, None), (cleared["sourceAssetId"], cleared["resultFieldId"]))
            service._update_indicator(code, dict(body, sources=[]))
            empty = service.get_indicator_detail(code)
            self.assertEqual([], empty["sources"])
            self.assertIsNone(empty["sourceAssetId"])
            self.assertIsNone(empty["resultFieldId"])

    def test_indicator_write_resolves_all_source_owners_across_batches(self):
        service = self.indicator
        with self._indicator_transaction():
            first = 2**40 + max(next_pk(self.profile, table, next(iter(table.primary_key)))
                                for table in (indicator_item, indicator_source, indicator_change_log))
            keys = list(range(first, first + 401))
            service._db.insert_rows(indicator_item, [
                dict(indicator_pk=key, indicator_id=self.prefix + str(key), indicator_name="来源",
                     dimension_code="prd", status_code="enabled", registered_date="2026-01-01", registrar_name="T")
                for key in keys
            ])
            service._db.insert_rows(indicator_source, [
                dict(source_pk=key, indicator_pk=key, source_asset_id=self.asset_ids[0],
                     source_field_id=self.field_ids[key % 3], source_order=0)
                for key in keys
            ])
            items = [{"_indicatorPk": key} for key in reversed(keys)]
            with self._indicator_reads(calls=2, rows=401) as counts:
                result = service._resolve_item_sources(items)
            self.assertEqual(401, sum(counts))
            self.assertLessEqual(max(counts), 400)
            self.assertEqual(list(reversed(keys)), [item["sources"][0]["relationId"] for item in result])
            self.assertTrue(all(item["sourceCount"] == 1 for item in result))
            service._db.execute(insert(indicator_change_log).values(
                change_id=first, indicator_pk=first, indicator_id=self.prefix + str(first), change_type="UPDATE_STATUS",
                change_summary="high", operator_name="tester",
            ))
            created = service._create_indicator(self._indicator_body(sources=[{"assetId": self.asset_ids[0]}]))
            self.assertGreater(service.get_indicator_detail(created["id"])["sources"][0]["relationId"], keys[-1])
            service._delete_indicator(created["id"])

    def test_indicator_write_locks_before_detail_and_reverts_history_on_audit_failure(self):
        service = self.indicator
        code = self.indicator_codes[0]
        body = self._indicator_body(id=code, sources=[{"assetId": self.asset_ids[1]}])
        history = select(indicator_change_log.c.change_id).where(
            indicator_change_log.c.indicator_pk == self.indicator_ids[0]
        )
        original = service.get_indicator_detail(code)
        previous = service._fetch_rows(history)

        def stop(_):
            assert_row_locked(self, indicator_item.c.indicator_pk, self.indicator_ids[0])
            raise _Rollback()

        with self._indicator_codes():
            for mutate in (lambda: service.patch_status(code, "disabled"),
                           lambda: service.update_indicator(code, body), lambda: service.delete_indicator(code)):
                with self.assertRaises(_Rollback), patch.object(service, "get_indicator_detail", side_effect=stop):
                    mutate()
                with patch.object(operation_log_service, "record_required_audit", side_effect=AuditLogError("audit")):
                    with self.assertRaises(AuditLogError):
                        mutate()
                self.assertEqual(original, service.get_indicator_detail(code))
                self.assertEqual(previous, service._fetch_rows(history))

    def test_indicator_write_legacy_snapshot_is_not_proof_of_field_ownership(self):
        service = self.indicator
        code, pk = self.indicator_codes[0], self.indicator_ids[0]
        with self._indicator_transaction():
            service._db.execute(update(indicator_source).where(
                indicator_source.c.indicator_pk == pk,
            ).values(is_deleted="Y"))
            cases = [
                (self.asset_ids[0], self.field_ids[0], True),
                (self.asset_ids[0], 0, False),
                (self.asset_ids[0], -1, False),
                (self.asset_ids[1], self.field_ids[0], False),
                (self.asset_ids[1], None, True),
            ]
            if self.provider == "sqlite":
                cases.extend([(self.asset_ids[0] + 0.5, self.field_ids[0], False), (self.asset_ids[0], "bad", False)])
            for asset, field, resolved in cases:
                service._db.execute(update(indicator_item).where(
                    indicator_item.c.indicator_pk == pk,
                ).values(source_asset_id=asset, result_field_id=field, result_field_name="snapshot"))
                with self._indicator_reads(calls=2, rows=1):
                    detail = service.get_indicator_detail(code)
                self.assertEqual("configured" if resolved else "unknown", detail["sourceRelationsStatus"])
                self.assertEqual((int(resolved), int(not resolved)),
                                 (detail["sourceCount"], detail["sourceUnknownCount"]))
                self.assertEqual("available" if resolved else "unknown", detail["sources"][0]["availability"])
                if not resolved:
                    self.assertEqual("snapshot", detail["sources"][0]["fieldName"])
                if isinstance(asset, float) or isinstance(field, str):
                    self.assertEqual((None, None), (detail["sourceAssetId"], detail["resultFieldId"]))
                    with self.assertRaises(IndicatorValidationError):
                        service._update_indicator(code, self._indicator_body(id=code, sources=detail["sources"]))
                report = self.report.get_report_detail(self.report_codes[0])
                ref = next(row for row in report["relatedIndicators"] if row["indicatorId"] == code)
                self.assertEqual(detail["sourceRelationsStatus"], ref["sourceRelationsStatus"])

    def test_indicator_write_validates_inferred_owners_at_every_position(self):
        service = self.indicator
        aid, fid = self.asset_ids[0], self.field_ids[2]
        code = self.indicator_codes[0]
        with self._indicator_transaction():
            service._db.execute(insert(asset_table).values(
                asset_id=-aid, table_name=self.prefix + "BAD", schema_name="legacy",
                qualified_name="legacy." + self.prefix + "BAD",
            ))
            prior = service.get_indicator_detail(code)
            owners = [-aid]
            if self.provider == "sqlite":
                # A non-STRICT INTEGER can contain a REAL or TEXT value.
                owners.extend([aid + 0.5, "bad", f"\u00a0{aid}", str(aid).translate(
                    str.maketrans("0123456789", "０１２３４５６７８９"),
                )])
            for owner in owners:
                service._db.execute(update(asset_field).where(
                    asset_field.c.field_id == fid,
                ).values(asset_id=owner))
                for prefix in ([], [{"assetId": aid}]):
                    for source in ({"fieldId": fid}, {"sourceFieldId": str(fid)}, {"assetId": aid, "fieldId": fid}):
                        body = self._indicator_body(sources=[*prefix, source])
                        with self.assertRaises(IndicatorValidationError) as invalid:
                            service._create_indicator(body)
                        self.assertEqual([f"sources[{len(prefix)}].assetId"],
                                         [x["field"] for x in invalid.exception.details])
                        with self.assertRaises(IndicatorValidationError):
                            service._update_indicator(code, dict(body, id=code))
                with self.assertRaises(IndicatorNotFoundError):
                    service.get_indicator_detail(body["id"])
                self.assertEqual(prior, service.get_indicator_detail(code))

    def test_indicator_write_other_sources_never_inherit_the_first_snapshot(self):
        service = self.indicator
        code, pk = self.indicator_codes[0], self.indicator_ids[0]
        other = self.asset_ids[1]
        with self._indicator_transaction():
            start = next_pk(self.profile, indicator_source, indicator_source.c.source_pk)
            cases = [(other, None, True), (other, self.field_ids[0], False), (other, 0, False)]
            if self.provider == "sqlite":
                cases.extend([(other, "bad", False), (1.5, None, False), (f"{other}\u2007", None, False)])
            service._db.insert_rows(indicator_source, [
                dict(source_pk=start + index, indicator_pk=pk, source_asset_id=asset, source_field_id=field,
                     source_order=index + 1) for index, (asset, field, _) in enumerate(cases)
            ])
            with self._indicator_reads(calls=2, rows=2 + len(cases)):
                detail = service.get_indicator_detail(code)
            report = self.report.get_report_detail(self.report_codes[0])
            metric = next(row for row in report["relatedIndicators"] if row["indicatorId"] == code)
            for item in (detail, metric):
                self.assertEqual(2, item["sourceCount"])
                self.assertEqual(len(cases) - 1, item["sourceUnknownCount"])
                self.assertEqual(len(cases) + 1, len(item["sources"]))
                for source, (asset, field, valid) in zip(item["sources"][1:], cases, strict=True):
                    self.assertEqual("available" if valid else "unknown", source["availability"])
                    self.assertEqual(self.live_name if asset == other else "", source["tableName"])
                    self.assertEqual("", source["fieldName"])
                    expected = (asset, field) if isinstance(asset, int) and not isinstance(field, str) else (None, None)
                    self.assertEqual(expected, (source["assetId"], source["fieldId"]))

    def test_indicator_write_never_locks_an_empty_source_range(self):
        service = self.indicator
        body = self._indicator_body()
        edit = dict(body, sources=[{"assetId": self.asset_ids[1]}])

        def updates():
            self.executed_sql.clear()
            service._update_indicator(body["id"], edit)
            return [sql.lower() for sql, _, _ in self.executed_sql
                    if sql.strip().lower().startswith(("update ", "insert "))]

        with self._indicator_transaction():
            service._create_indicator(body)
            self.assertFalse(any("p_indicator_source" in sql for sql in updates() if sql.startswith("update ")))
            statements = updates()
            history = next(i for i, sql in enumerate(statements) if "p_indicator_change_log" in sql)
            retire = next(i for i, sql in enumerate(statements) if "p_indicator_source" in sql)
            self.assertLess(history, retire)
            self.assertEqual(1, len(service.get_indicator_detail(body["id"])["sources"]))

    def test_indicator_write_rechecks_duplicate_code_after_rollback(self):
        service = self.indicator
        code = self.indicator_codes[0]
        before = service.get_indicator_detail(code)
        check = service._ensure_available
        attempts = []

        def stale_preflight(key):
            attempts.append(key)
            if len(attempts) > 1:
                check(key)

        with self._indicator_codes(), patch.object(service, "_ensure_available", side_effect=stale_preflight):
            with self.assertRaises(IndicatorAlreadyExistsError):
                service.create_indicator(self._indicator_body(id=code))
        self.assertEqual([code, code], attempts)
        self.assertEqual(before, service.get_indicator_detail(code))

    def test_indicator_write_proxy_key_collision_is_not_a_code_duplicate(self):
        service = self.indicator
        body = self._indicator_body(sources=[{"assetId": self.asset_ids[0]}])
        allocate = service._next_id
        source_key = service.get_indicator_detail(self.indicator_codes[0])["sources"][0]["relationId"]

        def collide(table, column):
            return source_key if table is indicator_source else allocate(table, column)

        with self._indicator_codes(), patch.object(service, "_next_id", side_effect=collide):
            with self.assertRaises(ConcurrentWriteError):
                service.create_indicator(body)
            with self.assertRaises(IndicatorNotFoundError):
                service.get_indicator_detail(body["id"])
            self.assertEqual([], service._fetch_rows(select(indicator_change_log.c.change_id).where(
                indicator_change_log.c.indicator_id == body["id"]
            )))
