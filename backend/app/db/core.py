"""SQLAlchemy Core execution boundary for portable application CRUD."""

from __future__ import annotations

from contextlib import closing, nullcontext

from sqlalchemy import Select, bindparam, func, select
from sqlalchemy.dialects import postgresql
from sqlalchemy.sql import visitors
from sqlalchemy.sql.ddl import ExecutableDDLElement
from sqlalchemy.sql.elements import ColumnClause, TextClause
from sqlalchemy.sql.expression import ClauseElement

from .facade import (
    _commit_if_needed,
    _normalize_jdbc_bind_params,
    _rollback_if_needed,
    active_snapshot_executor,
    active_transaction_connection,
    connect_with_profile,
    get_db_profile,
    get_engine,
)
from .metadata import LOGICAL_SCHEMA
from .registry import get_provider
from .write_target import (
    EffectiveWriteTarget,
    WriteTargetError,
    resolve_write_target,
    rewrite_logical_schema,
    sql_has_write_keyword,
    validate_connection_target,
    validate_cursor_target,
    validate_write_sql,
)


def _schema_translate_map(config: dict) -> dict:
    provider = get_provider(config["type"])
    physical_schema = provider.physical_schema(config)
    if provider.name == "postgres" and physical_schema:
        # PostgreSQL's configured search_path and raw SQL identifiers are
        # unquoted, so their effective name is stripped and folded to lower case.
        physical_schema = physical_schema.strip().lower()
    return {LOGICAL_SCHEMA: physical_schema}


def _compile_statement(profile: str, statement, dialect=None, *, config=None):
    """Compile Core for a raw DB-API connection and keep the compiled object.

    The compiled object is returned so callers can rely on SQLAlchemy's own
    positional bind metadata (``positiontup``) instead of guessing parameter
    order from Python mappings.
    """
    config = get_db_profile(profile) if config is None else config
    provider = get_provider(config["type"])
    dialect = dialect or postgresql.dialect(paramstyle="qmark")
    compiled = statement.compile(
        dialect=dialect,
        compile_kwargs={"render_postcompile": True},
    )
    physical_schema = provider.physical_schema(config)
    if provider.name == "postgres" and physical_schema:
        physical_schema = physical_schema.strip().lower()
    sql = str(compiled)
    target = EffectiveWriteTarget(
        provider=provider.name,
        database=config.get("database"),
        schema=physical_schema or None,
    )
    sql = rewrite_logical_schema(sql, target)
    return sql, compiled, provider


def _compile_for_jdbc(profile: str, statement, dialect=None, *, config=None):
    """Compile Core for a raw DB-API connection and return its provider.

    The provider is returned so raw cursor callers can apply provider-specific
    bind normalization without loading the same profile a second time.
    """
    sql, compiled, provider = _compile_statement(
        profile, statement, dialect, config=config
    )
    # SQLAlchemy constructs a fresh parameter mapping on each access.
    # Materialize it once, even for long, repeated positional bind lists.
    values = compiled.params
    params = tuple(values[name] for name in compiled.positiontup) if compiled.positiontup else values
    return sql, params, provider


def _compile(profile: str, statement, dialect=None):
    """Compile Core for a raw DB-API connection."""
    sql, params, _provider = _compile_for_jdbc(profile, statement, dialect)
    return sql, params


def _is_core_statement(statement) -> bool:
    return isinstance(statement, (ClauseElement, TextClause))


def _normalize_core_statement(statement):
    if _is_core_statement(statement):
        return statement
    raise TypeError("statement must be a SQLAlchemy Core clause or text()")


def _preflight_core_statement(profile: str, statement, config: dict, dialect=None):
    """Compile and validate a Core write before acquiring or using a connection."""
    provider = get_provider(config["type"]).name
    if isinstance(statement, TextClause):
        if sql_has_write_keyword(statement.text, provider):
            raise WriteTargetError(
                "TextClause DML/DDL is not an authorized write path; use Core tables "
                "or the controlled SQL facade"
            )
        return False, None, None

    sql, compiled, provider = _compile_statement(
        profile, statement, dialect=dialect, config=config
    )
    if not sql_has_write_keyword(sql, provider.name):
        return False, None, (sql, compiled, provider)
    target = resolve_write_target(config)
    validate_write_sql(sql, target)
    return True, target, (sql, compiled, provider)


