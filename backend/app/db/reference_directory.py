"""Rebuildable static-source order. Immutable exports and decisions remain authoritative."""

from sqlalchemy import Column, Index, Integer, PrimaryKeyConstraint, String, Table, Text, cast, func, select
from sqlalchemy.dialects import mysql
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.sql.functions import FunctionElement

from .manual_governance import id_type
from .metadata import metadata
from .reference_candidates import release, scope


SLOT = "1"
FORMAT = 1
_MYSQL = {
    "mysql_engine": "InnoDB",
    "mysql_charset": "utf8mb4",
    "mysql_collate": "utf8mb4_0900_ai_ci",
}

directory = Table(
    "p_ref_directory", metadata,
    Column("scope_key", String(64), primary_key=True),
    Column("format_version", Integer, nullable=False),
    Column("release_count", id_type, nullable=False),
    Column("source_count", id_type, nullable=False),
    Column("pair_count", id_type, nullable=False),
    Column("latest_error_json", Text),
    **_MYSQL,
)

source = Table(
    "p_ref_source", metadata,
    Column("candidate_key", String(64), primary_key=True),
    Column("scope_key", String(64), nullable=False),
    Column("position_no", id_type, nullable=False),
    Column("source_schema", String(250), nullable=False),
    Column("source_name", String(250), nullable=False),
    Column("has_unbound", String(1), nullable=False),
    Column("relation_count", id_type, nullable=False),
    Index("idx_ref_source_page", "scope_key", "position_no"),
    **_MYSQL,
)

pair = Table(
    "p_ref_pair", metadata,
    Column("candidate_key", String(64), nullable=False),
    Column("position_no", id_type, nullable=False),
    Column("scope_key", String(64), nullable=False),
    Column("batch_key", String(64), nullable=False),
    Column("relation_id", String(64), nullable=False),
    Column("target_schema", String(250), nullable=False),
    Column("target_name", String(250), nullable=False),
    Column("has_conflict", String(1), nullable=False),
    Column("source_binding", id_type),
    Column("target_binding", id_type),
    Column("snapshot_id", String(128), nullable=False),
    Column("source_node_id", String(256), nullable=False),
    Column("target_node_id", String(256), nullable=False),
    Column("sql_batch", String(128), nullable=False),
    Column("schedule_batch", String(128), nullable=False),
    Column("sql_observed", String(32), nullable=False),
    Column("schedule_observed", String(32), nullable=False),
    Column("program_count", Integer, nullable=False),
    Column("fact_count", Integer, nullable=False),
    PrimaryKeyConstraint("candidate_key", "position_no"),
    **_MYSQL,
)

TABLES = (directory, source, pair)


class AsciiDirectoryKey(FunctionElement):
    """Match generated ASCII identifiers across legacy MySQL collations."""

    type = String()
    inherit_cache = True


@compiles(AsciiDirectoryKey)
def _directory_key(element, compiler, **kw):
    (column,) = element.clauses
    return compiler.process(column, **kw)


@compiles(AsciiDirectoryKey, "mysql")
def _mysql_directory_key(element, compiler, **kw):
    # A binary comparison forces a scan of the indexed utf8mb4 column.
    # Convert only the driving side. Keys are digests, metadata snapshot
    # IDs or URL-encoded table IDs. Preserve all 256 possible characters.
    (column,) = element.clauses
    return compiler.process(cast(column, mysql.CHAR(charset="ascii")), **kw)


def _count(table):
    return select(func.count(table.c.scope_key)).where(
        table.c.scope_key == AsciiDirectoryKey(scope.c.scope_key),
    ).correlate(scope).scalar_subquery()


def inventory(*, verify=False):
    # Count the append-only release keys, not the newest publication time.
    # A rolled-back application can admit a late observation or replay.
    extra = (
        _count(source).label("actual_sources"), _count(pair).label("actual_pairs"),
    ) if verify else ()
    return select(
        scope.c.slot, scope.c.scope_key, scope.c.config_json,
        directory.c.format_version, directory.c.source_count, directory.c.pair_count,
        directory.c.latest_error_json, directory.c.release_count,
        _count(release).label("admitted"), *extra,
    ).select_from(scope.outerjoin(directory, directory.c.scope_key == AsciiDirectoryKey(scope.c.scope_key)))


def current(record):
    if record["format_version"] is None:
        return not (record["admitted"] or record.get("actual_sources") or record.get("actual_pairs"))
    return (
        record["format_version"] == FORMAT
        and record["admitted"] == record["release_count"]
        and record["source_count"] == record.get("actual_sources", record["source_count"])
        and record["pair_count"] == record.get("actual_pairs", record["pair_count"])
    )
