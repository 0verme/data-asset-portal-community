"""SQLite adapter used by Community and isolated tests."""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path

from .catalog_text import fold_catalog_label, projected_catalog_label
from .lineage_time import sqlite_time_key
from ..security.machine_policy import private_fd
from ..security.public_field_policy import redact_reference_text
from ..utils.data_types import normalize_data_type
from ..utils.indicator_dimension import normalize_dimension_code
from .metric_identity import register_functions


def _internal_label(value):
    return projected_catalog_label(value, "internal") if value else value


class MetricWriterConnection(sqlite3.Connection):
    def close(self):
        try:
            super().close()
        finally:
            if hasattr(self, "identity_lock"):
                self.identity_lock.close()


def connect(config: dict):
    database = str(config["database"])
    if database == ":memory:":
        database = "file:asset_portal_community?mode=memory&cache=shared"
        connection = sqlite3.connect(database, uri=True)
        connection.execute("ATTACH DATABASE ':memory:' AS dwp")
    else:
        read_only = config.get("_sqlite_verify_readonly") is True
        path = Path(database).expanduser().resolve(strict=read_only)
        if not read_only:
            path.parent.mkdir(parents=True, exist_ok=True)
        enrolled = bool(config.get("metric_identity_dir"))
        factory = MetricWriterConnection if enrolled else sqlite3.Connection
        connection = sqlite3.connect(":memory:", factory=factory, uri=read_only)
        try:
            if enrolled:
                import fcntl

                directory = Path(config["metric_identity_dir"]).expanduser().resolve(strict=True)
                connection.identity_lock = os.fdopen(
                    private_fd(directory / "metric-writers.lock", os.O_CREAT | os.O_RDWR), "rb"
                )
                fcntl.flock(connection.identity_lock, fcntl.LOCK_SH | fcntl.LOCK_NB)
                register_functions(connection, config, path)
            target = path.as_uri() + "?mode=ro" if read_only else str(path)
            connection.execute("ATTACH DATABASE ? AS dwp", (target,))
        except BaseException:
            connection.close()
            raise
    register_catalog_functions(connection)
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def register_catalog_functions(connection):
    """Keep Core catalog expressions available on standalone SQLite handles."""
    connection.create_function(
        "dap_fold_projected_label", 2,
        lambda value, profile: fold_catalog_label(projected_catalog_label(value, profile)) if isinstance(value, str) else None,
        deterministic=True,
    )
    connection.create_function("dap_lineage_time_key", 1, sqlite_time_key, deterministic=True)
    connection.create_function("dap_indicator_dimension", 1, normalize_dimension_code, deterministic=True)
    connection.create_function("dap_field_type", 1, normalize_data_type, deterministic=True)
    connection.create_function("dap_field_lower", 1, str.lower, deterministic=True)
    connection.create_function(
        "dap_mapping_fold", 1,
        lambda value: str(value).strip().casefold() if value is not None else None,
        deterministic=True,
    )
    connection.create_function("dap_internal_label", 1, _internal_label, deterministic=True)
    connection.create_function("dap_reference_label", 2, redact_reference_text, deterministic=True)