def fetch_all_core(profile: str, statement):
    """Execute a SQLAlchemy Select and return the facade's columns/rows shape."""
    statement = _normalize_core_statement(statement)
    config = get_db_profile(profile)
    shared = active_transaction_connection(profile, config=config)
    engine = get_engine(profile, config=config)
    executor = active_snapshot_executor()
    if executor is not None or (engine is not None and shared is None):
        scope = nullcontext(executor) if executor is not None else engine.connect()
        with scope as connection:
            result = connection.execution_options(
                schema_translate_map=_schema_translate_map(config)
            ).execute(statement)
            return list(result.keys()), [tuple(row) for row in result.fetchall()]

    connection = shared or connect_with_profile(profile, config=config)
    owns_connection = shared is None
    cursor = connection.cursor()
    try:
        sql, params, provider = _compile_for_jdbc(
            profile,
            statement,
            engine.dialect if engine is not None else None,
            config=config,
        )
        cursor.execute(sql, _normalize_jdbc_bind_params(provider, params))
        columns = [item[0] for item in cursor.description] if cursor.description else []
        return columns, cursor.fetchall()
    finally:
        cursor.close()
        if owns_connection:
            connection.close()


def iter_row_batches_core(profile: str, statement: Select, batch_size: int):
    """Read one Core SELECT. The consumer must exhaust or close this iterator.

    A server cursor reserves the connection until closed. Never interleave
    other statements on it, in particular on an unbuffered MySQL connection.
    """
    if type(batch_size) is not int or batch_size <= 0:
        raise ValueError("batch_size must be a positive integer")
    if not isinstance(statement, Select):
        raise TypeError("streaming requires a Core Select")
    # A Select can itself carry a data-modifying CTE or a locking subquery.
    for node in visitors.iterate(statement):
        if (
            isinstance(node, (TextClause, ExecutableDDLElement))
            or (isinstance(node, ColumnClause) and node.is_literal)
            or node.is_dml
            or (isinstance(node, Select) and node._for_update_arg is not None)
        ):
            raise WriteTargetError("streaming requires a read-only Core Select")

    config = get_db_profile(profile)
    shared = active_transaction_connection(profile, config=config)
    engine = get_engine(profile, config=config)
    if engine is not None and shared is None:
        with engine.connect().execution_options(
            schema_translate_map=_schema_translate_map(config), yield_per=batch_size,
        ) as connection:
            with connection.execute(statement) as result:
                for rows in result.mappings().partitions(batch_size):
                    yield [dict(row) for row in rows]
        return

    # Keep the caller's transaction, including its uncommitted changes.
    # JDBC has no SQLAlchemy Engine and uses this path for owned reads too.
    sql, params, provider = _compile_for_jdbc(
        profile, statement, engine.dialect if engine is not None else None,
        config=config,
    )
    cursor_factory = getattr(provider, "streaming_cursor", None)
    if cursor_factory is None:
        raise RuntimeError("Provider does not support streaming on a raw connection")
    scope = (
        nullcontext(shared) if shared is not None
        else closing(connect_with_profile(profile, config=config))
    )
    with scope as connection:
        with closing(cursor_factory(connection, batch_size)) as cursor:
            cursor.execute(sql, _normalize_jdbc_bind_params(provider, params))
            columns = [item[0] for item in cursor.description]
            while rows := cursor.fetchmany(batch_size):
                yield [dict(zip(columns, row, strict=True)) for row in rows]


