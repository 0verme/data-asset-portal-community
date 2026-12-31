"""GaussDB JDBC adapter with explicit optional dependencies."""

# pyright: reportMissingImports=false

from __future__ import annotations

import datetime

try:
    import jaydebeapi
except ImportError as exc:  # deterministic configuration error when selected
    raise RuntimeError(
        "GaussDB profile requires optional dependencies from requirements-gaussdb.txt"
    ) from exc


def _jdbc_class(java_name: str):
    """Resolve one JDBC class inside the running JVM.

    JPype is imported lazily and the JVM must already be started (JayDeBeApi
    starts it during ``connect``).  Importing this module therefore never
    requires a JVM; temporal conversion only happens at real JDBC runtime.
    """
    import jpype

    return jpype.JClass(java_name)


def _utc_wall_clock(value):
    """Normalize an aware temporal value to a UTC wall-clock value.

    GaussDB/DWS physical schemas use ``TIMESTAMP WITHOUT TIME ZONE``.  Aware
    values are explicitly written as UTC wall-clock values instead of relying
    on the JVM or operating-system timezone.  Naive values keep their
    wall-clock unchanged.
    """
    offset = value.utcoffset()
    if offset is None:
        return value
    if isinstance(value, datetime.datetime):
        return value.astimezone(datetime.timezone.utc).replace(tzinfo=None)
    # datetime.time has no astimezone(), so shift the wall clock by the offset.
    seconds = (
        value.hour * 3600 + value.minute * 60 + value.second
    ) - int(offset.total_seconds())
    seconds %= 24 * 3600
    return datetime.time(seconds // 3600, (seconds % 3600) // 60, seconds % 60)


def normalize_bind_value(value):
    """Convert Python temporal bind values to JDBC-compatible Java objects.

    The GaussDB vendor JDBC driver has no ``setObject(int, datetime)``
    overload, so JayDeBeApi cannot bind Python temporal objects directly.
    ``java.sql.Timestamp`` / ``Date`` / ``Time`` are real JDBC objects and
    keep the value inside the driver contract.  Non-temporal values are
    returned unchanged.
    """
    if isinstance(value, datetime.datetime):
        wall_clock = _utc_wall_clock(value)
        return _jdbc_class("java.sql.Timestamp").valueOf(
            wall_clock.isoformat(sep=" ", timespec="microseconds")
        )
    if isinstance(value, datetime.date):
        return _jdbc_class("java.sql.Date").valueOf(value.isoformat())
    if isinstance(value, datetime.time):
        # java.sql.Time is second-precision, so microseconds are truncated.
        wall_clock = _utc_wall_clock(value).replace(microsecond=0)
        return _jdbc_class("java.sql.Time").valueOf(
            wall_clock.isoformat(timespec="seconds")
        )
    return value


def normalize_bind_params(params):
    """Normalize every value in a JDBC bind-parameter sequence or mapping."""
    if params is None:
        return None
    if isinstance(params, dict):
        return {key: normalize_bind_value(value) for key, value in params.items()}
    return tuple(normalize_bind_value(value) for value in params)


def streaming_cursor(connection, batch_size: int):
    """Set the JDBC fetch hint before execution, not just on Python fetchmany."""
    # In JayDeBeApi 1.2.3 this hook runs after prepareStatement and before
    # execute, including queries with no parameters. Keep it adapter-local.
    class StreamingCursor(jaydebeapi.Cursor):
        def _set_stmt_parms(self, prepared, parameters):
            prepared.setFetchSize(batch_size)
            super()._set_stmt_parms(prepared, parameters)

    return StreamingCursor(connection, connection._converters)


def _read_timestamp(result, column):
    # JayDeBeApi 1.2.3 slices unpadded getNanos(), turning .016483 into
    # .164830. Timestamp.toString preserves leading zeros. Keep the DBAPI
    # string result and the six-digit precision of TIMESTAMP WITHOUT TIME ZONE.
    stamp = result.getTimestamp(column)
    return None if stamp is None else str(datetime.datetime.fromisoformat(str(stamp)))


def connect(config: dict):
    connection = jaydebeapi.connect(
        config["driver"],
        config["jdbc_url"],
        [config["user"], config["password"]],
        config["jar_path"],
    )
    try:
        java_connection = getattr(connection, "jconn", None)
        if java_connection is None:
            raise RuntimeError("GaussDB JDBC connection does not expose the Java connection")
        # java.sql.Types.TIMESTAMP = 93. The original converters are shared
        # globally, including by connections outside this adapter.
        converters = getattr(connection, "_converters", None)
        if isinstance(converters, dict):
            connection._converters = {**converters, 93: _read_timestamp}
        java_connection.setAutoCommit(False)
        if java_connection.getAutoCommit():
            raise RuntimeError("GaussDB JDBC connection remained in auto-commit mode")
        timeout_ms = config.get("statement_timeout_ms")
        if timeout_ms is not None:
            timeout_ms = int(timeout_ms)
            if timeout_ms < 1:
                raise ValueError("GaussDB statement_timeout_ms must be positive")
            statement = java_connection.createStatement()
            try:
                # This server-side session limit covers statement execution;
                # socketTimeout below separately bounds JDBC result reads.
                statement.execute(f"SET statement_timeout = {timeout_ms}")
            finally:
                statement.close()
        return connection
    except Exception:
        connection.close()
        raise
