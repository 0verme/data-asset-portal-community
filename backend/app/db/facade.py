# Copyright 2025 Jearhe
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

from __future__ import annotations

import datetime
import os
import re
import logging
from contextvars import ContextVar
from contextlib import ExitStack, closing, contextmanager
from pathlib import Path

import yaml

from ..settings import get_db_profile_overrides
from .base import (
    CrossProfileTransactionError,
    DatabaseConnectionError,
    DatabaseTransactionError,
    redact_sensitive_text,
)
from .providers import DEFAULT_GAUSS_DRIVER
from .registry import get_provider
from .write_target import (
    EffectiveWriteTarget,
    resolve_write_target,
    rewrite_logical_schema,
    sql_has_write_keyword,
    validate_connection_target,
    validate_write_sql,
)

ROOT_DIR = Path(__file__).resolve().parents[2]

DEFAULT_DB_TYPE = "gaussdb"
DEFAULT_DRIVER = DEFAULT_GAUSS_DRIVER
DEFAULT_CONFIG_PATH = ROOT_DIR / "configs" / "database.yaml"
DEFAULT_JAR = ROOT_DIR / "resources" / "jars" / "gaussdb-jdbc.jar"  # placeholder; driver is not bundled
DEFAULT_PROFILE_ENV = "ASSET_DB_PROFILE"
# Deprecated compatibility input: it may only corroborate ASSET_DB_PROFILE;
# it can never select the application metadata database.
AUTH_PROFILE_ENV = "ASSET_AUTH_DB_PROFILE"
LOGGER = logging.getLogger(__name__)
_ACTIVE_TRANSACTION = ContextVar("active_database_transaction", default=None)
_ENGINE_CACHE = {}
_LEGACY_AUTH_PROFILE_WARNING_EMITTED = False


def _begin_repeatable_write(connection, config):
    """Set only this transaction. The pool's defaults must remain unchanged."""
    dialect = get_provider(config["type"]).migration_dialect
    if dialect == "sqlite":
        # Reserve the writer before any dependent reads.
        begin = "BEGIN IMMEDIATE"
    elif dialect in ("postgresql", "mysql", "dws"):
        begin = "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ"
    else:
        raise DatabaseTransactionError("Repeatable writes are unavailable for this dialect")
    with closing(connection.cursor()) as cursor:
        cursor.execute(begin)


class _DatabaseTransaction:
    """A lazily-connected transaction owned by the outer service operation."""

    def __init__(self, *, read_stack=None, repeatable_write=False):
        self.repeatable_write = repeatable_write
        self.read_stack = read_stack
        self.engine_connection = None
        self.profile = None
        self.connection = None
        self.config_fingerprint = None

    def connection_for(self, profile: str, config: dict | None = None):
        if (self.read_stack is not None or self.repeatable_write) and config is None:
            config = get_db_profile(profile)
        if self.connection is None:
            if self.read_stack is not None:
                self.engine_connection, self.connection = self.read_stack.enter_context(
                    _open_snapshot(profile, config)
                )
            elif config is not None:
                self.connection = connect_with_profile(profile, config=config)
            else:
                self.connection = connect_with_profile(profile)
            if self.repeatable_write:
                _begin_repeatable_write(self.connection, config)
            self.profile = profile
            if config is not None:
                self.config_fingerprint = _config_fingerprint(config)
        elif self.profile != profile:
            raise CrossProfileTransactionError(
                f"A database transaction cannot span multiple profiles: {self.profile} and {profile}"
            )
        elif (
            config is not None
            and self.config_fingerprint is not None
            and self.config_fingerprint != _config_fingerprint(config)
        ):
            raise DatabaseTransactionError(
                "A database transaction cannot change its effective profile configuration"
            )
        return self.connection