def _execute_on_shared_or_owned(
    profile: str,
    runner,
    *,
    config: dict,
    target: EffectiveWriteTarget | None,
    has_writes: bool,
):
    """Run write work on the active transaction connection or a dedicated one."""
    shared = active_transaction_connection(profile, config=config)
    engine = get_engine(profile, config=config)
    if engine is not None and shared is None:
        with engine.begin() as connection:
            if has_writes:
                validate_connection_target(connection, config, target)
            return runner(connection, engine=engine, shared=False, config=config)

    connection = shared or connect_with_profile(profile, config=config)
    try:
        if has_writes:
            validate_connection_target(connection, config, target)
        result = runner(connection, engine=engine, shared=shared is not None, config=config)
        if shared is None:
            _commit_if_needed(connection)
        return result
    except Exception:
        if shared is None:
            _rollback_if_needed(connection)
        raise
    finally:
        if shared is None:
            connection.close()


def execute_core(profile: str, statement) -> int:
    """Execute a SQLAlchemy Insert/Update/Delete and return affected rows."""
    statement = _normalize_core_statement(statement)
    config = get_db_profile(profile)
    engine = get_engine(profile, config=config)
    has_writes, target, _compiled_info = _preflight_core_statement(
        profile, statement, config, engine.dialect if engine is not None else None
    )

    def _run(connection, *, engine, shared, config):
        if engine is not None and not shared:
            result = connection.execution_options(
                schema_translate_map=_schema_translate_map(config)
            ).execute(statement)
            return int(result.rowcount or 0)
        cursor = connection.cursor()
        try:
            sql, params, provider = _compile_for_jdbc(
                profile,
                statement,
                engine.dialect if engine is not None else None,
                config=config,
            )
            cursor.execute(sql, _normalize_jdbc_bind_params(provider, params))
            return int(cursor.rowcount or 0)
        finally:
            cursor.close()

    return _execute_on_shared_or_owned(
        profile, _run, config=config, target=target, has_writes=has_writes
    )


def execute_core_on_cursor(profile: str, cursor, statement) -> int:
    """Execute one Core statement on a caller-owned DB-API cursor.

    This is used by infrastructure code that already owns a transaction or
    cursor (for example the required audit writer).  Compilation remains in
    this module so callers never handle physical schemas or placeholders.
    """
    statement = _normalize_core_statement(statement)
    config = get_db_profile(profile)
    engine = get_engine(profile, config=config)
    has_writes, target, _compiled_info = _preflight_core_statement(
        profile, statement, config, engine.dialect if engine is not None else None
    )
    if has_writes:
        validate_cursor_target(cursor, config, target)
    sql, params, provider = _compile_for_jdbc(
        profile,
        statement,
        engine.dialect if engine is not None else None,
        config=config,
    )
    cursor.execute(sql, _normalize_jdbc_bind_params(provider, params))
    return int(getattr(cursor, "rowcount", 0) or 0)


def execute_core_on_connection(profile: str, connection, statement) -> int:
    """Execute one Core statement on a caller-owned DB-API connection."""
    statement = _normalize_core_statement(statement)
    config = get_db_profile(profile)
    engine = get_engine(profile, config=config)
    has_writes, target, _compiled_info = _preflight_core_statement(
        profile, statement, config, engine.dialect if engine is not None else None
    )
    if has_writes:
        validate_connection_target(connection, config, target)
    cursor = connection.cursor()
    try:
        sql, params, provider = _compile_for_jdbc(
            profile,
            statement,
            engine.dialect if engine is not None else None,
            config=config,
        )
        cursor.execute(sql, _normalize_jdbc_bind_params(provider, params))
        return int(getattr(cursor, "rowcount", 0) or 0)
    finally:
        cursor.close()


