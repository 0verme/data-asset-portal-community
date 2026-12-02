"""PostgreSQL adapter. Driver import is isolated from SQLite startup."""

from __future__ import annotations


def connect(config: dict, *, options=None):
    try:
        import psycopg
    except ImportError:
        try:
            import psycopg2 as driver
            from psycopg2.extensions import parse_dsn
        except ImportError as exc:
            raise RuntimeError(
                "PostgreSQL driver not installed. Install psycopg[binary] or psycopg2-binary."
            ) from exc
    else:
        driver = psycopg
        from psycopg.conninfo import conninfo_to_dict as parse_dsn

    timeout = int(config["connect_timeout"])
    dsn = config.get("dsn")
    if dsn:
        # Keep a stricter operator-supplied DSN limit. Zero is unlimited in
        # libpq and must never disable a profile or worker limit.
        try:
            embedded_timeout = int(parse_dsn(dsn).get("connect_timeout", 0))
        except Exception:
            raise ValueError("Invalid PostgreSQL DSN or connect_timeout") from None
        if embedded_timeout > 0:
            timeout = min(timeout, embedded_timeout)
        params = {}
        if config.get("password"):
            params["password"] = config["password"]
    else:
        params = {
            "host": config["host"],
            "port": int(config["port"]),
            "dbname": config["database"],
            "user": config["user"],
            "password": config["password"],
        }
    if options is None:
        from .providers import PostgreSQLProvider

        options = PostgreSQLProvider._options(config)
    params.update(connect_timeout=timeout, options=options)
    if dsn:
        try:
            connection = driver.connect(dsn, **params)
        except driver.Error:
            # libpq may quote sensitive conninfo fields in diagnostics.
            raise RuntimeError("PostgreSQL DSN connection failed") from None
    else:
        connection = driver.connect(**params)
    connection.autocommit = False
    return connection