@contextmanager
def database_transaction(*, existing=None, repeatable_read=False):
    """Share one connection until the enclosing operation succeeds or fails.

    The first database call selects the profile.  Nested scopes are rejected so
    an inner operation cannot silently commit an outer operation.
    Request repeatable reads on the outer writer when several queries
    must validate a single version before committing a change.
    """
    if existing is not None:
        if existing is not _ACTIVE_TRANSACTION.get():
            raise DatabaseTransactionError("Transaction is not active in this context")
        if repeatable_read and not existing.repeatable_write:
            raise DatabaseTransactionError("Cannot change isolation inside an existing transaction")
        yield existing
        return
    if _ACTIVE_TRANSACTION.get() is not None:
        raise DatabaseTransactionError("Nested database transactions are not supported")
    transaction = _DatabaseTransaction(repeatable_write=repeatable_read)
    token = _ACTIVE_TRANSACTION.set(transaction)
    try:
        yield transaction
        if transaction.connection is not None:
            _commit_if_needed(transaction.connection)
    except Exception:
        if transaction.connection is not None:
            try:
                _rollback_if_needed(transaction.connection)
            except Exception:
                LOGGER.exception("Failed to roll back database transaction")
        raise
    finally:
        _ACTIVE_TRANSACTION.reset(token)
        if transaction.connection is not None:
            try:
                transaction.connection.close()
            except Exception:
                LOGGER.exception("Failed to close database transaction")


def _release_snapshot(connection, *, jdbc):
    """Attempt every cleanup step without masking the real exception or logging driver secrets."""
    if jdbc:
        try:
            connection.rollback()
        except Exception:
            LOGGER.error("Failed to roll back JDBC read snapshot")
    try:
        connection.close()
    except Exception:
        LOGGER.error("Failed to close read snapshot")
        if not jdbc:
            try:
                connection.invalidate()
            except Exception:
                LOGGER.error("Failed to invalidate read snapshot connection")


@contextmanager
def _open_snapshot(profile, config):
    provider = get_provider(config["type"])
    # Plug-ins can use a different registered name for the same dialect.
    dialect = provider.migration_dialect
    if dialect == "sqlite":
        # sqlite3 legacy transaction control does not BEGIN for a SELECT.
        begin = "BEGIN"
    elif dialect in ("postgresql", "mysql", "dws"):
        # Transaction scope only. Never change the next pool user's defaults.
        begin = "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"
    else:
        raise DatabaseTransactionError(f"Read snapshots are unsupported for {provider.name}")

    with ExitStack() as stack:
        try:
            engine = get_engine(profile, config=config)
            if engine is not None:
                # The SQLAlchemy owner rolls back on close. Keep it for typed
                # Core reads, also lending its DBAPI handle to facade callers.
                owner = engine.connect()
                stack.callback(_release_snapshot, owner, jdbc=False)
                owner.exec_driver_sql(begin)
                raw = owner.connection
            else:
                owner = None
                raw = connect_with_profile(profile, config=config)
                stack.callback(_release_snapshot, raw, jdbc=True)
                with closing(raw.cursor()) as cursor:
                    cursor.execute(begin)
        except DatabaseConnectionError:
            raise
        except Exception as exc:
            raise DatabaseConnectionError(
                profile, provider.name, redact_sensitive_text(exc, config)
            ) from None
        yield owner, raw


@contextmanager
def database_read_snapshot():
    """Keep counts, page rows and relations in one lazy, repeatable read.

    Writes may call a detail reader to return their own uncommitted changes.
    Only the outermost scope owns the connection and its transaction.
    """
    if _ACTIVE_TRANSACTION.get() is not None:
        yield
        return
    with ExitStack() as stack:
        token = _ACTIVE_TRANSACTION.set(_DatabaseTransaction(read_stack=stack))
        try:
            yield
        finally:
            _ACTIVE_TRANSACTION.reset(token)


def active_snapshot_executor():
    """Return the SQLAlchemy owner after active_transaction_connection validated the profile."""
    transaction = _ACTIVE_TRANSACTION.get()
    return transaction.engine_connection if transaction is not None else None