def _execute_many_jdbc_batch(
    profile, cursor, statement, payloads, compile_dialect, config, precompiled=None
):
    """Execute one homogeneous payload through the JDBC driver's batch API.

    The statement is compiled once from the first row; every later row only
    produces a bind-parameter tuple in the compiled statement's positional
    order, and JayDeBeApi turns the whole sequence into one
    ``prepareStatement`` + ``addBatch`` + ``executeBatch`` cycle.

    ``None`` is returned when the payload cannot use this fast path so the
    caller can fall back to per-row execution *before* anything has been sent
    to the database: non-insert statements, heterogeneous mappings, and
    statements whose compiled bind parameters do not match the row keys (for
    example an extra WHERE bind or a Python-side default).
    """
    if not hasattr(statement, "values"):
        return None
    if not callable(getattr(cursor, "executemany", None)):
        return None
    first = payloads[0]
    sql, compiled, provider = precompiled or _compile_statement(
        profile, statement.values(**first), compile_dialect, config=config
    )
    positiontup = tuple(compiled.positiontup or ())
    if not positiontup or set(positiontup) != set(first):
        return None
    parameter_rows = []
    for payload in payloads:
        if payload.keys() != first.keys():
            return None
        parameter_rows.append(tuple(payload[name] for name in positiontup))
    cursor.executemany(
        sql,
        [_normalize_jdbc_bind_params(provider, row) for row in parameter_rows],
    )
    return _jdbc_batch_rowcount(cursor, len(parameter_rows))


def _jdbc_batch_rowcount(cursor, attempted: int) -> int:
    """Interpret ``cursor.rowcount`` after a JDBC ``executeBatch()``.

    JayDeBeApi stores ``sum(executeBatch())`` in ``cursor.rowcount``.  JDBC
    drivers may report ``SUCCESS_NO_INFO`` for batched statements, which makes
    that sum unusable, so a successful batch with a negative total is reported
    as the number of attempted rows instead of a bogus value.  A failed batch
    raises before this helper is reached and must never be retried here.
    """
    rowcount = getattr(cursor, "rowcount", None)
    if rowcount is None:
        return attempted
    try:
        rowcount = int(rowcount)
    except (TypeError, ValueError):
        return attempted
    return rowcount if rowcount >= 0 else attempted


def _execute_bound_rows(cursor, precompiled, rows):
    """Reuse the validated INSERT or primary-key UPDATE on a shared native DB-API connection.

    Only the two bound-row entry points opt in. Fall back before sending
    any row if defaults or provider-specific binds change the parameter set.
    Never retry a failed executemany in the same transaction.
    """
    sql, compiled, _ = precompiled
    if not callable(getattr(cursor, "executemany", None)) or compiled.returning:
        return None
    if compiled.params.keys() != rows[0].keys():
        return None
    params = [compiled.construct_params(row) for row in rows]
    if compiled.positiontup:
        params = [tuple(values[key] for key in compiled.positiontup) for values in params]
    cursor.executemany(sql, params)
    return _jdbc_batch_rowcount(cursor, len(rows))


def update_rows_core(profile: str, table, rows, *, timestamp=None) -> int:
    """Bind a homogeneous batch by its single primary key, in input order."""
    payloads = [dict(row) for row in rows]
    if not payloads:
        return 0
    keys = list(table.primary_key.columns)
    names = payloads[0].keys()
    if len(keys) != 1 or keys[0].name not in names or len(names) < 2:
        raise ValueError("A batch update requires one primary key and values")
    pk = keys[0]
    if not names <= set(table.c.keys()) or any(
        row.keys() != names or row[pk.name] is None or any(isinstance(v, ClauseElement) for v in row.values())
        for row in payloads
    ):
        raise ValueError("A batch update requires homogeneous, bound values")
    values = {name: bindparam(name) for name in names if name != pk.name}
    if timestamp is not None:
        if timestamp.table is not table or timestamp.name in names:
            raise ValueError("Invalid batch timestamp column")
        values[timestamp.name] = func.current_timestamp()
    key = "_match_pk"
    if key in table.c:
        raise ValueError("Reserved batch bind name")
    statement = table.update().where(pk == bindparam(key)).values(values)
    for row in payloads:
        row[key] = row.pop(pk.name)
    return _execute_many(profile, statement, payloads, bound_update=True)


