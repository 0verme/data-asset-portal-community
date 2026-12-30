"""Bound manual writes, group ownership and audited conflicts on all catalog providers."""

from contextlib import contextmanager
from functools import partial
from unittest.mock import patch

from sqlalchemy import delete, insert, select

from backend.app.db.core import next_pk
from backend.app.db.facade import database_transaction
from backend.app.db.manual_governance import registration
from backend.app.db.tables import code_category, code_item, manual_code_table as header
from backend.app.services.manual_code_table_service import (
    ManualCodeTableAlreadyExistsError, ManualCodeTableNotFoundError, ManualCodeTableService,
    ManualCodeTableValidationError, ManualCodeValueAlreadyExistsError, ManualCodeValueNotFoundError,
)
from backend.app.services.operation_log_service import AuditLogError, operation_log_service
from backend.app.services.write_conflicts import ConcurrentWriteError
from backend.tests.catalog_write_checks import assert_row_locked


class _Rollback(Exception):
    pass


def _header(pk, code):
    return dict(table_id=pk, table_code=code, table_name="历史", table_style="enum", status_code="disabled")


def _value(pk, group, code):
    return dict(item_id=pk, category_code=group, item_code=code, item_name="历史条目",
                item_value="unchanged", display_order=1, is_active="N")


def _body(code):
    return dict(tableCode=code, tableName="测试", style="enum", status="enabled")