def active_transaction_connection(profile: str, *, config: dict | None = None):
    """Return the shared connection for *profile*, if an operation owns one."""
    transaction = _ACTIVE_TRANSACTION.get()
    return (
        transaction.connection_for(profile, config=config)
        if transaction is not None
        else None
    )


def _resolve_config_path() -> Path:
    configured = os.getenv("ASSET_DB_CONFIG_PATH")
    if configured:
        return Path(configured)
    return DEFAULT_CONFIG_PATH


def _resolve_default_jar_path() -> Path:
    configured = os.getenv("ASSET_DB_JAR_PATH")
    if configured:
        return Path(configured)
    return DEFAULT_JAR


def resolve_db_profile_name(env_var: str = DEFAULT_PROFILE_ENV, fallback: str | None = None) -> str:
    """Resolve a profile name, validating the single application DB selector.

    The default application path is deliberately strict: ASSET_DB_PROFILE is
    required, the named profile must exist and validate, and the deprecated
    ASSET_AUTH_DB_PROFILE may only match it. Explicit ``env_var``/``fallback``
    arguments remain available to isolated operational tooling and tests.
    """
    profile = os.getenv(env_var, "").strip()
    if env_var == DEFAULT_PROFILE_ENV and fallback is None:
        legacy_auth_profile = os.getenv(AUTH_PROFILE_ENV, "").strip()
        if legacy_auth_profile:
            profiles = load_db_profiles()
            if legacy_auth_profile not in profiles:
                raise KeyError(
                    f"database profile not found for deprecated {AUTH_PROFILE_ENV}"
                )
            if not profile:
                raise RuntimeError(
                    f"Missing required database profile env var: {DEFAULT_PROFILE_ENV}; "
                    f"{AUTH_PROFILE_ENV} cannot be used as a replacement"
                )
            if legacy_auth_profile != profile:
                raise ValueError(
                    f"{AUTH_PROFILE_ENV} conflicts with {DEFAULT_PROFILE_ENV}; "
                    "remove the legacy setting or make it match"
                )
            global _LEGACY_AUTH_PROFILE_WARNING_EMITTED
            if not _LEGACY_AUTH_PROFILE_WARNING_EMITTED:
                LOGGER.warning(
                    "%s is deprecated and does not select a database; remove it "
                    "after confirming it matches %s",
                    AUTH_PROFILE_ENV,
                    DEFAULT_PROFILE_ENV,
                )
                _LEGACY_AUTH_PROFILE_WARNING_EMITTED = True

        if not profile:
            raise RuntimeError(
                f"Missing required database profile env var: {DEFAULT_PROFILE_ENV}"
            )
        # Fail before business queries for missing profiles or invalid provider
        # configuration; this does not establish a connection.
        get_db_profile(profile)
        return profile

    if profile:
        return profile
    if fallback:
        return fallback
    raise RuntimeError(f"Missing required database profile env var: {env_var}")


def load_db_profiles(config_path: Path | None = None) -> dict:
    source = config_path if config_path is not None else _resolve_config_path()
    with source.open(encoding="utf-8") as stream:
        data = yaml.safe_load(stream) or {}
    defaults = data.get("defaults", {})
    profiles = data.get("profiles", {})
    merged = {}
    for name, profile in profiles.items():
        config = dict(defaults)
        config.update(profile)
        merged[name] = config
    return merged


def get_db_profile(profile: str) -> dict:
    config_path = _resolve_config_path().absolute()
    profiles = load_db_profiles(config_path)
    if profile not in profiles:
        raise KeyError(f"database profile not found: {profile}")

    config = dict(profiles[profile])
    raw_type = config.get("type")
    if raw_type is None or str(raw_type).strip() == "":
        db_type = DEFAULT_DB_TYPE
    else:
        db_type = str(raw_type).strip().lower()
    provider = get_provider(db_type)
    if provider.name == "postgres" and config.get("dsn"):
        # DSN authentication historically ignores a separate YAML password.
        # Only the deployment Secret may replace credentials in the DSN.
        config.pop("password", None)
    config.update(get_db_profile_overrides())
    config["type"] = provider.name
    if provider.name == "gaussdb" and os.getenv("ASSET_DB_JAR_PATH"):
        config["jar_path"] = os.environ["ASSET_DB_JAR_PATH"]
    return provider.validate(profile, config, config_path=config_path)


