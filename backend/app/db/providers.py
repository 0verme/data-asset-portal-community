"""Built-in database backend providers."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from uuid import uuid4

from sqlalchemy import create_engine
from sqlalchemy.pool import NullPool, StaticPool

from ..settings import get_db_connect_timeout_seconds, get_db_statement_timeout_ms
from .base import BackendCapabilities

LOGICAL_SCHEMA = "__app__"
DEFAULT_GAUSS_DRIVER = "com.huawei.gauss200.jdbc.Driver"
GAUSSDB_SCHEMA_IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z")
POSTGRES_SCHEMA_IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z")


def _postgres_schema(config: dict) -> str:
    schema = config.get("schema")
    if not isinstance(schema, str) or not POSTGRES_SCHEMA_IDENTIFIER.fullmatch(schema.strip()):
        raise ValueError(
            "PostgreSQL Profile schema must be a safe SQL identifier"
        )
    return schema.strip().lower()


def _gaussdb_schema(config: dict, profile: str | None = None) -> str:
    schema = config.get("schema")
    if not isinstance(schema, str) or not GAUSSDB_SCHEMA_IDENTIFIER.fullmatch(schema):
        label = f" profile '{profile}'" if profile else " profile"
        raise ValueError(
            f"gaussdb{label} requires schema to be a non-empty safe SQL identifier "
            "matching [A-Za-z_][A-Za-z0-9_]*"
        )
    return schema


def gaussdb_schema_sql_identifier(schema: str) -> str:
    """Render a validated GaussDB schema name without changing its case."""
    if not isinstance(schema, str) or not GAUSSDB_SCHEMA_IDENTIFIER.fullmatch(schema):
        raise ValueError("GaussDB schema must be a safe SQL identifier")
    return schema if schema.islower() else f'"{schema}"'


def with_jdbc_timeouts(jdbc_url: str, *, connect_timeout_seconds=None, socket_timeout_seconds=None) -> str:
    """Apply finite driver timeouts, tightening (never loosening) URL values.

    GaussDB's driver consumes ``loginTimeout`` in seconds and
    ``connectTimeout``/``socketTimeout`` in milliseconds. Existing URL values
    used to win via ``setdefault``; a stale or zero value could therefore
    silently disable the application's configured limits.
    """
    raw_url = (jdbc_url or "").strip()
    if not raw_url:
        return raw_url
    connect_timeout_seconds = (
        get_db_connect_timeout_seconds()
        if connect_timeout_seconds is None
        else max(1, int(connect_timeout_seconds))
    )
    socket_timeout_seconds = (
        max(1, get_db_statement_timeout_ms() // 1000)
        if socket_timeout_seconds is None
        else max(1, int(socket_timeout_seconds))
    )
    split = urlsplit(raw_url.replace("jdbc:", "", 1))
    params = parse_qsl(split.query, keep_blank_values=True)

    def tighten(name: str, configured: int) -> None:
        existing = [
            value for key, value in params
            if key.casefold() == name.casefold()
        ]
        values = [configured]
        for value in existing:
            try:
                parsed = int(value)
            except (TypeError, ValueError):
                continue
            if parsed > 0:
                values.append(parsed)
        effective = min(values)
        params[:] = [
            (key, value) for key, value in params
            if key.casefold() != name.casefold()
        ]
        params.append((name, str(effective)))

    tighten("loginTimeout", connect_timeout_seconds)
    tighten("connectTimeout", connect_timeout_seconds * 1000)
    tighten("socketTimeout", socket_timeout_seconds * 1000)
    rebuilt = urlunsplit((split.scheme, split.netloc, split.path, urlencode(params), split.fragment))
    return f"jdbc:{rebuilt}"


SQLALCHEMY_CAPABILITIES = BackendCapabilities(
    sqlalchemy_engine=True,
    dbapi_connection=True,
    transactions=True,
    connection_pool=True,
    schema_translation=True,
    alembic_online=True,
    batch_execution=True,
)
JDBC_CAPABILITIES = BackendCapabilities(
    dbapi_connection=True,
    transactions=True,
    schema_translation=True,
    jdbc=True,
    batch_execution=True,
)


def _positive_int(config: dict, key: str, default: int, profile: str) -> int:
    value = config.setdefault(key, default)
    try:
        value = int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"database profile '{profile}' requires {key} to be a positive integer") from exc
    if value < 1:
        raise ValueError(f"database profile '{profile}' requires {key} to be a positive integer")
    config[key] = value
    return value


def _port(config: dict, profile: str, default: int) -> int:
    value = _positive_int(config, "port", default, profile)
    if value > 65535:
        raise ValueError(f"database profile '{profile}' requires port between 1 and 65535")
    return value


@dataclass(frozen=True)
class SQLiteProvider:
    name: str = "sqlite"
    aliases: tuple[str, ...] = ()
    migration_dialect: str = "sqlite"
    placeholder: str = "?"
    capabilities: BackendCapabilities = SQLALCHEMY_CAPABILITIES

    def validate(self, profile: str, config: dict, *, config_path: Path):
        database = str(config.get("database") or "").strip()
        if not database:
            raise ValueError(f"sqlite profile '{profile}' requires database")
        config["database"] = database
        return config

    def create_engine(self, config: dict):
        from .sqlite_adapter import connect

        options = {"creator": lambda: connect(config), "pool_pre_ping": True}
        if config["database"] == ":memory:":
            options["poolclass"] = StaticPool
        else:
            options["poolclass"] = NullPool
        return create_engine("sqlite+pysqlite://", **options)

    def connect(self, config: dict):
        return self.create_engine(config).raw_connection()

    def streaming_cursor(self, connection, batch_size: int):
        return connection.cursor()

    def physical_schema(self, config: dict):
        return "dwp"


@dataclass(frozen=True)
class PostgreSQLProvider:
    name: str = "postgres"
    aliases: tuple[str, ...] = ("postgresql",)
    migration_dialect: str = "postgresql"
    placeholder: str = "%s"
    capabilities: BackendCapabilities = SQLALCHEMY_CAPABILITIES

    def validate(self, profile: str, config: dict, *, config_path: Path):
        config.setdefault("host", "127.0.0.1")
        _port(config, profile, 5432)
        _positive_int(config, "connect_timeout", get_db_connect_timeout_seconds(), profile)
        _positive_int(config, "statement_timeout_ms", get_db_statement_timeout_ms(), profile)
        _positive_int(config, "pool_size", 5, profile)
        _positive_int(config, "pool_timeout", 30, profile)
        _positive_int(config, "pool_recycle", 1800, profile)
        if "database" not in config and "dbname" in config:
            config["database"] = config["dbname"]
        if not config.get("database") and not config.get("dsn"):
            raise ValueError(f"postgres profile '{profile}' requires database or dsn")
        if not config.get("dsn"):
            required = [key for key in ("user", "password") if not config.get(key)]
            if required:
                raise ValueError(f"postgres profile '{profile}' requires {', '.join(required)}")
        # Application metadata must always have an explicit Profile target.
        # Never silently fall back to a data-warehouse/business schema.
        config["schema"] = _postgres_schema(config)
        return config

    @staticmethod
    def _options(config: dict):
        options = []
        if config.get("schema"):
            options.append(f"-c search_path={_postgres_schema(config)}")
        if config.get("statement_timeout_ms") is not None:
            options.append(f"-c statement_timeout={int(config['statement_timeout_ms'])}")
        return " ".join(options) or None

    def create_engine(self, config: dict):
        from .postgres_adapter import connect

        return create_engine(
            "postgresql+psycopg://",
            creator=lambda: connect(config, options=self._options(config)),
            pool_pre_ping=True,
            pool_size=int(config.get("pool_size", 5)),
            max_overflow=int(config.get("max_overflow", 10)),
            pool_timeout=int(config.get("pool_timeout", 30)),
            pool_recycle=int(config.get("pool_recycle", 1800)),
        )

    def connect(self, config: dict):
        return self.create_engine(config).raw_connection()

    def streaming_cursor(self, connection, batch_size: int):
        return connection.cursor(name="dap_" + uuid4().hex)

    def physical_schema(self, config: dict):
        return _postgres_schema(config)


@dataclass(frozen=True)
class MySQLProvider:
    name: str = "mysql"
    aliases: tuple[str, ...] = ("mysql+pymysql",)
    migration_dialect: str = "mysql"
    placeholder: str = "%s"
    capabilities: BackendCapabilities = SQLALCHEMY_CAPABILITIES

    def validate(self, profile: str, config: dict, *, config_path: Path):
        config.setdefault("host", "127.0.0.1")
        _port(config, profile, 3306)
        _positive_int(config, "connect_timeout", get_db_connect_timeout_seconds(), profile)
        _positive_int(config, "read_timeout", get_db_statement_timeout_ms() // 1000 or 1, profile)
        _positive_int(config, "write_timeout", get_db_statement_timeout_ms() // 1000 or 1, profile)
        _positive_int(config, "pool_size", 5, profile)
        _positive_int(config, "pool_timeout", 30, profile)
        _positive_int(config, "pool_recycle", 1800, profile)
        required = [key for key in ("database", "user", "password") if not config.get(key)]
        if required:
            raise ValueError(f"mysql profile '{profile}' requires {', '.join(required)}")
        config.setdefault("charset", "utf8mb4")
        config.setdefault("collation", "utf8mb4_unicode_ci")
        for key in ("charset", "collation"):
            if not re.fullmatch(r"[A-Za-z0-9_]+", str(config[key])):
                raise ValueError(f"mysql profile '{profile}' requires a safe {key} identifier")
        return config

    def create_engine(self, config: dict):
        from .mysql_adapter import configure_text_reflection, connect

        engine = create_engine(
            "mysql+pymysql://",
            creator=lambda: connect(config),
            pool_pre_ping=True,
            pool_size=int(config.get("pool_size", 5)),
            max_overflow=int(config.get("max_overflow", 10)),
            pool_timeout=int(config.get("pool_timeout", 30)),
            pool_recycle=int(config.get("pool_recycle", 1800)),
        )
        configure_text_reflection(engine.dialect)
        return engine

    def connect(self, config: dict):
        return self.create_engine(config).raw_connection()

    def streaming_cursor(self, connection, batch_size: int):
        from .mysql_adapter import streaming_cursor

        return streaming_cursor(connection, batch_size)

    def physical_schema(self, config: dict):
        # MySQL maps the logical application schema to the selected database.
        return ""


@dataclass(frozen=True)
class GaussDBProvider:
    name: str = "gaussdb"
    aliases: tuple[str, ...] = ("dws",)
    migration_dialect: str = "dws"
    placeholder: str = "?"
    capabilities: BackendCapabilities = JDBC_CAPABILITIES

    def validate(self, profile: str, config: dict, *, config_path: Path):
        config.setdefault("driver", DEFAULT_GAUSS_DRIVER)
        _gaussdb_schema(config, profile)
        _positive_int(config, "connect_timeout", get_db_connect_timeout_seconds(), profile)
        _positive_int(config, "socket_timeout", max(1, get_db_statement_timeout_ms() // 1000), profile)
        _positive_int(config, "statement_timeout_ms", get_db_statement_timeout_ms(), profile)
        default_jar = Path(__file__).resolve().parents[2] / "resources" / "jars" / "gaussdb-jdbc.jar"
        configured = Path(config.get("jar_path") or default_jar)
        if not configured.is_absolute():
            configured = config_path.parent.parent / configured
        jar_path = configured if configured.exists() else default_jar
        if not jar_path.exists():
            raise ValueError(
                f"gaussdb profile '{profile}' requires a JDBC driver jar that is not present. "
                "Set ASSET_DB_JAR_PATH or jar_path to the vendor driver."
            )
        required = [key for key in ("jdbc_url", "user", "password") if not config.get(key)]
        if required:
            raise ValueError(f"gaussdb profile '{profile}' requires {', '.join(required)}")
        current_schema_values = [
            value
            for key, value in parse_qsl(
                urlsplit(str(config["jdbc_url"]).replace("jdbc:", "", 1)).query,
                keep_blank_values=True,
            )
            if key.casefold() == "currentschema"
        ]
        if len(current_schema_values) > 1:
            raise ValueError(
                f"gaussdb profile '{profile}' jdbc_url must not contain duplicate currentSchema parameters"
            )
        if current_schema_values and current_schema_values[0] != config["schema"]:
            raise ValueError(
                f"gaussdb profile '{profile}' currentSchema must match profile schema"
            )
        config["jar_path"] = str(jar_path)
        config["jdbc_url"] = with_jdbc_timeouts(
            config["jdbc_url"],
            connect_timeout_seconds=int(config["connect_timeout"]),
            socket_timeout_seconds=int(config["socket_timeout"]),
        )
        return config

    def create_engine(self, config: dict):
        return None

    def connect(self, config: dict):
        from .gaussdb_adapter import connect

        return connect(config)

    def streaming_cursor(self, connection, batch_size: int):
        from .gaussdb_adapter import streaming_cursor

        return streaming_cursor(connection, batch_size)

    def physical_schema(self, config: dict):
        return _gaussdb_schema(config)


BUILTIN_PROVIDERS = (SQLiteProvider(), PostgreSQLProvider(), MySQLProvider(), GaussDBProvider())
