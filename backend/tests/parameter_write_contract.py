"""Exercise the portal dictionary on the same three providers as catalog paging."""

from contextlib import contextmanager
from functools import partial
from unittest.mock import patch

from sqlalchemy import delete, func, insert, select
from sqlalchemy.sql import operators, visitors

from backend.app.contracts.parameter_dictionary import PORTAL_PARAM_CATEGORIES
from backend.app.db.core import next_pk
from backend.app.db.facade import database_transaction
from backend.app.db.tables import code_category, code_item, manual_code_table
from backend.app.services.common_code_service import MAX_BATCH_CATEGORIES, CommonCodeService, common_code_service
from backend.app.services.operation_log_service import AuditLogError, operation_log_service
from backend.app.services.system_management_service import (
    ParamDictAlreadyExistsError, ParamDictNotFoundError, SystemManagementService, SystemValidationError,
)
from backend.app.services.write_conflicts import ConcurrentWriteError
from backend.tests.catalog_write_checks import assert_row_locked


class _Rollback(Exception):
    pass


_HOME = "UPSTREAM_DB_TYPE"
_OTHER = "UPSTREAM_DEPT"


def _category(pk, code):
    return dict(category_id=pk, category_code=code, category_name="测试分类", is_active="Y")


def _value(pk, code, group=_HOME):
    return dict(item_id=pk, category_code=group, item_code=code, item_name="测试", is_active="N")


def _body(code, group=_HOME):
    return dict(categoryCode=group, code=code, name="测试", value="value", status="enabled")


def _ensure_group(service, code):
    if service._core_fetch(select(code_category.c.category_id).where(code_category.c.category_code == code)):
        return None
    pk = next_pk(service._core.profile(), code_category, code_category.c.category_id)
    service._core_execute([insert(code_category).values(**_category(pk, code))])
    return pk