def _build_postgres_options(config: dict):
    return get_provider("postgres")._options(config)


def _connect_gaussdb(config: dict):
    from .gaussdb_adapter import connect

    return connect(config)


def _connect_postgres(config: dict):
    from .postgres_adapter import connect

    return connect(config, options=_build_postgres_options(config))


def _connect_sqlite(config: dict):
    from .sqlite_adapter import connect

    return connect(config)


def connect_with_profile(profile: str, *, config: dict | None = None):
    config = get_db_profile(profile) if config is None else config
    provider = get_provider(config["type"])
    try:
        engine = get_engine(profile, config=config)
        return engine.raw_connection() if engine is not None else provider.connect(config)
    except DatabaseConnectionError:
        raise
    except Exception as exc:
        safe_reason = redact_sensitive_text(exc, config)
        LOGGER.error(
            "Database connection failed for profile=%s provider=%s: %s",
            profile,
            provider.name,
            safe_reason,
        )
        raise DatabaseConnectionError(profile, provider.name, safe_reason) from None


def _config_fingerprint(config: dict) -> tuple:
    return tuple(sorted((key, repr(value)) for key, value in config.items()))


def get_engine(profile: str, *, config: dict | None = None):
    """Return the cached SQLAlchemy Engine for an engine-backed profile."""
    config = get_db_profile(profile) if config is None else config
    provider = get_provider(config["type"])
    fingerprint = _config_fingerprint(config)
    cached = _ENGINE_CACHE.get(profile)
    if cached and cached[0] == fingerprint:
        return cached[1]
    if cached and cached[1] is not None:
        cached[1].dispose()
    engine = provider.create_engine(config)
    _ENGINE_CACHE[profile] = (fingerprint, engine)
    return engine


def clear_engine_cache():
    for _, engine in _ENGINE_CACHE.values():
        if engine is not None:
            engine.dispose()
    _ENGINE_CACHE.clear()


def _is_autocommit_enabled(conn) -> bool | None:
    jconn = getattr(conn, "jconn", None)
    if jconn is not None:
        try:
            return bool(jconn.getAutoCommit())
        except Exception:
            return None

    get_autocommit = getattr(conn, "get_autocommit", None)
    if callable(get_autocommit):
        return bool(get_autocommit())

    auto_commit = getattr(conn, "autocommit", None)
    if isinstance(auto_commit, bool):
        return bool(auto_commit)
    return None


def _commit_if_needed(conn):
    auto_commit_enabled = _is_autocommit_enabled(conn)
    if auto_commit_enabled is True:
        return

    try:
        conn.commit()
        return
    except Exception as e:
        if "autoCommit is enabled" in str(e):
            return

        jconn = getattr(conn, "jconn", None)
        if jconn is None:
            raise

        try:
            jconn.commit()
        except Exception as inner_e:
            if "autoCommit is enabled" in str(inner_e):
                return
            raise inner_e from e


def _rollback_if_needed(conn):
    if _is_autocommit_enabled(conn) is True:
        return
    conn.rollback()


def _normalize_jdbc_bind_params(provider, params):
    """Convert Python temporal binds for the GaussDB/JDBC raw cursor path.

    GaussDB is the only provider whose raw JDBC driver cannot accept Python
    ``datetime`` bind values.  The adapter is imported lazily, and skipped
    entirely when no temporal value is present, so SQLite/PostgreSQL/MySQL
    deployments never require JayDeBeApi/JPype.
    """
    if params is None or provider.name != "gaussdb" or not _has_temporal_bind(params):
        return params
    from .gaussdb_adapter import normalize_bind_params

    return normalize_bind_params(params)


