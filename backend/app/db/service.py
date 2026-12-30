"""Shared Core access helpers for business services.

Services keep domain exceptions and transaction coordination here, but do
not assemble SQL strings, quote identifiers, or convert placeholders.
"""

from __future__ import annotations

from .core import (
    execute_core,
    execute_many_core,
    execute_statements_core,
    fetch_all_core,
    iter_row_batches_core,
    next_pk,
    update_rows_core,
)
from .facade import active_transaction_connection, get_db_profile, resolve_db_profile_name


def rows_from_result(columns, rows) -> list[dict]:
    return [dict(zip(columns, row, strict=True)) for row in rows]


class CoreAccess:
    """Thin wrapper that maps infrastructure failures to a service exception."""

    def __init__(self, *, profile_getter, error_factory):
        self._profile_getter = profile_getter
        self._error_factory = error_factory

    def profile(self) -> str:
        return self._profile_getter() or resolve_db_profile_name()

    def _raise(self, fallback: str, error: Exception):
        if isinstance(error, FileNotFoundError):
            raise self._error_factory("数据库配置文件不存在") from error
        if isinstance(error, (KeyError, RuntimeError, ValueError)):
            raise self._error_factory("数据库服务暂不可用，请稍后重试") from error
        raise self._error_factory(fallback) from error

    def provider(self) -> str:
        """Resolve dialect-specific query choices with the same errors as a read."""
        try:
            return get_db_profile(self.profile())["type"]
        except Exception as error:
            self._raise("数据库查询失败", error)

    def for_update(self, statement):
        """Reserve a write before reading the row that owns a mutation."""
        try:
            profile = self.profile()
            config = get_db_profile(profile)
            connection = active_transaction_connection(profile, config=config)
            if connection is None:
                raise RuntimeError("Locking reads require an active database transaction")
            # sqlite3 legacy transaction control starts no transaction for
            # SELECT and SQLite ignores FOR UPDATE. Reserve the writer now.
            if config["type"] == "sqlite" and not connection.in_transaction:
                connection.execute("BEGIN IMMEDIATE")
            return statement.with_for_update()
        except Exception as error:
            self._raise("数据库查询失败", error)

    def fetch_rows(self, statement) -> list[dict]:
        try:
            columns, rows = fetch_all_core(self.profile(), statement)
        except Exception as error:
            self._raise("数据库查询失败", error)
        return rows_from_result(columns, rows)

    def iter_row_batches(self, statement, batch_size: int):
        """Stream one read. Close the iterator when abandoning the result."""
        try:
            yield from iter_row_batches_core(self.profile(), statement, batch_size)
        except Exception as error:
            self._raise("数据库查询失败", error)

    def execute(self, statement) -> int:
        try:
            return execute_core(self.profile(), statement)
        except Exception as error:
            self._raise("数据库执行失败", error)
        return 0

    def execute_many(self, statement, rows) -> int:
        try:
            return execute_many_core(self.profile(), statement, rows)
        except Exception as error:
            self._raise("数据库执行失败", error)
        return 0

    def insert_rows(self, table, rows) -> int:
        """Insert rows of bound values, preserving the caller's transaction."""
        try:
            return execute_many_core(self.profile(), table.insert(), rows, plain_insert=True)
        except Exception as error:
            self._raise("数据库执行失败", error)
        return 0

    def update_rows(self, table, rows, *, timestamp=None) -> int:
        """Update by primary key, preserving the caller's transaction."""
        try:
            return update_rows_core(self.profile(), table, rows, timestamp=timestamp)
        except Exception as error:
            self._raise("数据库执行失败", error)
        return 0

    def execute_statements(self, statements) -> int:
        try:
            return execute_statements_core(self.profile(), statements)
        except Exception as error:
            self._raise("数据库执行失败", error)
        return 0

    def next_pk(self, table, column) -> int:
        try:
            return next_pk(self.profile(), table, column)
        except Exception as error:
            self._raise("数据库查询失败", error)
        return 0