def execute_many_core(profile: str, statement, rows, *, plain_insert=False) -> int:
    """Execute one Core statement for each parameter mapping on a single connection."""
    statement = _normalize_core_statement(statement)
    payloads = [dict(row) for row in (rows or [])]
    if not payloads:
        return 0
    if plain_insert:
        if not getattr(statement, "is_insert", False) or not payloads[0] or any(
            row.keys() != payloads[0].keys() or any(isinstance(value, ClauseElement) for value in row.values())
            for row in payloads
        ):
            raise ValueError("A batch insert requires homogeneous, bound values")
    return _execute_many(profile, statement, payloads, plain_insert=plain_insert)


def _execute_many(profile, statement, payloads, *, plain_insert=False, bound_update=False):
    config = get_db_profile(profile)
    engine = get_engine(profile, config=config)
    preflight_statement = statement
    if not bound_update and hasattr(statement, "values"):
        preflight_statement = statement.values(**payloads[0])
    has_writes, target, precompiled = _preflight_core_statement(
        profile, preflight_statement, config, engine.dialect if engine is not None else None
    )

    def _run(connection, *, engine, shared, config):
        if engine is not None and not shared:
            result = connection.execution_options(
                schema_translate_map=_schema_translate_map(config)
            ).execute(statement, payloads)
            return int(result.rowcount or 0)
        cursor = connection.cursor()
        try:
            compile_dialect = engine.dialect if engine is not None else None
            if get_provider(config["type"]).name == "gaussdb":
                affected = _execute_many_jdbc_batch(
                    profile,
                    cursor,
                    statement,
                    payloads,
                    compile_dialect,
                    config,
                    precompiled=precompiled,
                )
                if affected is not None:
                    return affected
            elif (plain_insert or bound_update) and shared and has_writes:
                affected = _execute_bound_rows(cursor, precompiled, payloads)
                if affected is not None:
                    return affected
            affected = 0
            for row in payloads:
                if bound_update:
                    sql, compiled, provider = precompiled
                    params = compiled.construct_params(row)
                    if compiled.positiontup:
                        params = tuple(params[name] for name in compiled.positiontup)
                else:
                    bound = statement.values(**row) if hasattr(statement, "values") else statement
                    sql, params, provider = _compile_for_jdbc(
                        profile, bound, compile_dialect, config=config
                    )
                cursor.execute(sql, _normalize_jdbc_bind_params(provider, params))
                affected += int(cursor.rowcount or 0)
            return affected
        finally:
            cursor.close()

    return _execute_on_shared_or_owned(
        profile, _run, config=config, target=target, has_writes=has_writes
    )


def execute_statements_core(profile: str, statements) -> int:
    """Execute Core statements in order on one connection / transaction."""
    items = [_normalize_core_statement(statement) for statement in statements]
    if not items:
        return 0
    config = get_db_profile(profile)
    engine = get_engine(profile, config=config)
    target = None
    has_writes = False
    compile_dialect = engine.dialect if engine is not None else None
    for statement in items:
        statement_writes, statement_target, _compiled_info = _preflight_core_statement(
            profile, statement, config, compile_dialect
        )
        if statement_writes:
            has_writes = True
            target = statement_target

    def _run(connection, *, engine, shared, config):
        if engine is not None and not shared:
            bound = connection.execution_options(schema_translate_map=_schema_translate_map(config))
            affected = 0
            for statement in items:
                result = bound.execute(statement)
                affected += int(result.rowcount or 0)
            return affected
        cursor = connection.cursor()
        try:
            affected = 0
            compile_dialect = engine.dialect if engine is not None else None
            for statement in items:
                sql, params, provider = _compile_for_jdbc(
                    profile, statement, compile_dialect, config=config
                )
                cursor.execute(sql, _normalize_jdbc_bind_params(provider, params))
                affected += int(cursor.rowcount or 0)
            return affected
        finally:
            cursor.close()

    return _execute_on_shared_or_owned(
        profile, _run, config=config, target=target, has_writes=has_writes
    )


def next_pk(profile: str, table, column) -> int:
    """Allocate the next integer primary key with the historical MAX(id)+1 rule."""
    statement = select(func.coalesce(func.max(column), 0) + 1)
    if table is not None:
        statement = statement.select_from(table)
    _columns, rows = fetch_all_core(profile, statement)
    return int(rows[0][0])