def _has_temporal_bind(params) -> bool:
    if isinstance(params, dict):
        params = params.values()
    return any(
        isinstance(value, (datetime.datetime, datetime.date, datetime.time))
        for value in params
    )


def _normalize_sql_for_config(config: dict, sql_text: str) -> str:
    provider = get_provider(config["type"])
    physical_schema = provider.physical_schema(config)
    target = EffectiveWriteTarget(
        provider=provider.name,
        database=config.get("database"),
        schema=physical_schema or None,
    )
    sql_text = rewrite_logical_schema(sql_text, target)
    if config["type"] == "gaussdb":
        return sql_text
    # Only gaussdb/DWS understands DISTRIBUTE BY HASH(...); strip it for postgres.
    return POSTGRES_DISTRIBUTE_RE.sub(");", sql_text)


def _prepare_execute_args(profile: str, sql: str, params=None, *, config=None):
    config = get_db_profile(profile) if config is None else config
    provider = get_provider(config["type"])
    normalized_sql = _normalize_sql_for_config(config, sql)
    if not params:
        return normalized_sql, None
    if provider.placeholder != "?":
        normalized_sql = normalized_sql.replace("?", provider.placeholder)
    return normalized_sql, _normalize_jdbc_bind_params(provider, tuple(params))


def fetch_all(profile: str, sql: str, params=None):
    config = get_db_profile(profile)
    conn = None
    curs = None
    shared_connection = active_transaction_connection(profile, config=config)
    try:
        conn = shared_connection or connect_with_profile(profile, config=config)
        curs = conn.cursor()
        normalized_sql, normalized_params = _prepare_execute_args(
            profile, sql, params=params, config=config
        )
        if normalized_params is None:
            curs.execute(normalized_sql)
        else:
            curs.execute(normalized_sql, normalized_params)
        columns = [desc[0] for desc in curs.description] if curs.description else []
        rows = curs.fetchall()
        return columns, rows
    except Exception:
        LOGGER.exception("fetch_all failed for profile=%s", profile)
        raise
    finally:
        try:
            if curs is not None:
                curs.close()
        except Exception:
            pass
        try:
            if conn is not None and shared_connection is None:
                conn.close()
        except Exception:
            pass


def execute_sql(profile: str, sql: str, autocommit: bool = True, params=None):
    config = get_db_profile(profile)
    normalized_sql, normalized_params = _prepare_execute_args(
        profile, sql, params=params, config=config
    )
    provider = get_provider(config["type"]).name
    is_write = sql_has_write_keyword(normalized_sql, provider)
    target = resolve_write_target(config) if is_write else None
    if is_write:
        validate_write_sql(normalized_sql, target)
    conn = None
    curs = None
    shared_connection = active_transaction_connection(profile, config=config)
    try:
        conn = shared_connection or connect_with_profile(profile, config=config)
        if is_write:
            validate_connection_target(conn, config, target)
        curs = conn.cursor()
        if normalized_params is None:
            curs.execute(normalized_sql)
        else:
            curs.execute(normalized_sql, normalized_params)
        if autocommit and shared_connection is None:
            _commit_if_needed(conn)
        return True
    except Exception:
        try:
            if conn is not None and shared_connection is None:
                _rollback_if_needed(conn)
        except Exception:
            LOGGER.exception("Failed to roll back execute_sql for profile=%s", profile)
        LOGGER.exception("execute_sql failed for profile=%s", profile)
        raise
    finally:
        try:
            if curs is not None:
                curs.close()
        except Exception:
            pass
        try:
            if conn is not None and shared_connection is None:
                conn.close()
        except Exception:
            pass


