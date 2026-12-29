"""Root write regressions on the actual SQLite, PostgreSQL and MySQL catalog fixtures."""

import json
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from unittest.mock import patch

from sqlalchemy import delete, insert, select, update

from backend.app.db.core import execute_statements_core, fetch_all_core, next_pk
from backend.app.db.facade import active_transaction_connection, database_transaction
from backend.app.db.tables import root_change_log, root_item
from backend.app.services.root_service import RootAlreadyExistsError, RootNotFoundError, RootService
from backend.tests.test_system_list_pagination_integration import _RecordingCursor


def _item(abbr, cn="测试"):
    return {"abbr": abbr, "cn": cn, "cat": "业务"}


class _Rollback(Exception):
    pass


class RootWriteContract:
    @contextmanager
    def _root_transaction(self):
        # Own one real transaction so no business or audit sample is committed
        # to a provider fixture. SQLite separately exercises both real audits.
        service = RootService()
        with self.assertRaises(_Rollback), database_transaction(), patch(
            "backend.app.services.root_service.operation_log_service.batch_audit"
        ):
            yield service
            raise _Rollback()

    def test_root_write_reads_only_target_and_new_key_as_directory_grows(self):
        with self._root_transaction() as service:
            prefix = "r" + uuid.uuid4().hex
            start = next_pk(self.profile, root_item, root_item.c.root_id)
            fetch = service._db.fetch_rows
            observed = []

            def record(statement):
                rows = fetch(statement)
                observed.append(len(rows))
                return rows

            def bounded(call, reads, sql_limit):
                observed.clear()
                self.executed_sql.clear()
                result = call()
                self.assertEqual(reads, observed)
                self.assertLessEqual(sum("p_root_" in sql for sql, _, _ in self.executed_sql), sql_limit)
                return result

            with patch.object(service._db, "fetch_rows", side_effect=record):
                for lower, upper in ((0, 3), (3, 45)):
                    service._db.insert_rows(root_item, [
                        dict(root_id=start + 2 * i, root_abbr=prefix + str(i), root_cn_name="旧", category_name="样本")
                        for i in range(lower, upper)
                    ])
                    # A legacy directory read followed by local filtering violates the same bound.
                    with self.assertRaises(AssertionError):
                        bounded(lambda: [x for x in service.get_roots() if x["abbr"] == prefix], [0], 1)
                    code = prefix + "new" + str(upper)
                    item = bounded(lambda: service._create_root(_item(code)), [0], 5)
                    with self.assertRaises(RootAlreadyExistsError):
                        service._create_root(item)
                    self.assertEqual([0, 1], observed)
                    before, same = bounded(lambda: service._update_root(code, _item(code, "改")), [1], 4)
                    self.assertEqual((item, "改"), (before, same["cn"]))
                    other = code + "x"
                    before, renamed = bounded(lambda: service._update_root(code, _item(other)), [1, 0], 5)
                    self.assertEqual((same, other), (before, renamed["abbr"]))
                    self.assertEqual(renamed, bounded(lambda: service._delete_root(other), [1], 4))
                    with self.assertRaises(RootNotFoundError):
                        service._delete_root(other)
                    with self.assertRaises(RootAlreadyExistsError):
                        service._create_root(renamed)
                    with self.assertRaises(RootAlreadyExistsError):
                        service._update_root(prefix + "1", renamed)

    def test_root_import_batches_writes_and_chains_repeated_existing_keys(self):
        with self._root_transaction() as service:
            prefix = "r" + uuid.uuid4().hex
            calls = []
            many = _RecordingCursor.executemany

            def capture(cursor, sql, values):
                result = many(cursor, sql, values)
                calls.append(len(values))
                return result

            for n in (2, 48):
                old = [_item(f"{prefix}a{n}c{i}", f"旧{i}") for i in range(n)]
                service.import_roots({"items": old}, summary=True)
                payload = [dict(x, cn="中") for x in old] + [_item(f"{prefix}b{n}c{i}") for i in range(n)]
                payload.append(dict(old[0], cn="末"))
                self.executed_sql.clear()
                calls.clear()
                with patch.object(_RecordingCursor, "executemany", capture):
                    result = service.import_roots({"items": payload}, summary=True)
                self.assertEqual({"inserted": n, "updated": n + 1}, result)
                single = sum("p_root_" in sql for sql, _, _ in self.executed_sql)
                self.assertLessEqual(single + len(calls), 7)
                self.assertEqual([n, n + 1, 2 * n + 1], sorted(calls))
                changes = service._db.fetch_rows(
                    select(root_change_log.c.before_json, root_change_log.c.after_json)
                    .where(root_change_log.c.root_abbr == old[0]["abbr"]).order_by(root_change_log.c.change_id)
                )
                self.assertEqual(3, len(changes))
                self.assertEqual([r["after_json"] for r in changes[:-1]], [r["before_json"] for r in changes[1:]])
                self.assertEqual(["旧0", "中", "末"], [json.loads(r["after_json"])["cn"] for r in changes])
                self.assertEqual("末", service.get_root_detail(old[0]["abbr"])["cn"])

    def test_root_mutations_keep_bigint_identity(self):
        with self._root_transaction() as service:
            key = "r" + uuid.uuid4().hex
            start = 2**40 + next_pk(self.profile, root_item, root_item.c.root_id)
            log = 2**40 + next_pk(self.profile, root_change_log, root_change_log.c.change_id)
            execute_statements_core(self.profile, [
                insert(root_item).values(root_id=start, root_abbr=key, root_cn_name="原", category_name="业务"),
                insert(root_change_log).values(change_id=log, root_id=start, root_abbr=key,
                                               change_type="CREATE_ROOT", operator_name="synthetic"),
            ])
            service.import_roots({"items": [_item(key), _item(key + "a")]}, summary=True)
            service._update_root(key, _item(key + "b"))
            service._delete_root(key + "a")
            changes = service._db.fetch_rows(
                select(root_change_log.c.change_id, root_change_log.c.root_id)
                .where(root_change_log.c.change_id > log).order_by(root_change_log.c.change_id)
            )
            self.assertEqual(list(range(log + 1, log + 5)), [r["change_id"] for r in changes])
            self.assertEqual([start, start + 1] * 2, [r["root_id"] for r in changes])

    def test_root_before_image_is_locked_until_mutation(self):
        service = RootService()
        key = "r" + uuid.uuid4().hex
        pk = next_pk(self.profile, root_item, root_item.c.root_id)
        target = (root_item.c.root_id == pk) & (root_item.c.root_abbr == key)
        execute_statements_core(self.profile, [
            insert(root_item).values(root_id=pk, root_abbr=key, root_cn_name="旧", category_name="业务"),
        ])
        self.addCleanup(execute_statements_core, self.profile, [delete(root_item).where(target)])

        def compete():
            with database_transaction():
                if self.provider == "sqlite":
                    active_transaction_connection(self.profile).execute("PRAGMA busy_timeout = 0")
                    execute_statements_core(self.profile, [update(root_item).where(target).values(root_cn_name="并发")])
                else:
                    fetch_all_core(self.profile, select(root_item.c.root_id).where(target).with_for_update(nowait=True))
                raise AssertionError("root was not protected")

        def check(*_):
            with ThreadPoolExecutor(max_workers=1) as pool:
                error = pool.submit(compete).exception(timeout=10)
            original = getattr(error, "orig", error)
            if self.provider == "sqlite":
                self.assertIn("locked", str(original))
            elif self.provider == "postgres":
                self.assertEqual("55P03", getattr(original, "sqlstate", None), repr(error))
            else:
                self.assertEqual(3572, original.args[0], repr(error))
            raise _Rollback()

        for write in (
            lambda: service.update_root(key, _item(key)),
            lambda: service.delete_root(key),
            lambda: service.import_roots({"items": [_item(key)]}, summary=True),
        ):
            with patch.object(service, "_next_id", side_effect=check), self.assertRaises(_Rollback):
                write()
            self.assertEqual("旧", service.get_root_detail(key)["cn"])