class ParameterWriteContract:
    @contextmanager
    def _parameter_transaction(self):
        with self.assertRaises(_Rollback), database_transaction() as tx, patch.object(
            operation_log_service, "audit", partial(operation_log_service.audit, transaction=tx)
        ):
            service = SystemManagementService()
            _ensure_group(service, _HOME)
            _ensure_group(service, _OTHER)
            yield service
            raise _Rollback()

    @contextmanager
    def _parameter_reads(self, service, maximum, *, rows=1):
        sizes = []
        fetch = service._core.fetch_rows

        def read(statement):
            result = fetch(statement)
            sizes.append(len(result))
            return result

        self.executed_sql.clear()
        with patch.object(service._core, "fetch_rows", side_effect=read):
            yield
        self.assertTrue(sizes)
        self.assertLessEqual(max(sizes), rows, sizes)
        self.assertLessEqual(len(sizes), maximum, sizes)
        actual = [s for s, _, _ in self.executed_sql if s.lower().lstrip().startswith("select")
                  and any(t.name in s.lower() for t in (code_item, code_category, manual_code_table))]
        self.assertTrue(actual)
        self.assertLessEqual(len(actual), maximum + 1, actual)  # includes MAX for new keys

    def test_parameter_write_bounds_on_small_and_large_groups(self):
        with self._parameter_transaction() as service:
            for size in (3, 65):
                start = next_pk(self.profile, code_item, code_item.c.item_id)
                service._core.insert_rows(code_item, [
                    _value(start + i, f"{self.prefix}{size}_{i}") for i in range(size)
                ])
                body = _body(self.prefix + str(size))
                with self._parameter_reads(service, 4):
                    key = service.create_param_dict(body)["id"]
                with self._parameter_reads(service, 6):
                    self.assertEqual(key, service.update_param_dict(key, body)["id"])
                with self._parameter_reads(service, 6):
                    changed = service.update_param_dict(key, dict(body, code=body["code"] + "A"))
                    self.assertEqual(body["code"] + "A", changed["code"])
                with self._parameter_reads(service, 5), self.assertRaises(ParamDictAlreadyExistsError):
                    service.update_param_dict(key, _body(f"{self.prefix}{size}_1"))
                with self._parameter_reads(service, 8):
                    moved = service.update_param_dict(key, dict(body, categoryCode=_OTHER))
                    self.assertEqual(_OTHER, moved["categoryCode"])
                with self._parameter_reads(service, 5):
                    self.assertEqual("disabled", service.update_param_dict_status(key, "disabled")["status"])
                with self._parameter_reads(service, 4):
                    service.delete_param_dict(key)
                with self.assertRaises(ParamDictNotFoundError):
                    service.delete_param_dict(key)

    def test_parameter_write_portal_counts_and_aliases_stay_bounded(self):
        with self._parameter_transaction() as service:
            count = select(func.count().label("n")).select_from(code_item).where(code_item.c.category_code == _HOME)
            start = next_pk(self.profile, code_item, code_item.c.item_id)
            service._core.insert_rows(code_item, [
                _value(start + i, self.prefix + str(i), _HOME if i < 65 else _HOME.lower()) for i in range(70)
            ])
            actual = service._core_fetch(count)[0]["n"]
            with self._parameter_reads(service, 4, rows=len(PORTAL_PARAM_CATEGORIES)):
                page = service.get_param_dict_categories(portal_only=True)
            self.assertEqual(list(PORTAL_PARAM_CATEGORIES), [row["code"] for row in page])
            group = next(row for row in page if row["code"] == _HOME)
            self.assertTrue(group["configured"])
            self.assertEqual(actual, group["count"])
            self.assertTrue(group["readOnlyReason"])
            with self.assertRaises(SystemValidationError):
                service.update_param_category_status(_HOME, "disabled")
            with self.assertRaises(SystemValidationError):
                service.update_param_dict(str(start), _body(self.prefix, _OTHER))
            with self.assertRaises(SystemValidationError):
                service.update_param_dict_status(str(start + 66), "enabled")

    def test_parameter_write_category_status_only_counts_its_group(self):
        with self._parameter_transaction() as service:
            start = next_pk(self.profile, code_item, code_item.c.item_id)
            service._core.insert_rows(code_item, [_value(start + i, self.prefix + str(i)) for i in range(30)])
            expected = next(r for r in service.get_param_dict_categories() if r["code"] == _HOME)
            with self._parameter_reads(service, 4):
                changed = service.update_param_category_status(_HOME, "disabled")
            self.assertEqual({**expected, "status": "disabled"}, changed)
            counts = [s for s, _, _ in self.executed_sql if code_item.name in s.lower() and "count(" in s.lower()]
            self.assertEqual(1, len(counts))

    def test_parameter_write_manual_and_category_variants_are_read_only(self):
        with self._parameter_transaction() as service:
            start = next_pk(self.profile, code_category, code_category.c.category_id)
            service._core.insert_rows(code_category, [
                _category(start + i, " " * (i + 1) + _HOME) for i in range(22)
            ])
            pk = next_pk(self.profile, manual_code_table, manual_code_table.c.table_id)
            service._core_execute([insert(manual_code_table).values(
                table_id=pk, table_code="\tupſtream_dept\u3000", table_name="历史",
                table_style="enum", status_code="disabled",
            )])
            with self._parameter_reads(service, 4, rows=len(PORTAL_PARAM_CATEGORIES)):
                page = {c["code"]: c for c in service.get_param_dict_categories(portal_only=True)}
            for code in (_HOME, _OTHER):
                self.assertTrue(page[code]["configured"])
                self.assertTrue(page[code]["readOnlyReason"])
                with self.assertRaises(SystemValidationError):
                    service.create_param_dict(_body(self.prefix, code))
                with self.assertRaises(SystemValidationError):
                    service.update_param_category_status(code, "disabled")

    def test_parameter_write_preserves_wide_ids_and_rejects_invalid_paths(self):
        with self._parameter_transaction() as service:
            key = 2**53 + 1
            service._core.insert_rows(code_item, [
                _value(0, self.prefix + "ZERO"), _value(key - 1, self.prefix + "LEFT"),
                _value(key, self.prefix + "RIGHT"), _value(key + 1, self.prefix + "OTHER", _OTHER),
            ])
            for bad in ("²", str(2**63), "9" * 4600):
                with self.assertRaises(ParamDictNotFoundError):
                    service.delete_param_dict(bad)
            for wanted in (0, key):
                changed = service.update_param_dict_status("00" + str(wanted), "enabled")
                self.assertEqual(str(wanted), changed["id"])
            with self.assertRaises(ParamDictAlreadyExistsError):
                service.update_param_dict("0", _body(self.prefix + "LEFT"))
            with self.assertRaises(ParamDictAlreadyExistsError):
                service.update_param_dict(str(key), _body(self.prefix + "OTHER", _OTHER))
            row = service._core_fetch(select(code_item.c.is_active).where(code_item.c.item_id == key - 1))
            self.assertEqual("N", row[0]["is_active"])

    def test_parameter_write_options_match_the_requested_category_on_mysql(self):
        with self._parameter_transaction() as service:
            code = self.prefix + "OTHER"
            spelling = code.lower() if self.provider == "mysql" else code
            category_id = next_pk(self.profile, code_category, code_category.c.category_id)
            key = next_pk(self.profile, code_item, code_item.c.item_id)
            service._core_execute([
                insert(code_category).values(**_category(category_id, spelling)),
                insert(code_item).values(**{**_value(key, "ACTIVE", spelling), "is_active": "Y"}),
            ])
            options = CommonCodeService()
            self.assertEqual([code], options.get_items_batch([code])["categoryCodes"])
            self.assertEqual(code, options.get_items(code)[0]["categoryCode"])
            if self.provider == "mysql":
                for aliases in ([code, spelling], [spelling, code]):
                    options.invalidate([code])
                    batch = options.get_items_batch(aliases)
                    self.assertEqual(aliases, batch["categoryCodes"])
                    self.assertEqual(aliases, [item["categoryCode"] for item in batch["items"]])
                    options.invalidate([spelling])
                    self.assertIsNone(options._get_cached_items(code))
                    self.assertIsNone(options._get_cached_items(spelling))

    def test_parameter_write_mixed_option_cache_keeps_order_and_missing_groups(self):
        with self._parameter_transaction() as service:
            active, empty, missing = (self.prefix + suffix for suffix in ("ACTIVE", "EMPTY", "MISSING"))
            _ensure_group(service, active)
            _ensure_group(service, empty)
            key = next_pk(self.profile, code_item, code_item.c.item_id)
            service._core_execute([
                insert(code_item).values(**{**_value(key, "ONE", active), "is_active": "Y"})
            ])
            options = CommonCodeService()
            options.get_items(active)
            alias = active.lower()
            codes = [empty, alias, missing, active]
            with patch.object(options, "_fetch_rows", wraps=options._fetch_rows) as read:
                batch = options.get_items_batch(codes)
                self.assertEqual(batch, options.get_items_batch(codes))
                read.assert_called_once()
            found = [alias, active] if self.provider == "mysql" else [active]
            self.assertEqual([empty, *found], batch["categoryCodes"])
            self.assertEqual(found, [row["categoryCode"] for row in batch["items"]])
            self.assertEqual([code for code in codes if code not in [empty, *found]], batch["missingCodes"])

    def test_parameter_write_option_batch_uses_one_header_and_item_join(self):
        with self._parameter_transaction() as service:
            references = []
            for size in (2, MAX_BATCH_CATEGORIES):
                code = self.prefix + str(size)
                _ensure_group(service, code)
                missing = [self.prefix + "M" + str(i) for i in range(size - 1)]
                self.executed_sql.clear()
                options = CommonCodeService()
                with patch.object(options, "_fetch_rows", wraps=options._fetch_rows) as fetch:
                    batch = options.get_items_batch([code, *missing])
                fetch.assert_called_once()
                statement = fetch.call_args.args[0]
                (join,) = statement.get_final_froms()
                self.assertTrue(join.isouter)
                self.assertIs(join.right, code_item)
                for predicate in (join.onclause, statement.whereclause):
                    self.assertIsNotNone(predicate)
                    self.assertEqual([[code, *missing]], [
                        node.right.value for node in visitors.iterate(predicate)
                        if getattr(node, "operator", None) is operators.in_op
                        and node.left is code_category.c.category_code
                    ])
                self.assertEqual([code], batch["categoryCodes"])
                self.assertEqual(missing, batch["missingCodes"])
                self.assertEqual([], batch["items"])
                reads = [sql.lower() for sql, _, _ in self.executed_sql
                         if sql.lstrip().lower().startswith("select") and code_item.name in sql.lower()]
                self.assertEqual(1, len(reads))
                # A UNION of one catalog lookup per key defeats the single
                # round trip. Only the input values may grow with the batch.
                references.append(reads[0].count(code_category.name))
            self.assertGreater(references[0], 0)
            self.assertEqual(references[0], references[1])

    @contextmanager
    def _committed_parameter(self):
        service = SystemManagementService()
        key = next_pk(self.profile, code_item, code_item.c.item_id)
        with database_transaction():
            group_id = _ensure_group(service, _HOME)
            service._core_execute([insert(code_item).values(**_value(key, self.prefix))])
        try:
            yield service, key
        finally:
            with database_transaction():
                service._core_execute([delete(code_item).where(
                    code_item.c.item_id == key, code_item.c.item_code == self.prefix,
                )])
                if group_id is not None:
                    service._core_execute([delete(code_category).where(
                        code_category.c.category_id == group_id, code_category.c.category_code == _HOME,
                    )])

    def test_parameter_write_concurrent_first_item_is_not_a_legacy_orphan(self):
        # Simulate a header miss just before the other transaction committed
        # both rows. Read the actual item and recheck against the real header.
        with self._committed_parameter() as (service, key):
            fetch = service._core_fetch
            missed = []

            def stale_header(statement):
                result = fetch(statement)
                if not missed and result and "category_id" in result[0]:
                    missed.append(result[0]["category_code"])
                    return []
                return result

            with patch.object(service, "_core_fetch", side_effect=stale_header):
                with self.assertRaises(ConcurrentWriteError):
                    service.create_param_dict(_body(self.prefix + "NEW"))
            self.assertEqual([_HOME], missed)
            self.assertEqual(self.prefix, service._param_item(key, _HOME)["code"])

    def test_parameter_write_locks_before_mutation_and_rolls_back_failed_audit(self):
        with self._committed_parameter() as (service, key), patch.object(common_code_service, "invalidate") as clear:
            def stop(_):
                assert_row_locked(self, code_item.c.item_id, key)
                raise _Rollback()

            with patch.object(service, "_core_execute", side_effect=stop), self.assertRaises(_Rollback):
                service.delete_param_dict(str(key))
            with patch.object(operation_log_service, "record_required_audit", side_effect=AuditLogError("audit")):
                with self.assertRaises(AuditLogError):
                    service.delete_param_dict(str(key))
            clear.assert_not_called()
            actual = service._core_fetch(select(code_item.c.item_code).where(code_item.c.item_id == key))
            self.assertEqual(self.prefix, actual[0]["item_code"])

    def test_parameter_write_key_collision_is_not_a_business_duplicate(self):
        with self._committed_parameter() as (service, key):
            with patch.object(service, "_core_next", return_value=key), self.assertRaises(ConcurrentWriteError):
                service.create_param_dict(_body(self.prefix + "NEW"))
            with self.assertRaises(ParamDictAlreadyExistsError):
                service.create_param_dict(_body(self.prefix))
            check = service._ensure_item_available
            attempts = []

            def stale(item):
                attempts.append(item["code"])
                if len(attempts) > 1:
                    check(item)

            with patch.object(service, "_ensure_item_available", side_effect=stale):
                with self.assertRaises(ParamDictAlreadyExistsError):
                    service.create_param_dict(_body(self.prefix))
            self.assertEqual([self.prefix, self.prefix], attempts)