class ManualWriteContract:
    @contextmanager
    def _manual_transaction(self):
        service = ManualCodeTableService()
        with self.assertRaises(_Rollback), database_transaction() as tx, patch.object(
            operation_log_service, "audit", partial(operation_log_service.audit, transaction=tx)
        ):
            yield service
            raise _Rollback()

    @contextmanager
    def _manual_reads(self, service, *, calls, rows=1):
        counts = []
        fetch = service._db.fetch_rows

        def record(statement):
            result = fetch(statement)
            counts.append(len(result))
            return result

        self.executed_sql.clear()
        with patch.object(service._db, "fetch_rows", side_effect=record):
            yield
        self.assertLessEqual(max(counts, default=0), rows, counts)
        self.assertLessEqual(len(counts), calls)
        # Driver-level check includes MAX for a newly allocated ID.
        reads = [sql for sql, _, _ in self.executed_sql if sql.lstrip().lower().startswith("select")
                 and any(table.name in sql.lower() for table in (header, code_item, code_category))]
        self.assertTrue(reads)
        self.assertLessEqual(len(reads), calls + 1, reads)

    def test_manual_write_header_bounds_do_not_depend_on_directory_size(self):
        with self._manual_transaction() as service:
            start = next_pk(self.profile, header, header.c.table_id)
            for low, high in ((0, 3), (3, 65)):
                service._db.insert_rows(header, [
                    _header(start + 3 * i, self.prefix + str(i)) for i in range(low, high)
                ])
                with self.assertRaises(AssertionError):
                    with self._manual_reads(service, calls=1):
                        any(row["tableCode"] == self.prefix for row in service.get_tables())
                code = self.prefix + "NEW" + str(high)
                with self._manual_reads(service, calls=5):
                    key = service.create_table(_body(code))["id"]
                with self._manual_reads(service, calls=1), self.assertRaises(ManualCodeTableAlreadyExistsError):
                    service.create_table(_body(code.lower()))
                with self._manual_reads(service, calls=2):
                    self.assertEqual(code, service.update_table(key, _body(code.lower()))["tableCode"])
                with self._manual_reads(service, calls=8), self.assertRaises(ManualCodeTableAlreadyExistsError):
                    service.update_table(key, _body(self.prefix + "0"))
                with self._manual_reads(service, calls=8):
                    self.assertEqual(key, service.update_table(key, _body(code + "X"))["id"])
                with self._manual_reads(service, calls=3):
                    service.delete_table(key)

    def test_manual_write_large_groups_read_at_most_one_row_per_query(self):
        with self._manual_transaction() as service:
            code = self.prefix + "GROUP"
            pk = next_pk(self.profile, header, header.c.table_id)
            start = next_pk(self.profile, code_item, code_item.c.item_id)
            service._db.execute(insert(header).values(**_header(pk, code)))
            for low, high in ((0, 3), (3, 65)):
                service._db.insert_rows(code_item, [
                    _value(start + 3 * i, code, f"ITEM_{i}") for i in range(low, high)
                ])
                body = dict(code="item_0", label="更新", status="enabled")
                with self.assertRaises(AssertionError):
                    with self._manual_reads(service, calls=1):
                        service._fetch_rows(select(code_item.c.category_code).where(code_item.c.category_code == code))
                with self._manual_reads(service, calls=5), self.assertRaises(ManualCodeValueAlreadyExistsError):
                    service.create_code_value(pk, body)
                with self._manual_reads(service, calls=6):
                    self.assertEqual("ITEM_0", service.update_code_value(pk, start, body)["code"])
                with self._manual_reads(service, calls=6), self.assertRaises(ManualCodeValueAlreadyExistsError):
                    service.update_code_value(pk, start, dict(body, code="ITEM_1"))
                with self._manual_reads(service, calls=6):
                    created = service.create_code_value(pk, dict(body, code="other"))
                with self._manual_reads(service, calls=7):
                    service.update_code_value(pk, created["id"], dict(body, code="renamed"))
                with self._manual_reads(service, calls=6):
                    service.update_code_value_status(pk, created["id"], "disabled")
                with self._manual_reads(service, calls=5):
                    service.delete_code_value(pk, created["id"])
                with self._manual_reads(service, calls=3), self.assertRaises(ManualCodeTableValidationError):
                    service.update_table(pk, _body(code + "X"))
                self.assertFalse(any("count(" in sql.lower() for sql, _, _ in self.executed_sql))
                with self._manual_reads(service, calls=3), self.assertRaises(ManualCodeTableValidationError):
                    service.delete_table(pk)
                self.assertFalse(any("count(" in sql.lower() for sql, _, _ in self.executed_sql))

    def test_manual_write_unfiltered_page_counts_once_but_preserves_group_stats(self):
        with self._manual_transaction() as service:
            pk = next_pk(self.profile, header, header.c.table_id)
            start = next_pk(self.profile, code_item, code_item.c.item_id)
            service._db.execute(insert(header).values(**_header(pk, self.prefix)))
            service._db.insert_rows(code_item, [_value(start + i, self.prefix, f"X{i}") for i in range(5)])
            for keyword, status, total, calls in (("  ", "", 5, 3), ("X1", "", 1, 4), ("", "enabled", 0, 4)):
                with self._manual_reads(service, calls=calls, rows=2):
                    result = service.get_code_values_page(pk, keyword=keyword, status=status, page_size=2, page=80)
                self.assertEqual((total, 5), (result["total"], result["stats"]["total"]))
                self.assertEqual(["X4" if total == 5 else "X1"] if total else [], [v["code"] for v in result["items"]])

    def test_manual_write_legacy_owners_cannot_be_claimed_by_another_header(self):
        with self._manual_transaction() as service:
            pk = next_pk(self.profile, header, header.c.table_id)
            category_id = next_pk(self.profile, code_category, code_category.c.category_id)
            item_id = next_pk(self.profile, code_item, code_item.c.item_id)
            for i, (suffix, alias) in enumerate((("GROSS", "groß"), ("OFFICE", "oﬃce"), ("DISK", "dıſk"))):
                code = self.prefix + suffix
                raw = "\u3000" + self.prefix.lower() + alias + "\t"
                self.assertEqual(code, raw.strip().upper())
                service._db.execute(insert(header).values(**_header(pk + 2 * i, raw)))
                with self.assertRaises(ManualCodeTableValidationError):
                    service.create_table(_body(code))
                current = pk + 2 * i + 1
                service._db.execute(insert(header).values(**_header(current, code)))
                service._db.execute(insert(code_item).values(**_value(item_id + i, code, "ITEM")))
                for owner in (current - 1, current):
                    self.assertEqual("ITEM", service.get_code_value(owner, item_id + i)["code"])
                    with self.assertRaises(ManualCodeTableValidationError):
                        service.delete_code_value(owner, item_id + i)
                self.assertEqual(code, service.update_table(current, _body(code))["tableCode"])
                service._db.execute(insert(code_category).values(
                    category_id=category_id + i, category_code=raw + " ", category_name="专属",
                ))
                # Remove the alias header. Category ownership must still protect the group.
                service._db.execute(delete(header).where(header.c.table_id == current - 1))
                with self.assertRaises(ManualCodeTableValidationError):
                    service.delete_code_value(current, item_id + i)

    def test_manual_write_matching_collation_does_not_hide_different_raw_items(self):
        with self._manual_transaction() as service:
            pk = next_pk(self.profile, header, header.c.table_id)
            start = next_pk(self.profile, code_item, code_item.c.item_id)
            service._db.execute(insert(header).values(**_header(pk, self.prefix)))
            service._db.execute(insert(code_item).values(**_value(start, self.prefix, "OLD")))
            aliases = [self.prefix.lower(), self.prefix + " ", " " + self.prefix]
            if self.provider == "mysql":
                aliases.extend(["Ｄ" + self.prefix[1:], "Ḋ" + self.prefix[1:]])
            for alias in aliases:
                with self.subTest(alias=alias):
                    service._db.execute(insert(code_item).values(**_value(start + 1, alias, "ALIAS")))
                    with self.assertRaises(ManualCodeTableValidationError):
                        service.update_code_value_status(pk, start, "enabled")
                    self.assertEqual("disabled", service.get_code_value(pk, start)["status"])
                    service._db.execute(delete(code_item).where(code_item.c.item_id == start + 1))

    def test_manual_write_protects_claimed_and_unbound_groups(self):
        with self._manual_transaction() as service:
            pk = next_pk(self.profile, header, header.c.table_id)
            for i, asset in enumerate((None, self.asset_ids[0])):
                service._db.execute(insert(header).values(**_header(pk + i, self.prefix + str(i))))
                service._db.execute(insert(registration).values(
                    table_id=pk + i, asset_id=asset, governance_kind="MAPPING", purpose="测试",
                    maintenance_source_kind="UPSTREAM", maintainer_principal="tester", row_version=1,
                ))
                with self.assertRaises(ManualCodeTableValidationError):
                    service.update_table(pk + i, _body(self.prefix + "NEW"))
                with self.assertRaises(ManualCodeTableValidationError):
                    service.create_code_value(pk + i, {"code": "NEW", "label": "新增"})
                with self.assertRaises(ManualCodeTableValidationError):
                    service.delete_table(pk + i)

    def test_manual_write_numeric_paths_reject_damaged_keys_and_keep_zero(self):
        with self._manual_transaction() as service:
            # Exercise the internal second parse after the original URL was normalized.
            self.assertEqual(0, service._parse_id(0))
            self.assertEqual(0, service._parse_code_value_id(0))
            self.assertEqual(0, service._parse_id("００"))
            for invalid in ("²", "⓪", "+0", "-0", "0.0", str(2**63), "9" * 5000):
                with self.assertRaises(ManualCodeTableNotFoundError):
                    service.get_table(invalid)
                with self.assertRaises(ManualCodeValueNotFoundError):
                    service._parse_code_value_id(invalid)

    def test_manual_write_exact_bigint_and_cross_group_checks(self):
        with self._manual_transaction() as service:
            key = 2**53 + 1
            service._db.insert_rows(header, [_header(key - 1, self.prefix), _header(key, self.prefix + "B")])
            service._db.insert_rows(code_item, [
                _value(key - 1, self.prefix, "A"), _value(key, self.prefix + "B", "B"),
            ])
            with self.assertRaises(ManualCodeValueNotFoundError):
                service.update_code_value_status(key - 1, key, "enabled")
            self.assertEqual(str(key), service.update_table(str(key), _body(self.prefix + "B"))["id"])
            self.assertEqual(str(key), service.update_code_value(key, key, dict(code="C", label="改"))["id"])
            self.assertEqual("A", service.get_code_value(key - 1, key - 1)["code"])
            self.assertEqual("C", service.get_code_value(key, key)["code"])
            self.assertEqual([{"item_value": "unchanged"}], service._fetch_rows(
                select(code_item.c.item_value).where(code_item.c.item_id == key)))
            service.delete_code_value(key, str(key))
            service.delete_table(key)
            self.assertEqual(self.prefix, service.get_table(key - 1)["tableCode"])

    @contextmanager
    def _committed_manual_group(self):
        service = ManualCodeTableService()
        pk = next_pk(self.profile, header, header.c.table_id)
        item = next_pk(self.profile, code_item, code_item.c.item_id)
        with database_transaction():
            service._execute([insert(header).values(**_header(pk, self.prefix)),
                              insert(code_item).values(**_value(item, self.prefix, "OLD"))])
        try:
            yield service, pk, item
        finally:
            with database_transaction():
                service._execute([
                    delete(code_item).where(code_item.c.category_code == self.prefix),
                    delete(header).where(header.c.table_id == pk, header.c.table_code == self.prefix),
                ])

    def test_manual_write_lock_before_detail_and_failed_audit_rollback(self):
        with self._committed_manual_group() as (service, pk, item):
            before = service.get_code_value(pk, item)

            def stop(_):
                assert_row_locked(self, header.c.table_id, pk)
                raise _Rollback()

            for mutate in (lambda: service.update_code_value_status(pk, item, "enabled"),
                           lambda: service.delete_code_value(pk, item)):
                with patch.object(service, "get_table", side_effect=stop), self.assertRaises(_Rollback):
                    mutate()
                with patch.object(operation_log_service, "record_required_audit", side_effect=AuditLogError("audit")):
                    with self.assertRaises(AuditLogError):
                        mutate()
                self.assertEqual(before, service.get_code_value(pk, item))

    def test_manual_write_rechecks_only_business_keys_after_rollback(self):
        with self._committed_manual_group() as (service, pk, item):
            body = dict(code="NEW", label="测试")
            with patch.object(service, "_next_code_value_id", return_value=item):
                with self.assertRaises(ConcurrentWriteError):
                    service.create_code_value(pk, body)
            with patch.object(service, "_next_id", return_value=pk):
                with self.assertRaises(ConcurrentWriteError):
                    service.create_table(_body(self.prefix + "NEW"))
            attempts = []
            check = service._ensure_item_available

            def stale(group, code):
                attempts.append((group, code))
                if len(attempts) > 1:
                    check(group, code)

            with patch.object(service, "_ensure_item_available", side_effect=stale):
                with self.assertRaises(ManualCodeValueAlreadyExistsError):
                    service.create_code_value(pk, dict(body, code="OLD"))
            self.assertEqual([(self.prefix, "OLD")] * 2, attempts)
            self.assertEqual("OLD", service.get_code_value(pk, item)["code"])