def execute_many(profile: str, sql: str, rows, autocommit: bool = True):
    config = get_db_profile(profile)
    normalized_sql, _ = _prepare_execute_args(
        profile, sql, params=[None], config=config
    )
    provider = get_provider(config["type"]).name
    is_write = sql_has_write_keyword(normalized_sql, provider)
    target = resolve_write_target(config) if is_write else None
    if is_write:
        validate_write_sql(normalized_sql, target)
    conn = None
    curs = None
    shared_connection = active_transaction_connection(profile, config=config)
    try:
        conn = shared_connection or connect_with_profile(profile, config=config)
        if is_write:
            validate_connection_target(conn, config, target)
        curs = conn.cursor()
        provider = get_provider(config["type"])
        normalized_rows = [
            _normalize_jdbc_bind_params(provider, tuple(row)) for row in rows
        ]
        curs.executemany(normalized_sql, normalized_rows)
        if autocommit and shared_connection is None:
            _commit_if_needed(conn)
        return True
    except Exception:
        try:
            if conn is not None and shared_connection is None:
                _rollback_if_needed(conn)
        except Exception:
            LOGGER.exception("Failed to roll back execute_many for profile=%s", profile)
        LOGGER.exception("execute_many failed for profile=%s", profile)
        raise
    finally:
        try:
            if curs is not None:
                curs.close()
        except Exception:
            pass
        try:
            if conn is not None and shared_connection is None:
                conn.close()
        except Exception:
            pass


def _prepare_statement(profile: str, statement, *, config=None):
    if isinstance(statement, str):
        return _prepare_execute_args(profile, statement, config=config)
    if (
        isinstance(statement, (tuple, list))
        and len(statement) == 2
        and isinstance(statement[0], str)
    ):
        return _prepare_execute_args(
            profile, statement[0], params=statement[1], config=config
        )
    raise TypeError("statement must be SQL text or a (sql, params) pair")


def execute_statements(profile: str, statements, autocommit: bool = True):
    statements = list(statements)
    for statement in statements:
        if not (
            isinstance(statement, str)
            or (
                isinstance(statement, (tuple, list))
                and len(statement) == 2
                and isinstance(statement[0], str)
            )
        ):
            raise TypeError("statement must be SQL text or a (sql, params) pair")
    config = get_db_profile(profile)
    prepared = []
    target = None
    has_writes = False
    for statement in statements:
        normalized_sql, normalized_params = _prepare_statement(
            profile, statement, config=config
        )
        if normalized_sql.strip() and sql_has_write_keyword(
            normalized_sql, get_provider(config["type"]).name
        ):
            current_target = resolve_write_target(config)
            validate_write_sql(normalized_sql, current_target)
            target = current_target
            has_writes = True
        prepared.append((normalized_sql, normalized_params))

    conn = None
    curs = None
    shared_connection = active_transaction_connection(profile, config=config)
    try:
        conn = shared_connection or connect_with_profile(profile, config=config)
        if has_writes:
            validate_connection_target(conn, config, target)
        curs = conn.cursor()
        for normalized_sql, normalized_params in prepared:
            if not normalized_sql.strip():
                continue
            if normalized_params is None:
                curs.execute(normalized_sql)
            else:
                curs.execute(normalized_sql, normalized_params)
        if autocommit and shared_connection is None:
            _commit_if_needed(conn)
        return True
    except Exception:
        try:
            if conn is not None and shared_connection is None:
                _rollback_if_needed(conn)
        except Exception:
            pass
        LOGGER.exception("execute_statements failed for profile=%s", profile)
        raise
    finally:
        try:
            if curs is not None:
                curs.close()
        except Exception:
            pass
        try:
            if conn is not None and shared_connection is None:
                conn.close()
        except Exception:
            pass


POSTGRES_DISTRIBUTE_RE = re.compile(r"\)\s*DISTRIBUTE\s+BY\s+HASH\s*\([^)]+\)\s*;", re.IGNORECASE | re.MULTILINE)


def normalize_sql_for_profile(profile: str, sql_text: str) -> str:
    config = get_db_profile(profile)
    return _normalize_sql_for_config(config, sql_text)
