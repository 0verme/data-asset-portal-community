"""GaussDB/DWS JDBC revision adapters for incremental migrations.

The DWS provider has no SQLAlchemy/Alembic online engine, so every revision
that can be reached by an existing GaussDB/DWS deployment needs an explicit
adapter.  Each adapter classifies the *physical* schema into exactly one of
three states before doing anything:

``APPLIED``
    The complete post-condition already exists.  The runner adopts the
    revision and only normalizes the ledger.
``NOT_APPLIED``
    The revision has not run, or only its documented, provably idempotent and
    non-destructive completion is missing.  The runner executes the adapter.
``CONFLICT``
    The observed state is neither the pre-condition nor the post-condition
    (for example a partially created table set, a column present without its
    index, or a legacy and a new unique key at the same time).  The runner
    fails closed and never guesses, deletes or rebuilds anything.

State detection uses the repository's DWS metadata reflection (the same
catalog queries validated by ``dws_verify_metadata_preflight.py``); it never
uses SQLAlchemy's PostgreSQL inspector, and it never assumes physical foreign
keys because GaussDB/DWS does not support them.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from enum import Enum
from pathlib import Path
from typing import Any, Sequence

from ..db.providers import gaussdb_schema_sql_identifier
from ..db.registry import get_provider
from . import lineage_clock
from .revision_logic import (
    PLATFORM_OPTION_CATEGORY_SPECS,
    duplicate_mapping_keys,
    plan_code_option_seed,
    plan_indicator_reference_backfill,
    plan_upstream_backfill,
)
from .search_hot_keyword_seed import plan_example_upgrade, plan_search_hot_keyword_seed
from .rag_search_config_seed import plan_rag_search_config_seed
from .ai_llm_quota_seed import plan_ai_llm_quota_seed
from .schema import (
    CANONICAL_BASELINE_SCHEMAS,
    LOOKUP_INDEXES,
    SCHEMA_ROOT,
    ColumnSpec,
    IndexSpec,
    SchemaModel,
    TableSpec,
    _render_schema_qualified_identifiers,
    baseline_schema,
    baseline_table_statements,
    resolve_index,
)


class RevisionState(str, Enum):
    APPLIED = "applied"
    NOT_APPLIED = "not-applied"
    CONFLICT = "conflict"


@dataclass(frozen=True)
class RevisionInspection:
    revision: str
    state: RevisionState
    summary: str
    details: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()

    @property
    def adoptable(self) -> bool:
        return self.state is RevisionState.APPLIED

    @property
    def applicable(self) -> bool:
        return self.state is RevisionState.NOT_APPLIED


class DwsMigrationError(RuntimeError):
    """Fail-closed migration error with the STOP report contract."""

    def __init__(
        self,
        revision: str,
        *,
        observed: str,
        reason: str,
        details: Sequence[str] = (),
        repairs: Sequence[str] = (),
    ) -> None:
        self.revision = revision
        self.observed = observed
        self.reason = reason
        self.details = tuple(details)
        self.repairs = tuple(repairs)
        lines = [
            f"revision: {revision}",
            f"observed state: {observed}",
            f"why unsafe: {reason}",
        ]
        lines.extend(f"detail: {item}" for item in self.details)
        lines.extend(f"possible repair: {item}" for item in self.repairs)
        super().__init__("\n".join(lines))


@dataclass
class DwsRevisionContext:
    """One revision's read/write view of a DWS connection."""

    connection: Any
    config: dict
    model: SchemaModel
    root: Path = SCHEMA_ROOT
    revision: str = ""

    @property
    def schema(self) -> str:
        provider = get_provider(self.config["type"])
        schema = provider.physical_schema(self.config)
        if not schema:
            raise ValueError("DWS migration requires a physical schema")
        return schema

    @property
    def schema_sql(self) -> str:
        return gaussdb_schema_sql_identifier(self.schema)

    def qualified(self, table: str) -> str:
        return f"{self.schema_sql}.{table}"

    def table(self, name: str) -> TableSpec | None:
        return self.model.tables.get(name.lower())

    def has_table(self, name: str) -> bool:
        return self.table(name) is not None

    def columns(self, name: str) -> dict[str, ColumnSpec]:
        table = self.table(name)
        return dict(table.columns) if table is not None else {}

    def indexes(self, name: str) -> dict[str, IndexSpec]:
        table = self.table(name)
        return dict(table.indexes) if table is not None else {}

    def unique_columns(self, name: str) -> set[tuple[str, ...]]:
        table = self.table(name)
        return set(table.unique_constraints) if table is not None else set()

    def unique_constraint_name(self, table: str, columns: tuple[str, ...]) -> str | None:
        spec = self.table(table)
        if spec is None:
            return None
        return spec.unique_constraint_names.get(columns)

    def execute(self, sql: str, params: Sequence[Any] | None = None) -> None:
        cursor = self.connection.cursor()
        try:
            if params:
                cursor.execute(sql, tuple(params))
            else:
                cursor.execute(sql)
        finally:
            cursor.close()

    def fetchall(self, sql: str, params: Sequence[Any] | None = None) -> list[Any]:
        cursor = self.connection.cursor()
        try:
            if params:
                cursor.execute(sql, tuple(params))
            else:
                cursor.execute(sql)
            return list(cursor.fetchall())
        finally:
            cursor.close()


def _quote_identifier(value: str) -> str:
    return '"' + str(value).replace('"', '""') + '"'


def _unique_index_names(table: TableSpec, columns: tuple[str, ...]) -> list[str]:
    return [
        name
        for name, index in table.indexes.items()
        if index.unique and index.columns == columns
    ]


def _non_unique_index(table: TableSpec, name: str, columns: tuple[str, ...]) -> bool:
    index = table.indexes.get(name)
    return index is not None and index.columns == columns and not index.unique


def _baseline_statements(ctx: DwsRevisionContext, tables: Sequence[str]) -> list[str]:
    return [
        _render_schema_qualified_identifiers(
            statement, CANONICAL_BASELINE_SCHEMAS, ctx.schema
        )
        # A missing table at an earlier revision must not create later lookups
        # before their own conflict and adoption checks have run.
        for statement in baseline_table_statements("dws", list(tables), ctx.root, defer_lookups=True)
    ]


class DwsRevisionAdapter:
    revision: str

    def inspect(self, ctx: DwsRevisionContext) -> RevisionInspection:
        raise NotImplementedError

    def inspect_persistent_postcondition(
        self, ctx: DwsRevisionContext
    ) -> RevisionInspection:
        """Inspect invariants that must remain true after application writes.

        Most revisions have the same migration and persistent postconditions.
        A revision with a one-time backfill may override this to exclude
        transient data transformations while retaining permanent schema checks.
        """
        return self.inspect(ctx)

    def apply(self, ctx: DwsRevisionContext) -> None:
        raise NotImplementedError


# ---------------------------------------------------------------------------
# 0002_portable_asset_filter
# ---------------------------------------------------------------------------


class PortableAssetFilter(DwsRevisionAdapter):
    revision = "0002_portable_asset_filter"
    index_name = "idx_p_asset_table_filter"
    columns = ("layer_code", "domain_code")

    def inspect(self, ctx: DwsRevisionContext) -> RevisionInspection:
        table = ctx.table("p_asset_table")
        if table is None:
            return RevisionInspection(
                self.revision,
                RevisionState.CONFLICT,
                "p_asset_table is missing from the target schema",
                details=("the DWS baseline contract requires p_asset_table",),
                warnings=(),
            )
        index = table.indexes.get(self.index_name)
        if index is None:
            return RevisionInspection(
                self.revision,
                RevisionState.NOT_APPLIED,
                "portable asset filter index is absent",
            )
        if index.columns != self.columns or index.unique:
            return RevisionInspection(
                self.revision,
                RevisionState.CONFLICT,
                f"{self.index_name} exists with an unexpected definition",
                details=(
                    f"expected columns={self.columns!r}, unique=False",
                    f"observed columns={index.columns!r}, unique={index.unique!r}",
                ),
            )
        return RevisionInspection(
            self.revision,
            RevisionState.APPLIED,
            "portable asset filter index already exists",
        )

    def apply(self, ctx: DwsRevisionContext) -> None:
        ctx.execute(
            f"CREATE INDEX {self.index_name} ON {ctx.qualified('p_asset_table')} "
            "(layer_code, domain_code)"
        )


# ---------------------------------------------------------------------------
# 0003_open_repository_modules
# ---------------------------------------------------------------------------


class OpenRepositoryModules(DwsRevisionAdapter):
    revision = "0003_open_repository_modules"
    tables = (
        "p_upstream_system",
        "p_upstream_unload_time",
        "p_upstream_change_log",
        "p_push_system",
        "p_push_job",
        "p_push_job_field",
        "p_push_change_log",
        "p_report_asset",
        "p_manual_code_table",
        "p_lineage_snapshot",
        "p_lineage_node",
        "p_lineage_edge",
    )

    def inspect(self, ctx: DwsRevisionContext) -> RevisionInspection:
        present = [name for name in self.tables if ctx.has_table(name)]
        if len(present) == len(self.tables):
            return RevisionInspection(
                self.revision,
                RevisionState.APPLIED,
                "all open repository module tables already exist",
            )
        if not present:
            return RevisionInspection(
                self.revision,
                RevisionState.NOT_APPLIED,
                "no open repository module tables exist",
            )
        missing = [name for name in self.tables if name not in present]
        return RevisionInspection(
            self.revision,
            RevisionState.CONFLICT,
            "partial open repository module schema detected",
            details=(
                f"present: {', '.join(sorted(present))}",
                f"missing: {', '.join(sorted(missing))}",
            ),
            warnings=(),
        )

    def apply(self, ctx: DwsRevisionContext) -> None:
        for statement in _baseline_statements(ctx, self.tables):
            ctx.execute(statement)


# ---------------------------------------------------------------------------
# 0004_metadata_ingestion_identity
# ---------------------------------------------------------------------------


class MetadataIngestionIdentity(DwsRevisionAdapter):
    revision = "0004_metadata_ingestion_identity"
    asset_columns = {
        "catalog_name": "VARCHAR(128)",
        "database_name": "VARCHAR(128)",
        "source_key": "VARCHAR(64)",
        "asset_type": "VARCHAR(64)",
        "external_id": "VARCHAR(256)",
        "qualified_name": "VARCHAR(512)",
    }
    lineage_columns = {
        "source_key": "VARCHAR(64)",
        "content_hash": "VARCHAR(64)",
        "ingestion_id": "VARCHAR(64)",
    }
    legacy_unique = ("table_name",)
    identity_unique = ("source_key", "asset_type", "external_id")

    def _column_contract_conflicts(self, ctx: DwsRevisionContext) -> list[str]:
        conflicts: list[str] = []
        expected = baseline_schema("dws", ctx.root)
        for table_name, definitions in (
            ("p_asset_table", self.asset_columns),
            ("p_lineage_snapshot", self.lineage_columns),
        ):
            table = ctx.table(table_name)
            if table is None:
                continue
            expected_table = expected.tables[table_name]
            for column_name, type_name in definitions.items():
                actual_column = table.columns.get(column_name)
                if actual_column is None:
                    continue
                expected_column = expected_table.columns[column_name]
                if actual_column.type_name != type_name:
                    conflicts.append(
                        f"{table_name}.{column_name} type expected={type_name!r} "
                        f"observed={actual_column.type_name!r}"
                    )
                if actual_column.nullable != expected_column.nullable:
                    conflicts.append(
                        f"{table_name}.{column_name} nullable expected="
                        f"{expected_column.nullable!r} observed={actual_column.nullable!r}"
                    )
                if actual_column.default != expected_column.default:
                    conflicts.append(
                        f"{table_name}.{column_name} default expected="
                        f"{expected_column.default!r} observed={actual_column.default!r}"
                    )
        return conflicts

    def inspect(self, ctx: DwsRevisionContext) -> RevisionInspection:
        asset = ctx.table("p_asset_table")
        lineage = ctx.table("p_lineage_snapshot")
        if asset is None or lineage is None:
            missing = [
                name
                for name, spec in (
                    ("p_asset_table", asset),
                    ("p_lineage_snapshot", lineage),
                )
                if spec is None
            ]
            return RevisionInspection(
                self.revision,
                RevisionState.CONFLICT,
                "0004 target tables are missing",
                details=(f"missing: {', '.join(missing)}",),
            )

        column_conflicts = self._column_contract_conflicts(ctx)
        if column_conflicts:
            return RevisionInspection(
                self.revision,
                RevisionState.CONFLICT,
                "metadata identity columns do not match their required DWS shape",
                details=tuple(column_conflicts),
            )

        asset_present = [name for name in self.asset_columns if name in asset.columns]
        asset_new = len(asset_present) == len(self.asset_columns)
        asset_old = not asset_present
        lineage_present = [name for name in self.lineage_columns if name in lineage.columns]
        lineage_new = len(lineage_present) == len(self.lineage_columns)
        lineage_old = not lineage_present

        legacy_unique = self.legacy_unique in asset.unique_constraints or bool(
            _unique_index_names(asset, self.legacy_unique)
        )
        identity_unique = self.identity_unique in asset.unique_constraints or bool(
            _unique_index_names(asset, self.identity_unique)
        )

        if asset_new and not legacy_unique and identity_unique and lineage_new:
            return RevisionInspection(
                self.revision,
                RevisionState.APPLIED,
                "asset identity columns, identity unique key and lineage columns already exist",
            )
        if asset_old and legacy_unique and not identity_unique:
            return RevisionInspection(
                self.revision,
                RevisionState.NOT_APPLIED,
                "legacy asset identity shape detected",
                details=(
                    "asset side: pre-0004 shape",
                    "lineage side: " + ("new shape" if lineage_new else "pre-0004 shape"),
                ),
            )
        if asset_new and not legacy_unique and identity_unique and lineage_old:
            return RevisionInspection(
                self.revision,
                RevisionState.NOT_APPLIED,
                "asset identity contract is complete; only additive lineage columns remain",
            )

        details: list[str] = [
            f"asset columns present: {', '.join(sorted(asset_present)) or 'none'}",
            f"lineage columns present: {', '.join(sorted(lineage_present)) or 'none'}",
            f"legacy UNIQUE(table_name): {legacy_unique}",
            f"identity UNIQUE{self.identity_unique!r}: {identity_unique}",
        ]
        return RevisionInspection(
            self.revision,
            RevisionState.CONFLICT,
            "asset identity contract is partially applied",
            details=tuple(details),
        )

    def apply(self, ctx: DwsRevisionContext) -> None:
        asset = ctx.table("p_asset_table")
        if asset is None or ctx.table("p_lineage_snapshot") is None:
            raise DwsMigrationError(
                self.revision,
                observed="0004 target tables are missing",
                reason="the canonical DWS baseline tables must exist before this revision",
                repairs=("verify the target schema and rerun from the recorded ledger revision",),
            )
        for name, type_sql in self.asset_columns.items():
            if name not in asset.columns:
                ctx.execute(
                    f"ALTER TABLE {ctx.qualified('p_asset_table')} ADD COLUMN {name} {type_sql}"
                )

        legacy_name = ctx.unique_constraint_name("p_asset_table", self.legacy_unique)
        if legacy_name is not None:
            ctx.execute(
                f"ALTER TABLE {ctx.qualified('p_asset_table')} "
                f"DROP CONSTRAINT {_quote_identifier(legacy_name)}"
            )
        else:
            for index_name in _unique_index_names(asset, self.legacy_unique):
                ctx.execute(f"DROP INDEX {ctx.qualified(index_name)}")

        if not (
            self.identity_unique in ctx.unique_columns("p_asset_table")
            or _unique_index_names(asset, self.identity_unique)
        ):
            ctx.execute(
                f"ALTER TABLE {ctx.qualified('p_asset_table')} "
                "ADD CONSTRAINT uq_p_asset_ingestion_identity "
                "UNIQUE (source_key, asset_type, external_id)"
            )

        lineage = ctx.table("p_lineage_snapshot")
        assert lineage is not None
        for name, type_sql in self.lineage_columns.items():
            if name not in lineage.columns:
                ctx.execute(
                    f"ALTER TABLE {ctx.qualified('p_lineage_snapshot')} "
                    f"ADD COLUMN {name} {type_sql}"
                )


# ---------------------------------------------------------------------------
# 0005_rbac_persistence
# ---------------------------------------------------------------------------


class RbacPersistence(DwsRevisionAdapter):
    revision = "0005_rbac_persistence"
    tables = ("p_role", "p_permission", "p_role_permission")
    index_name = "idx_p_role_permission_permission"
    index_columns = ("permission_code",)

    def _table_shape_conflicts(
        self, ctx: DwsRevisionContext, table_name: str
    ) -> list[str]:
        actual = ctx.table(table_name)
        if actual is None:
            return [f"{table_name} is missing"]
        expected = baseline_schema("dws", ctx.root).tables[table_name]
        conflicts: list[str] = []
        for column_name, expected_column in expected.columns.items():
            actual_column = actual.columns.get(column_name)
            if actual_column is None:
                conflicts.append(f"{table_name} missing column {column_name}")
                continue
            if actual_column.type_name != expected_column.type_name:
                conflicts.append(
                    f"{table_name}.{column_name} type expected={expected_column.type_name!r} "
                    f"observed={actual_column.type_name!r}"
                )
            if actual_column.nullable != expected_column.nullable:
                conflicts.append(
                    f"{table_name}.{column_name} nullable expected={expected_column.nullable!r} "
                    f"observed={actual_column.nullable!r}"
                )
            if actual_column.default != expected_column.default:
                conflicts.append(
                    f"{table_name}.{column_name} default expected={expected_column.default!r} "
                    f"observed={actual_column.default!r}"
                )
        if actual.primary_key != expected.primary_key:
            conflicts.append(
                f"{table_name} primary key expected={expected.primary_key!r} "
                f"observed={actual.primary_key!r}"
            )
        if actual.unique_constraints != expected.unique_constraints:
            conflicts.append(f"{table_name} unique constraints differ from canonical DWS shape")
        if actual.foreign_keys != expected.foreign_keys:
            conflicts.append(f"{table_name} physical foreign keys differ from DWS policy")
        for index_name, expected_index in expected.indexes.items():
            actual_index = actual.indexes.get(index_name)
            if actual_index is None:
                continue
            if (actual_index.columns, actual_index.unique) != (
                expected_index.columns,
                expected_index.unique,
            ):
                conflicts.append(
                    f"{table_name}.{index_name} index expected="
                    f"{expected_index!r} observed={actual_index!r}"
                )
        return conflicts

    def inspect(self, ctx: DwsRevisionContext) -> RevisionInspection:
        present = [name for name in self.tables if ctx.has_table(name)]
        if not present:
            return RevisionInspection(
                self.revision,
                RevisionState.NOT_APPLIED,
                "no RBAC tables exist",
            )
        if len(present) != len(self.tables):
            missing = [name for name in self.tables if name not in present]
            return RevisionInspection(
                self.revision,
                RevisionState.CONFLICT,
                "partial RBAC table set detected",
                details=(
                    f"present: {', '.join(sorted(present))}",
                    f"missing: {', '.join(sorted(missing))}",
                ),
            )
        for name in self.tables:
            conflicts = self._table_shape_conflicts(ctx, name)
            if conflicts:
                return RevisionInspection(
                    self.revision,
                    RevisionState.CONFLICT,
                    f"RBAC table {name} does not match its DWS schema contract",
                    details=tuple(conflicts),
                )
        if not _non_unique_index(ctx.table("p_role_permission"), self.index_name, self.index_columns):
            return RevisionInspection(
                self.revision,
                RevisionState.NOT_APPLIED,
                "RBAC tables exist but the permission lookup index is absent",
            )
        return RevisionInspection(
            self.revision,
            RevisionState.APPLIED,
            "RBAC tables and permission lookup index already exist",
        )

    def apply(self, ctx: DwsRevisionContext) -> None:
        if not all(ctx.has_table(name) for name in self.tables):
            for statement in _baseline_statements(ctx, self.tables):
                ctx.execute(statement)
            return
        table = ctx.table("p_role_permission")
        if not _non_unique_index(table, self.index_name, self.index_columns):
            ctx.execute(
                f"CREATE INDEX {self.index_name} ON {ctx.qualified('p_role_permission')} "
                "(permission_code)"
            )


# ---------------------------------------------------------------------------
# 0006_field_mapping_upstream_id
# ---------------------------------------------------------------------------


class FieldMappingUpstreamId(DwsRevisionAdapter):
    revision = "0006_field_mapping_upstream_id"
    table = "p_field_mapping_table"
    upstream_index = "idx_p_field_mapping_table_uk_01"
    identity_index = "idx_p_field_mapping_table_identity"
    upstream_index_columns = ("upstream_system_id", "source_table_name")
    identity_index_columns = (
        "upstream_system_id",
        "source_table_name",
        "target_layer_code",
        "target_table_name",
        "load_mode",
    )

    def _data_state(self, ctx: DwsRevisionContext):
        mapping_rows = ctx.fetchall(
            f"SELECT table_pk, data_source_id, upstream_system_id, source_table_name "
            f"FROM {ctx.qualified(self.table)}"
        )
        system_rows = ctx.fetchall(
            "SELECT system_pk, data_source_id, system_id, system_abbr, system_name "
            f"FROM {ctx.qualified('p_upstream_system')}"
        )
        mapping = [
            {
                "table_pk": row[0],
                "data_source_id": row[1],
                "upstream_system_id": row[2],
                "source_table_name": row[3],
            }
            for row in mapping_rows
        ]
        systems = [
            {
                "system_pk": row[0],
                "data_source_id": row[1],
                "system_id": row[2],
                "system_abbr": row[3],
                "system_name": row[4],
            }
            for row in system_rows
        ]
        return mapping, systems

    def inspect(self, ctx: DwsRevisionContext) -> RevisionInspection:
        table = ctx.table(self.table)
        if table is None:
            return RevisionInspection(
                self.revision,
                RevisionState.CONFLICT,
                f"{self.table} is missing from the target schema",
            )
        if "upstream_system_id" not in table.columns or "data_source_id" not in table.columns:
            return RevisionInspection(
                self.revision,
                RevisionState.CONFLICT,
                f"{self.table} is missing the upstream identity columns",
                details=(
                    "expected columns: data_source_id, upstream_system_id",
                    f"observed columns: {', '.join(sorted(table.columns))}",
                ),
            )

        index = table.indexes.get(self.upstream_index)
        if index is not None and (
            index.columns != self.upstream_index_columns or not index.unique
        ):
            return RevisionInspection(
                self.revision,
                RevisionState.CONFLICT,
                f"{self.upstream_index} exists with an unexpected definition",
                details=(
                    f"expected columns={self.upstream_index_columns!r}, unique=True",
                    f"observed columns={index.columns!r}, unique={index.unique!r}",
                ),
            )
        identity_index = _non_unique_index(
            table, self.identity_index, self.identity_index_columns
        )
        upstream_not_null = not table.columns["upstream_system_id"].nullable
        data_source_nullable = table.columns["data_source_id"].nullable

        mapping_rows, system_rows = self._data_state(ctx)
        plan = plan_upstream_backfill(mapping_rows, system_rows)
        duplicates = duplicate_mapping_keys(mapping_rows, plan.updates)

        if upstream_not_null and data_source_nullable and (index is not None or identity_index):
            warnings = []
            if plan.errors:
                warnings.append(
                    "existing upstream_system_id values contain unresolved rows: "
                    + "; ".join(plan.errors)
                )
            return RevisionInspection(
                self.revision,
                RevisionState.APPLIED,
                "field mapping upstream identity contract already exists",
                warnings=tuple(warnings),
            )

        if plan.errors or duplicates:
            details = list(plan.errors)
            details.extend(item.describe() for item in duplicates)
            return RevisionInspection(
                self.revision,
                RevisionState.CONFLICT,
                "field mapping data cannot be backfilled deterministically",
                details=tuple(details),
            )

        return RevisionInspection(
            self.revision,
            RevisionState.NOT_APPLIED,
            "field mapping upstream identity backfill is pending",
            details=(
                f"planned backfill rows: {len(plan.updates)}",
                "upstream_system_id is nullable: " + str(not upstream_not_null),
                f"data_source_id is nullable: {data_source_nullable}",
                f"unique index present: {index is not None}",
            ),
        )

    def apply(self, ctx: DwsRevisionContext) -> None:
        table = ctx.table(self.table)
        if table is None:
            raise DwsMigrationError(
                self.revision,
                observed=f"{self.table} is missing",
                reason="the field-mapping table must exist before this revision",
            )
        mapping_rows, system_rows = self._data_state(ctx)
        plan = plan_upstream_backfill(mapping_rows, system_rows)
        if plan.errors:
            raise DwsMigrationError(
                self.revision,
                observed="field mapping backfill data is ambiguous",
                reason="0006 never guesses between multiple or missing upstream systems",
                details=plan.errors,
                repairs=(
                    "add an explicit upstream system for each unresolved data_source_id",
                    "or set p_field_mapping_table.upstream_system_id explicitly",
                ),
            )
        duplicates = duplicate_mapping_keys(mapping_rows, plan.updates)
        if duplicates:
            raise DwsMigrationError(
                self.revision,
                observed="duplicate (upstream_system_id, source_table_name) keys",
                reason="the stable unique relation cannot be created without losing rows",
                details=tuple(item.describe() for item in duplicates),
                repairs=("resolve the duplicate mapping rows before retrying",),
            )

        for table_pk, system_pk in plan.updates:
            ctx.execute(
                f"UPDATE {ctx.qualified(self.table)} SET upstream_system_id = ? "
                "WHERE table_pk = ? AND upstream_system_id IS NULL",
                (system_pk, table_pk),
            )

        if table.columns["data_source_id"].nullable is False:
            ctx.execute(
                f"ALTER TABLE {ctx.qualified(self.table)} "
                "ALTER COLUMN data_source_id DROP NOT NULL"
            )
        if table.columns["upstream_system_id"].nullable:
            ctx.execute(
                f"ALTER TABLE {ctx.qualified(self.table)} "
                "ALTER COLUMN upstream_system_id SET NOT NULL"
            )
        if not _non_unique_index(table, self.identity_index, self.identity_index_columns):
            index = table.indexes.get(self.upstream_index)
            if index is None:
                ctx.execute(
                    f"CREATE UNIQUE INDEX {self.upstream_index} ON {ctx.qualified(self.table)} "
                    "(upstream_system_id, source_table_name)"
                )


# ---------------------------------------------------------------------------
# 0007_binary_status_contract
# ---------------------------------------------------------------------------


class BinaryStatusContract(DwsRevisionAdapter):
    revision = "0007_binary_status_contract"
    table = "p_manual_code_table"
    check_name = "ck_p_manual_code_table_status_code"
    canonical_default = "enabled"
    known_statuses = {"active", "draft", "enabled", "disabled"}
    legacy_statuses = {"active", "draft"}

    def _status_checks(self, ctx: DwsRevisionContext) -> list[tuple[str, str]]:
        rows = ctx.fetchall(
            "SELECT c.conname, pg_get_constraintdef(c.oid) "
            "FROM pg_constraint c "
            "JOIN pg_class t ON t.oid = c.conrelid "
            "JOIN pg_namespace n ON n.oid = t.relnamespace "
            "WHERE n.nspname = ? AND t.relname = ? AND c.contype = 'c' "
            "ORDER BY c.conname",
            (ctx.schema, self.table),
        )
        return [(str(row[0]), str(row[1] or "")) for row in rows]

    @staticmethod
    def _is_status_check(expression: str) -> bool:
        return "status_code" in expression.lower()

    @staticmethod
    def _is_canonical_check(expression: str) -> bool:
        lowered = expression.lower()
        return (
            "status_code" in lowered
            and "enabled" in lowered
            and "disabled" in lowered
            and "draft" not in lowered
            and "active" not in lowered
        )

    def inspect(self, ctx: DwsRevisionContext) -> RevisionInspection:
        table = ctx.table(self.table)
        if table is None:
            return RevisionInspection(
                self.revision,
                RevisionState.CONFLICT,
                f"{self.table} is missing from the target schema",
                details=("the open repository module revision must run before 0007",),
            )
        status_column = table.columns.get("status_code")
        if status_column is None:
            return RevisionInspection(
                self.revision,
                RevisionState.CONFLICT,
                f"{self.table} is missing the status_code column",
            )

        checks = self._status_checks(ctx)
        canonical_check = any(
            self._is_canonical_check(expression) for _, expression in checks
        )
        statuses = {
            str(row[0]).strip()
            for row in ctx.fetchall(
                f"SELECT DISTINCT status_code FROM {ctx.qualified(self.table)}"
            )
            if row[0] is not None
        }
        unknown = sorted(statuses - self.known_statuses)
        if unknown:
            return RevisionInspection(
                self.revision,
                RevisionState.CONFLICT,
                "p_manual_code_table contains status values outside the binary contract",
                details=(f"unknown status values: {', '.join(unknown)}",),
            )
        legacy_rows = sorted(statuses & self.legacy_statuses)
        default = status_column.default

        if (
            canonical_check
            and default == self.canonical_default
            and not legacy_rows
        ):
            return RevisionInspection(
                self.revision,
                RevisionState.APPLIED,
                "binary status default, check and rows already satisfy the contract",
            )
        return RevisionInspection(
            self.revision,
            RevisionState.NOT_APPLIED,
            "binary status contract is pending",
            details=(
                f"server default: {default!r}",
                f"canonical check present: {canonical_check}",
                f"legacy status rows: {', '.join(legacy_rows) or 'none'}",
            ),
        )

    def apply(self, ctx: DwsRevisionContext) -> None:
        table = ctx.table(self.table)
        if table is None:
            raise DwsMigrationError(
                self.revision,
                observed=f"{self.table} is missing",
                reason="the open repository module revision must run before 0007",
            )
        checks = self._status_checks(ctx)
        canonical_check = False
        for name, expression in checks:
            if not self._is_status_check(expression):
                continue
            if self._is_canonical_check(expression):
                canonical_check = True
                continue
            ctx.execute(
                f"ALTER TABLE {ctx.qualified(self.table)} "
                f"DROP CONSTRAINT {_quote_identifier(name)}"
            )

        ctx.execute(
            f"UPDATE {ctx.qualified(self.table)} SET status_code = 'enabled' "
            "WHERE status_code = 'active'"
        )
        ctx.execute(
            f"UPDATE {ctx.qualified(self.table)} SET status_code = 'disabled' "
            "WHERE status_code = 'draft'"
        )
        ctx.execute(
            f"ALTER TABLE {ctx.qualified(self.table)} "
            "ALTER COLUMN status_code SET DEFAULT 'enabled'"
        )
        if not canonical_check:
            ctx.execute(
                f"ALTER TABLE {ctx.qualified(self.table)} "
                f"ADD CONSTRAINT {self.check_name} "
                "CHECK (status_code IN ('enabled', 'disabled'))"
            )


# ---------------------------------------------------------------------------
# 0008_indicator_semantic_contract
# ---------------------------------------------------------------------------


class IndicatorSemanticContract(DwsRevisionAdapter):
    revision = "0008_indicator_semantic_contract"
    table = "p_indicator_item"
    reference_index = "idx_p_indicator_semantic_ref"
    reference_columns = ("source_asset_id", "result_field_id")
    new_columns = {
        "source_asset_id": "BIGINT",
        "result_field_id": "BIGINT",
        "aggregation_code": "VARCHAR(32)",
        "semantic_state": "VARCHAR(32) NOT NULL DEFAULT 'candidate'",
    }

    def _column_contract_conflicts(self, ctx: DwsRevisionContext) -> list[str]:
        actual = ctx.table(self.table)
        if actual is None:
            return []
        expected = baseline_schema("dws", ctx.root).tables[self.table]
        conflicts: list[str] = []
        for name in self.new_columns:
            actual_column = actual.columns.get(name)
            if actual_column is None:
                continue
            expected_column = expected.columns[name]
            if actual_column.type_name != expected_column.type_name:
                conflicts.append(
                    f"{name} type expected={expected_column.type_name!r} "
                    f"observed={actual_column.type_name!r}"
                )
            if actual_column.nullable != expected_column.nullable:
                conflicts.append(
                    f"{name} nullable expected={expected_column.nullable!r} "
                    f"observed={actual_column.nullable!r}"
                )
            if actual_column.default != expected_column.default:
                conflicts.append(
                    f"{name} default expected={expected_column.default!r} "
                    f"observed={actual_column.default!r}"
                )
        return conflicts

    def _data_plan(self, ctx: DwsRevisionContext):
        indicator_rows = ctx.fetchall(
            "SELECT indicator_pk, result_table_name, result_field_name, "
            f"source_asset_id, result_field_id FROM {ctx.qualified(self.table)}"
        )
        asset_rows = ctx.fetchall(
            "SELECT asset_id, table_name, schema_name, catalog_name, qualified_name, "
            f"is_deleted FROM {ctx.qualified('p_asset_table')}"
        )
        field_rows = ctx.fetchall(
            "SELECT field_id, asset_id, field_name, is_deleted "
            f"FROM {ctx.qualified('p_asset_field')}"
        )
        indicators = [
            {
                "indicator_pk": row[0],
                "result_table_name": row[1],
                "result_field_name": row[2],
                "source_asset_id": row[3],
                "result_field_id": row[4],
            }
            for row in indicator_rows
        ]
        assets = [
            {
                "asset_id": row[0],
                "table_name": row[1],
                "schema_name": row[2],
                "catalog_name": row[3],
                "qualified_name": row[4],
                "is_deleted": row[5],
            }
            for row in asset_rows
        ]
        fields = [
            {
                "field_id": row[0],
                "asset_id": row[1],
                "field_name": row[2],
                "is_deleted": row[3],
            }
            for row in field_rows
        ]
        return plan_indicator_reference_backfill(indicators, assets, fields)

    def _inspect_structure(self, ctx: DwsRevisionContext) -> RevisionInspection:
        table = ctx.table(self.table)
        if table is None:
            return RevisionInspection(
                self.revision,
                RevisionState.CONFLICT,
                f"{self.table} is missing from the target schema",
            )
        present = [name for name in self.new_columns if name in table.columns]
        if not present:
            return RevisionInspection(
                self.revision,
                RevisionState.NOT_APPLIED,
                "indicator semantic columns are absent",
            )
        if len(present) != len(self.new_columns):
            missing = [name for name in self.new_columns if name not in table.columns]
            return RevisionInspection(
                self.revision,
                RevisionState.CONFLICT,
                "indicator semantic columns are partially present",
                details=(
                    f"present: {', '.join(sorted(present))}",
                    f"missing: {', '.join(sorted(missing))}",
                ),
            )
        column_conflicts = self._column_contract_conflicts(ctx)
        if column_conflicts:
            return RevisionInspection(
                self.revision,
                RevisionState.CONFLICT,
                "indicator semantic columns do not match their DWS contract",
                details=tuple(column_conflicts),
            )
        if not _non_unique_index(table, self.reference_index, self.reference_columns):
            return RevisionInspection(
                self.revision,
                RevisionState.CONFLICT,
                "indicator semantic columns exist but the reference index is missing",
                details=(
                    f"expected non-unique index {self.reference_index}{self.reference_columns!r}",
                ),
            )
        return RevisionInspection(
            self.revision,
            RevisionState.APPLIED,
            "indicator semantic schema contract already exists",
        )

    def _null_semantic_state_count(self, ctx: DwsRevisionContext) -> int:
        rows = ctx.fetchall(
            f"SELECT COUNT(*) FROM {ctx.qualified(self.table)} "
            "WHERE semantic_state IS NULL"
        )
        return int(rows[0][0]) if rows else 0

    def inspect_persistent_postcondition(
        self, ctx: DwsRevisionContext
    ) -> RevisionInspection:
        """Keep permanent schema/data invariants separate from the 0008 backfill.

        Reference columns are nullable by contract. Their one-time exact-match
        backfill is not a permanent invariant because application writes may
        intentionally leave either reference NULL after 0008 has completed.
        """
        structure = self._inspect_structure(ctx)
        if structure.state is not RevisionState.APPLIED:
            return structure
        null_states = self._null_semantic_state_count(ctx)
        if null_states:
            return RevisionInspection(
                self.revision,
                RevisionState.NOT_APPLIED,
                "indicator semantic_state contains NULL values",
                details=(f"rows with NULL semantic_state: {null_states}",),
            )
        return structure

    def inspect(self, ctx: DwsRevisionContext) -> RevisionInspection:
        structure = self._inspect_structure(ctx)
        if structure.state is not RevisionState.APPLIED:
            return structure
        pending_updates = self._data_plan(ctx)
        null_count = self._null_semantic_state_count(ctx)
        if pending_updates or null_count:
            return RevisionInspection(
                self.revision,
                RevisionState.NOT_APPLIED,
                "indicator semantic structure exists but the backfill is incomplete",
                details=(
                    f"pending reference updates: {len(pending_updates)}",
                    f"rows with NULL semantic_state: {null_count}",
                ),
            )
        return RevisionInspection(
            self.revision,
            RevisionState.APPLIED,
            "indicator semantic schema and one-time backfill are complete",
        )

    def apply(self, ctx: DwsRevisionContext) -> None:
        table = ctx.table(self.table)
        if table is None:
            raise DwsMigrationError(
                self.revision,
                observed=f"{self.table} is missing",
                reason="the indicator table must exist before this revision",
            )
        for name, type_sql in self.new_columns.items():
            if name not in table.columns:
                ctx.execute(
                    f"ALTER TABLE {ctx.qualified(self.table)} ADD COLUMN {name} {type_sql}"
                )
        if not _non_unique_index(table, self.reference_index, self.reference_columns):
            ctx.execute(
                f"CREATE INDEX {self.reference_index} ON {ctx.qualified(self.table)} "
                "(source_asset_id, result_field_id)"
            )
        ctx.execute(
            f"UPDATE {ctx.qualified(self.table)} SET semantic_state = 'candidate' "
            "WHERE semantic_state IS NULL"
        )
        for update in self._data_plan(ctx):
            assignments = ", ".join(
                f"{column} = ?" for column in update.values
            )
            ctx.execute(
                f"UPDATE {ctx.qualified(self.table)} SET {assignments} "
                f"WHERE indicator_pk = ? AND "
                + " AND ".join(f"{column} IS NULL" for column in update.values),
                (*update.values.values(), update.indicator_pk),
            )


# ---------------------------------------------------------------------------
# 0009_upstream_option_contract
# ---------------------------------------------------------------------------


class UpstreamOptionContract(DwsRevisionAdapter):
    revision = "0009_upstream_option_contract"

    def _plan(self, ctx: DwsRevisionContext):
        category_rows = ctx.fetchall(
            "SELECT category_id, category_code FROM "
            f"{ctx.qualified('p_code_category')}"
        )
        item_rows = ctx.fetchall(
            "SELECT item_id, category_code, item_code FROM "
            f"{ctx.qualified('p_code_item')}"
        )
        categories = [
            {"category_id": row[0], "category_code": row[1]} for row in category_rows
        ]
        items = [
            {"item_id": row[0], "category_code": row[1], "item_code": row[2]}
            for row in item_rows
        ]
        return plan_code_option_seed(
            categories, items, specs=PLATFORM_OPTION_CATEGORY_SPECS
        )

    def inspect(self, ctx: DwsRevisionContext) -> RevisionInspection:
        if not (ctx.has_table("p_code_category") and ctx.has_table("p_code_item")):
            return RevisionInspection(
                self.revision,
                RevisionState.CONFLICT,
                "code category/item tables are missing from the target schema",
            )
        plan = self._plan(ctx)
        if plan.empty:
            return RevisionInspection(
                self.revision,
                RevisionState.APPLIED,
                "all required platform UPSTREAM_DB_TYPE categories and items already exist",
            )
        return RevisionInspection(
            self.revision,
            RevisionState.NOT_APPLIED,
            "platform UPSTREAM_DB_TYPE seed rows are missing",
            details=(
                f"missing categories: {len(plan.categories)}",
                f"missing items: {len(plan.items)}",
            ),
        )

    def apply(self, ctx: DwsRevisionContext) -> None:
        plan = self._plan(ctx)
        for values in plan.categories:
            columns = tuple(values)
            placeholders = ", ".join("?" for _ in columns)
            ctx.execute(
                f"INSERT INTO {ctx.qualified('p_code_category')} "
                f"({', '.join(columns)}) VALUES ({placeholders})",
                tuple(values[column] for column in columns),
            )
        for values in plan.items:
            columns = tuple(values)
            placeholders = ", ".join("?" for _ in columns)
            ctx.execute(
                f"INSERT INTO {ctx.qualified('p_code_item')} "
                f"({', '.join(columns)}) VALUES ({placeholders})",
                tuple(values[column] for column in columns),
            )


# ---------------------------------------------------------------------------
# 0010_field_mapping_identity
# ---------------------------------------------------------------------------


class FieldMappingIdentity(DwsRevisionAdapter):
    revision = "0010_field_mapping_identity"
    table = "p_field_mapping_table"
    obsolete_index = "idx_p_field_mapping_table_uk_01"
    identity_index = "idx_p_field_mapping_table_identity"
    source_only_columns = ("upstream_system_id", "source_table_name")
    identity_columns = (
        "upstream_system_id",
        "source_table_name",
        "target_layer_code",
        "target_table_name",
        "load_mode",
    )

    def _source_only_conflicts(self, table: TableSpec) -> list[str]:
        conflicts: list[str] = []
        for name, index in table.indexes.items():
            if (
                name != self.obsolete_index
                and index.unique
                and index.columns == self.source_only_columns
            ):
                conflicts.append(f"unique index {name} on {self.source_only_columns!r}")
        if self.source_only_columns in table.unique_constraints:
            conflicts.append(
                f"unique constraint on {self.source_only_columns!r}"
            )
        return conflicts

    def inspect(self, ctx: DwsRevisionContext) -> RevisionInspection:
        table = ctx.table(self.table)
        if table is None:
            return RevisionInspection(
                self.revision,
                RevisionState.CONFLICT,
                f"{self.table} is missing from the target schema",
            )
        identity = table.indexes.get(self.identity_index)
        if identity is not None and (
            identity.columns != self.identity_columns or identity.unique
        ):
            return RevisionInspection(
                self.revision,
                RevisionState.CONFLICT,
                f"{self.identity_index} exists with an unexpected definition",
                details=(
                    f"expected columns={self.identity_columns!r}, unique=False",
                    f"observed columns={identity.columns!r}, unique={identity.unique!r}",
                ),
            )
        conflicts = self._source_only_conflicts(table)
        if conflicts:
            return RevisionInspection(
                self.revision,
                RevisionState.CONFLICT,
                "an alternate source-only unique key still exists",
                details=tuple(conflicts),
            )
        obsolete = table.indexes.get(self.obsolete_index)
        if identity is not None:
            if obsolete is not None:
                return RevisionInspection(
                    self.revision,
                    RevisionState.CONFLICT,
                    "both the obsolete source-only unique index and the identity index exist",
                    details=(
                        f"{self.obsolete_index} must be removed explicitly before retrying",
                    ),
                )
            return RevisionInspection(
                self.revision,
                RevisionState.APPLIED,
                "identity index already exists and the obsolete unique index is gone",
            )
        if obsolete is not None:
            return RevisionInspection(
                self.revision,
                RevisionState.NOT_APPLIED,
                "obsolete source-only unique index is present",
            )
        return RevisionInspection(
            self.revision,
            RevisionState.CONFLICT,
            "neither the obsolete source-only unique index nor the identity index exists",
            details=("the recorded revision does not match the physical index state",),
        )

    def apply(self, ctx: DwsRevisionContext) -> None:
        table = ctx.table(self.table)
        if table is None:
            raise DwsMigrationError(
                self.revision,
                observed=f"{self.table} is missing",
                reason="the field-mapping table must exist before this revision",
            )
        obsolete = table.indexes.get(self.obsolete_index)
        if obsolete is not None:
            ctx.execute(f"DROP INDEX {ctx.qualified(self.obsolete_index)}")
        if not _non_unique_index(table, self.identity_index, self.identity_columns):
            ctx.execute(
                f"CREATE INDEX {self.identity_index} ON {ctx.qualified(self.table)} "
                "(upstream_system_id, source_table_name, target_layer_code, "
                "target_table_name, load_mode)"
            )


# ---------------------------------------------------------------------------
# 0011_push_job_freq_desc_capacity
# ---------------------------------------------------------------------------

_BOUNDED_TEXT_RE = re.compile(
    r"(?:CHARACTER\s+VARYING|VARCHAR)\s*\(\s*(\d+)\s*\)", re.I
)
_UNLIMITED_TEXT_TYPES = {"TEXT", "CHARACTER VARYING", "VARCHAR", "CLOB"}


def _text_capacity(type_name: str) -> tuple[bool, int | None]:
    """Return ``(recognized, length)`` for a text column type.

    ``length is None`` means the type stores text without a fixed limit.
    """
    normalized = " ".join(str(type_name or "").upper().split())
    match = _BOUNDED_TEXT_RE.fullmatch(normalized)
    if match:
        return True, int(match.group(1))
    if normalized in _UNLIMITED_TEXT_TYPES:
        return True, None
    return False, None


class PushJobFreqDescCapacity(DwsRevisionAdapter):
    revision = "0011_push_job_freq_desc_capacity"
    table = "p_push_job"
    column = "freq_desc"
    target_length = 1000

    def inspect(self, ctx: DwsRevisionContext) -> RevisionInspection:
        table = ctx.table(self.table)
        if table is None:
            return RevisionInspection(
                self.revision,
                RevisionState.CONFLICT,
                f"{self.table} is missing from the target schema",
            )
        column = table.columns.get(self.column)
        if column is None:
            return RevisionInspection(
                self.revision,
                RevisionState.CONFLICT,
                f"{self.table}.{self.column} is missing from the target schema",
            )
        recognized, length = _text_capacity(column.type_name)
        if not recognized:
            return RevisionInspection(
                self.revision,
                RevisionState.CONFLICT,
                f"{self.table}.{self.column} has an unsupported type for this revision",
                details=(f"observed type: {column.type_name}",),
            )
        if length is None or length >= self.target_length:
            return RevisionInspection(
                self.revision,
                RevisionState.APPLIED,
                f"{self.table}.{self.column} already meets the {self.target_length} capacity",
                details=(f"observed type: {column.type_name}",),
            )
        return RevisionInspection(
            self.revision,
            RevisionState.NOT_APPLIED,
            f"{self.table}.{self.column} capacity {length} is below {self.target_length}",
            details=(f"observed type: {column.type_name}",),
        )

    def apply(self, ctx: DwsRevisionContext) -> None:
        ctx.execute(
            f"ALTER TABLE {ctx.qualified(self.table)} "
            f"ALTER COLUMN {self.column} TYPE VARCHAR({self.target_length})"
        )


# ---------------------------------------------------------------------------
# 0012_search_hot_keywords
# ---------------------------------------------------------------------------


def _canonical_column_type(type_name: str) -> str:
    normalized = " ".join(str(type_name or "").upper().split())
    normalized = normalized.replace("CHARACTER VARYING", "VARCHAR")
    normalized = normalized.replace("CHARACTER(", "CHAR(")
    if normalized in {"INT", "INT4"}:
        return "INTEGER"
    if normalized == "TIMESTAMP WITHOUT TIME ZONE":
        return "TIMESTAMP"
    return normalized


def _is_nonempty_keyword_check(expression: str) -> bool:
    normalized = str(expression or "").lower().replace('"', "").replace("`", "")
    normalized = re.sub(
        r"::(?:character varying|varchar|text)(?:\(\d+\))?", "", normalized
    )
    normalized = re.sub(r"\s+", "", normalized)
    if normalized.startswith("check"):
        normalized = normalized[5:]
    normalized = re.sub(r"[()]", "", normalized)
    return normalized == "keyword<>''"


class SearchHotKeywords(DwsRevisionAdapter):
    seed_plan = staticmethod(plan_search_hot_keyword_seed)
    revision = "0012_search_hot_keywords"
    table = "p_search_hot_keyword"

    def _shape_conflicts(self, ctx: DwsRevisionContext) -> list[str]:
        actual = ctx.table(self.table)
        if actual is None:
            return []
        expected = baseline_schema("dws", ctx.root).tables.get(self.table)
        if expected is None:
            return ["canonical DWS baseline has no search-hot-keyword table"]
        conflicts: list[str] = []
        if actual.primary_key != expected.primary_key:
            conflicts.append(
                f"primary key expected={expected.primary_key!r} observed={actual.primary_key!r}"
            )
        if actual.unique_constraints != expected.unique_constraints:
            conflicts.append(
                "unique constraints differ from the canonical keyword/category contract"
            )
        if set(actual.columns) != set(expected.columns):
            conflicts.append(
                f"columns expected={sorted(expected.columns)!r} observed={sorted(actual.columns)!r}"
            )
            return conflicts
        for name, expected_column in expected.columns.items():
            actual_column = actual.columns[name]
            if _canonical_column_type(actual_column.type_name) != _canonical_column_type(
                expected_column.type_name
            ):
                conflicts.append(
                    f"{name} type expected={expected_column.type_name!r} "
                    f"observed={actual_column.type_name!r}"
                )
            if actual_column.nullable != expected_column.nullable:
                conflicts.append(
                    f"{name} nullable expected={expected_column.nullable!r} "
                    f"observed={actual_column.nullable!r}"
                )
            if actual_column.default != expected_column.default:
                conflicts.append(
                    f"{name} default expected={expected_column.default!r} "
                    f"observed={actual_column.default!r}"
                )
        checks = ctx.fetchall(
            "SELECT c.conname, pg_get_constraintdef(c.oid) "
            "FROM pg_constraint c "
            "JOIN pg_class t ON t.oid = c.conrelid "
            "JOIN pg_namespace n ON n.oid = t.relnamespace "
            "WHERE n.nspname = ? AND t.relname = ? AND c.contype = 'c' "
            "ORDER BY c.conname",
            (ctx.schema, self.table),
        )
        keyword_checks = [
            (str(name), str(expression or ""))
            for name, expression in checks
            if "keyword" in str(expression or "").lower()
        ]
        if not any(_is_nonempty_keyword_check(expression) for _, expression in keyword_checks):
            conflicts.append("required CHECK (keyword <> '') constraint is absent or mismatched")
        return conflicts

    def _existing_rows(self, ctx: DwsRevisionContext) -> list[dict[str, Any]]:
        rows = ctx.fetchall(
            f"SELECT id, keyword, category FROM {ctx.qualified(self.table)}"
        )
        return [
            {"id": row[0], "keyword": row[1], "category": row[2]}
            for row in rows
        ]

    def inspect_persistent_postcondition(self, ctx: DwsRevisionContext) -> RevisionInspection:
        if not ctx.has_table(self.table):
            return RevisionInspection(
                self.revision,
                RevisionState.NOT_APPLIED,
                f"{self.table} is absent and must be created from the canonical DWS baseline",
            )
        conflicts = self._shape_conflicts(ctx)
        if conflicts:
            return RevisionInspection(
                self.revision,
                RevisionState.CONFLICT,
                f"{self.table} does not match the canonical recommendation schema",
                details=tuple(conflicts),
            )
        return RevisionInspection(self.revision, RevisionState.APPLIED, "recommendation table is compatible")

    def inspect(self, ctx: DwsRevisionContext) -> RevisionInspection:
        structure = self.inspect_persistent_postcondition(ctx)
        if structure.state != RevisionState.APPLIED:
            return structure
        missing = self.seed_plan(self._existing_rows(ctx))
        if missing:
            return RevisionInspection(
                self.revision,
                RevisionState.NOT_APPLIED,
                "default search recommendations are missing",
                details=(f"missing seed rows: {len(missing)}",),
            )
        return RevisionInspection(
            self.revision,
            RevisionState.APPLIED,
            "search recommendation schema and default seed are present",
        )

    def apply(self, ctx: DwsRevisionContext) -> None:
        if not ctx.has_table(self.table):
            for statement in _baseline_statements(ctx, (self.table,)):
                ctx.execute(statement)
        for values in self.seed_plan(self._existing_rows(ctx)):
            columns = tuple(values)
            placeholders = ", ".join("?" for _ in columns)
            ctx.execute(
                f"INSERT INTO {ctx.qualified(self.table)} "
                f"({', '.join(columns)}) VALUES ({placeholders})",
                tuple(values[column] for column in columns),
            )


# ---------------------------------------------------------------------------
# 0013_field_filter_index
# ---------------------------------------------------------------------------


class OrderedLookupIndex(DwsRevisionAdapter):
    table: str
    index: str
    columns: tuple[str, ...]

    def inspect(self, ctx: DwsRevisionContext) -> RevisionInspection:
        table = ctx.table(self.table)
        if table is None:
            return RevisionInspection(
                self.revision,
                RevisionState.CONFLICT,
                f"{self.table} is missing from the target schema",
            )
        expected = IndexSpec(self.index, self.columns)
        index, conflict = resolve_index(ctx.model, table, expected)
        if conflict:
            return RevisionInspection(
                self.revision,
                RevisionState.CONFLICT,
                f"{self.index} exists with an unexpected definition",
                details=(conflict, f"expected={expected!r}", f"observed={index!r}"),
            )
        if index is None:
            return RevisionInspection(
                self.revision,
                RevisionState.NOT_APPLIED,
                f"{self.index} is absent",
            )
        return RevisionInspection(
            self.revision,
            RevisionState.APPLIED,
            f"{index.name} provides the expected non-unique lookup",
        )

    def apply(self, ctx: DwsRevisionContext) -> None:
        table = ctx.table(self.table)
        if table is None:
            raise DwsMigrationError(
                self.revision,
                observed=f"{self.table} is missing",
                reason=f"{self.table} must exist before this revision",
            )
        if self.index in table.indexes:
            raise DwsMigrationError(
                self.revision,
                observed=f"{self.index} exists with an unexpected definition",
                reason="the adapter only creates the index when it is absent",
                details=(
                    f"expected columns={self.columns!r}, unique=False",
                    f"observed columns={table.indexes[self.index].columns!r}, "
                    f"unique={table.indexes[self.index].unique!r}",
                ),
            )
        ctx.execute(
            f"CREATE INDEX {self.index} ON {ctx.qualified(self.table)} "
            f"({', '.join(self.columns)})"
        )


class FieldMappingFieldFilterIndex(OrderedLookupIndex):
    revision = "0013_field_filter_index"
    table = "p_field_mapping_field"
    index = "idx_p_field_mapping_field_table_deleted"
    columns = ("table_pk", "is_deleted")


class LineageImpactSourceIndex(OrderedLookupIndex):
    revision = "0018_lineage_impact_index"
    table = "p_lineage_edge"
    index = "idx_p_lineage_impact_source"
    columns = ("snapshot_id", "kind_code", "source_node_id", "edge_id")


# ---------------------------------------------------------------------------
# 0014_rag_search_config
# ---------------------------------------------------------------------------


class RagSearchConfigSeed(DwsRevisionAdapter):
    revision = "0014_rag_search_config"

    def _rows(self, ctx: DwsRevisionContext):
        if not (ctx.has_table("p_code_category") and ctx.has_table("p_code_item")):
            return None, None
        category_rows = ctx.fetchall(
            f"SELECT category_id, category_code, category_name, is_active "
            f"FROM {ctx.qualified('p_code_category')}"
        )
        item_rows = ctx.fetchall(
            f"SELECT item_id, category_code, item_code, item_name, item_value, ext_json, is_active "
            f"FROM {ctx.qualified('p_code_item')}"
        )
        return (
            [dict(zip(("category_id", "category_code", "category_name", "is_active"), row)) for row in category_rows],
            [dict(zip(("item_id", "category_code", "item_code", "item_name", "item_value", "ext_json", "is_active"), row)) for row in item_rows],
        )

    def inspect(self, ctx: DwsRevisionContext) -> RevisionInspection:
        categories, items = self._rows(ctx)
        if categories is None or items is None:
            return RevisionInspection(
                self.revision,
                RevisionState.CONFLICT,
                "parameter dictionary tables are required for the reserved RAG config seed",
            )
        plan = plan_rag_search_config_seed(categories, items)
        if not plan.safe:
            return RevisionInspection(
                self.revision,
                RevisionState.CONFLICT,
                "reserved RAG configuration storage conflicts with the seed contract",
                details=(plan.error or "unknown seed conflict",),
            )
        if plan.categories or plan.items:
            return RevisionInspection(
                self.revision,
                RevisionState.NOT_APPLIED,
                "reserved inactive RAG configuration rows are missing",
                details=(f"missing categories={len(plan.categories)}, items={len(plan.items)}",),
            )
        return RevisionInspection(
            self.revision,
            RevisionState.APPLIED,
            "reserved RAG configuration rows exist and remain inactive",
        )

    def apply(self, ctx: DwsRevisionContext) -> None:
        categories, items = self._rows(ctx)
        if categories is None or items is None:
            raise DwsMigrationError(
                self.revision,
                observed="parameter dictionary tables are missing",
                reason="the RAG settings are stored in the existing parameter dictionary schema",
            )
        plan = plan_rag_search_config_seed(categories, items)
        if not plan.safe:
            raise DwsMigrationError(
                self.revision,
                observed="reserved RAG configuration seed conflict",
                reason=plan.error or "seed state is ambiguous",
            )
        for table, rows in (("p_code_category", plan.categories), ("p_code_item", plan.items)):
            for values in rows:
                columns = tuple(values)
                placeholders = ", ".join("?" for _ in columns)
                ctx.execute(
                    f"INSERT INTO {ctx.qualified(table)} ({', '.join(columns)}) "
                    f"VALUES ({placeholders})",
                    tuple(values[column] for column in columns),
                )


# ---------------------------------------------------------------------------
# 0015_ai_llm_daily_quota
# ---------------------------------------------------------------------------


class AILlmDailyQuota(DwsRevisionAdapter):
    revision = "0015_ai_llm_daily_quota"
    table = "p_ai_llm_daily_usage"

    def _shape_conflicts(self, ctx: DwsRevisionContext) -> list[str]:
        actual = ctx.table(self.table)
        if actual is None:
            return []
        expected = baseline_schema("dws", ctx.root).tables.get(self.table)
        if expected is None:
            return ["canonical DWS baseline has no daily LLM quota usage table"]
        conflicts: list[str] = []
        if actual.primary_key != expected.primary_key:
            conflicts.append(
                f"primary key expected={expected.primary_key!r} observed={actual.primary_key!r}"
            )
        if set(actual.columns) != set(expected.columns):
            conflicts.append(
                f"columns expected={sorted(expected.columns)!r} observed={sorted(actual.columns)!r}"
            )
            return conflicts
        for name, expected_column in expected.columns.items():
            actual_column = actual.columns[name]
            if _canonical_column_type(actual_column.type_name) != _canonical_column_type(
                expected_column.type_name
            ):
                conflicts.append(
                    f"{name} type expected={expected_column.type_name!r} observed={actual_column.type_name!r}"
                )
            if actual_column.nullable != expected_column.nullable:
                conflicts.append(
                    f"{name} nullable expected={expected_column.nullable!r} observed={actual_column.nullable!r}"
                )
        return conflicts

    def _config_rows(self, ctx: DwsRevisionContext):
        if not (ctx.has_table("p_code_category") and ctx.has_table("p_code_item")):
            return None, None
        category_rows = ctx.fetchall(
            f"SELECT category_id, category_code, category_name, is_active "
            f"FROM {ctx.qualified('p_code_category')}"
        )
        item_rows = ctx.fetchall(
            f"SELECT item_id, category_code, item_code, item_name, item_value, is_active "
            f"FROM {ctx.qualified('p_code_item')}"
        )
        return (
            [dict(zip(("category_id", "category_code", "category_name", "is_active"), row)) for row in category_rows],
            [dict(zip(("item_id", "category_code", "item_code", "item_name", "item_value", "is_active"), row)) for row in item_rows],
        )

    def _usage_rows(self, ctx: DwsRevisionContext) -> list[dict[str, Any]]:
        if not ctx.has_table(self.table):
            return []
        rows = ctx.fetchall(
            f"SELECT scope_key, business_date, used_count FROM {ctx.qualified(self.table)}"
        )
        return [
            dict(zip(("scope_key", "business_date", "used_count"), row))
            for row in rows
        ]

    def _inspect_state(self, ctx: DwsRevisionContext):
        categories, items = self._config_rows(ctx)
        if categories is None or items is None:
            return "conflict", "parameter dictionary tables are required for the reserved daily quota setting", ()
        plan = plan_ai_llm_quota_seed(categories, items)
        if not plan.safe:
            return "conflict", "reserved daily LLM quota configuration conflicts with its contract", (plan.error or "unknown seed conflict",)
        conflicts = self._shape_conflicts(ctx)
        if conflicts:
            return "conflict", f"{self.table} does not match the canonical quota usage schema", tuple(conflicts)
        usage_rows = self._usage_rows(ctx)
        global_rows = [row for row in usage_rows if str(row.get("scope_key")) == "GLOBAL"]
        if len(global_rows) > 1:
            return "conflict", "global daily LLM quota usage row is ambiguous", ()
        if global_rows:
            try:
                stored_date = str(global_rows[0]["business_date"])
                parsed_date = date.fromisoformat(stored_date)
                raw_count = global_rows[0]["used_count"]
                used_count = int(raw_count)
            except (TypeError, ValueError):
                return "conflict", "global daily LLM quota usage row is invalid", ()
            if (
                parsed_date.isoformat() != stored_date
                or used_count < 0
                or str(raw_count).strip() != str(used_count)
            ):
                return "conflict", "global daily LLM quota usage row is invalid", ()
        pending = bool(plan.categories or plan.items or not ctx.has_table(self.table) or not global_rows)
        if pending:
            return "not-applied", "daily LLM quota table or reserved setting/usage seed is missing", (
                f"missing categories={len(plan.categories)}, items={len(plan.items)}, usage_table={not ctx.has_table(self.table)}, usage_row={not bool(global_rows)}",
            )
        return "applied", "daily LLM quota schema and reserved setting/usage seed are present", ()

    def inspect(self, ctx: DwsRevisionContext) -> RevisionInspection:
        state, summary, details = self._inspect_state(ctx)
        return RevisionInspection(
            self.revision,
            {
                "applied": RevisionState.APPLIED,
                "not-applied": RevisionState.NOT_APPLIED,
                "conflict": RevisionState.CONFLICT,
            }[state],
            summary,
            details=details,
        )

    def apply(self, ctx: DwsRevisionContext) -> None:
        state, summary, details = self._inspect_state(ctx)
        if state == "conflict":
            raise DwsMigrationError(
                self.revision,
                observed=summary,
                reason="the daily LLM quota migration only performs conflict-free additive changes",
                details=details,
            )
        if not ctx.has_table(self.table):
            for statement in _baseline_statements(ctx, (self.table,)):
                ctx.execute(statement)
        categories, items = self._config_rows(ctx)
        plan = plan_ai_llm_quota_seed(categories or (), items or ())
        if not plan.safe:
            raise DwsMigrationError(
                self.revision,
                observed="reserved daily LLM quota seed conflict",
                reason=plan.error or "seed state is ambiguous",
            )
        for table, rows in (("p_code_category", plan.categories), ("p_code_item", plan.items)):
            for values in rows:
                columns = tuple(values)
                placeholders = ", ".join("?" for _ in columns)
                ctx.execute(
                    f"INSERT INTO {ctx.qualified(table)} ({', '.join(columns)}) "
                    f"VALUES ({placeholders})",
                    tuple(values[column] for column in columns),
                )
        global_rows = [row for row in self._usage_rows(ctx) if str(row.get("scope_key")) == "GLOBAL"]
        if not global_rows:
            ctx.execute(
                f"INSERT INTO {ctx.qualified(self.table)} "
                "(scope_key, business_date, used_count) VALUES (?, ?, ?)",
                ("GLOBAL", "1970-01-01", 0),
            )


# ---------------------------------------------------------------------------
# 0017_indicator_source_lineage
# ---------------------------------------------------------------------------


class IndicatorSourceLineage(DwsRevisionAdapter):
    revision = "0017_indicator_source_lineage"
    source_table = "p_indicator_source"
    source_index = "idx_p_indicator_source_lookup"
    source_index_columns = ("indicator_pk", "is_deleted", "source_order")
    formula_columns = ("caliber_formula", "caliber_sql")

    def inspect(self, ctx: DwsRevisionContext) -> RevisionInspection:
        indicator = ctx.table("p_indicator_item")
        if indicator is None:
            return RevisionInspection(
                self.revision,
                RevisionState.CONFLICT,
                "p_indicator_item is missing",
            )
        missing = []
        conflicts = []
        for name in self.formula_columns:
            column = indicator.columns.get(name)
            if column is None:
                missing.append(f"p_indicator_item.{name}")
            elif _canonical_column_type(column.type_name) != "TEXT" or not column.nullable:
                conflicts.append(
                    f"p_indicator_item.{name} must be nullable TEXT; "
                    f"observed {column.type_name!r}, nullable={column.nullable!r}"
                )

        source = ctx.table(self.source_table)
        if source is None:
            missing.append(self.source_table)
        else:
            expected = baseline_schema("dws", ctx.root).tables.get(self.source_table)
            if expected is None:
                conflicts.append("canonical DWS baseline has no indicator source table")
            else:
                if source.primary_key != ("source_pk",):
                    conflicts.append(
                        f"{self.source_table} primary key must be source_pk; observed {source.primary_key!r}"
                    )
                if set(source.columns) != set(expected.columns):
                    conflicts.append(
                        f"{self.source_table} columns differ from the canonical additive contract"
                    )
                else:
                    for name, expected_column in expected.columns.items():
                        actual = source.columns[name]
                        if (
                            _canonical_column_type(actual.type_name)
                            != _canonical_column_type(expected_column.type_name)
                            or actual.nullable != expected_column.nullable
                        ):
                            conflicts.append(
                                f"{self.source_table}.{name} conflicts with the canonical contract"
                            )
                index = source.indexes.get(self.source_index)
                if index is None:
                    missing.append(self.source_index)
                elif index.unique or index.columns != self.source_index_columns:
                    conflicts.append(f"{self.source_index} has an incompatible definition")

        if conflicts:
            return RevisionInspection(
                self.revision,
                RevisionState.CONFLICT,
                "indicator source lineage has an incompatible partial schema",
                details=tuple(conflicts),
            )
        if missing:
            return RevisionInspection(
                self.revision,
                RevisionState.NOT_APPLIED,
                "indicator source lineage schema is incomplete",
                details=tuple(missing),
            )
        return RevisionInspection(
            self.revision,
            RevisionState.APPLIED,
            "indicator source lineage schema is present",
        )

    def _backfill_legacy_sources(self, ctx: DwsRevisionContext) -> None:
        fields = ctx.fetchall(
            f"SELECT field_id, asset_id FROM {ctx.qualified('p_asset_field')}"
        )
        field_assets = {row[0]: row[1] for row in fields}
        indicators = ctx.fetchall(
            f"SELECT indicator_pk, source_asset_id, result_field_id, is_deleted "
            f"FROM {ctx.qualified('p_indicator_item')}"
        )
        existing_rows = ctx.fetchall(
            f"SELECT indicator_pk, source_asset_id, source_field_id, is_deleted "
            f"FROM {ctx.qualified(self.source_table)}",
        )
        existing = {tuple(row[:3]) for row in existing_rows}
        source_ids = ctx.fetchall(f"SELECT source_pk FROM {ctx.qualified(self.source_table)}")
        next_id = max((int(row[0] or 0) for row in source_ids), default=0) + 1
        for indicator_pk, asset_id, field_id, is_deleted in indicators:
            if str(is_deleted or "N").upper() != "N":
                continue
            if asset_id is None and field_id is None:
                continue
            if asset_id is None and field_id is not None:
                asset_id = field_assets.get(field_id)
            key = (indicator_pk, asset_id, field_id)
            if key in existing:
                continue
            ctx.execute(
                f"INSERT INTO {ctx.qualified(self.source_table)} "
                "(source_pk, indicator_pk, source_asset_id, source_field_id, source_order, is_deleted) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (next_id, indicator_pk, asset_id, field_id, 0, "N"),
            )
            existing.add(key)
            next_id += 1

    def apply(self, ctx: DwsRevisionContext) -> None:
        inspection = self.inspect(ctx)
        if inspection.state is RevisionState.CONFLICT:
            raise DwsMigrationError(
                self.revision,
                observed=inspection.summary,
                reason="the adapter only completes absent, additive lineage schema objects",
                details=inspection.details,
            )
        indicator = ctx.table("p_indicator_item")
        for name in self.formula_columns:
            if name not in indicator.columns:
                ctx.execute(
                    f"ALTER TABLE {ctx.qualified('p_indicator_item')} ADD COLUMN {name} TEXT"
                )
        source_missing = not ctx.has_table(self.source_table)
        if source_missing:
            for statement in _baseline_statements(ctx, (self.source_table,)):
                ctx.execute(statement)
        source = ctx.table(self.source_table)
        index = source.indexes.get(self.source_index) if source is not None else None
        if not source_missing and index is None:
            ctx.execute(
                f"CREATE INDEX {self.source_index} ON {ctx.qualified(self.source_table)} "
                f"({', '.join(self.source_index_columns)})"
            )
        self._backfill_legacy_sources(ctx)
# 0016_root_example
# ---------------------------------------------------------------------------


class RootExampleColumn(DwsRevisionAdapter):
    revision = "0016_root_example"
    table = "p_root_item"
    column = "root_example"

    def _inspect_state(self, ctx: DwsRevisionContext):
        actual = ctx.table(self.table)
        if actual is None:
            return "conflict", "the word root table is missing", ()
        column = actual.columns.get(self.column)
        if column is None:
            return "not-applied", "the dedicated example-field column is missing", ()

        expected_table = baseline_schema("dws", ctx.root).tables.get(self.table)
        expected = expected_table.columns.get(self.column) if expected_table else None
        if expected is None:
            return "conflict", "canonical DWS baseline has no word root example column", ()
        if _canonical_column_type(column.type_name) != _canonical_column_type(expected.type_name):
            return "conflict", "the word root example column has an incompatible type", (
                f"type expected={expected.type_name!r} observed={column.type_name!r}",
            )
        if column.nullable != expected.nullable:
            return "conflict", "the word root example column has incompatible nullability", (
                f"nullable expected={expected.nullable!r} observed={column.nullable!r}",
            )
        return "applied", "the dedicated word root example column is present", ()

    def inspect(self, ctx: DwsRevisionContext) -> RevisionInspection:
        state, summary, details = self._inspect_state(ctx)
        return RevisionInspection(
            self.revision,
            {
                "applied": RevisionState.APPLIED,
                "not-applied": RevisionState.NOT_APPLIED,
                "conflict": RevisionState.CONFLICT,
            }[state],
            summary,
            details=details,
        )

    def apply(self, ctx: DwsRevisionContext) -> None:
        state, summary, details = self._inspect_state(ctx)
        if state == "conflict":
            raise DwsMigrationError(
                self.revision,
                observed=summary,
                reason="the word root example migration only performs a nullable additive change",
                details=details,
            )
        if state == "not-applied":
            ctx.execute(
                f"ALTER TABLE {ctx.qualified(self.table)} "
                f"ADD COLUMN {self.column} VARCHAR(2000)"
            )


class ReconciliationTables(OpenRepositoryModules):
    revision = "0019_reconciliation"
    tables = ("p_recon_batch", "p_recon_target", "p_recon_row")

    def inspect(self, ctx):
        result = super().inspect(ctx)
        if result.state != RevisionState.APPLIED:
            return result
        baseline = baseline_schema("dws", ctx.root)
        for name in self.tables:
            observed = ctx.table(name)
            expected = baseline.tables[name]
            if (observed.columns != expected.columns or observed.primary_key != expected.primary_key
                    or any(not _non_unique_index(observed, key, index.columns)
                           for key, index in expected.indexes.items() if not index.unique)):
                return RevisionInspection(self.revision, RevisionState.CONFLICT,
                                          f"Incompatible governance table {name}")
        return result


class LineageCoverageTables(ReconciliationTables):
    revision = "0021_lineage_coverage"
    tables = ("p_lineage_coverage",)


class LineageAuditTables(ReconciliationTables):
    revision = "0020_lineage_audit"
    tables = ("p_audit_batch", "p_audit_fact")


class ManualGovernance(DwsRevisionAdapter):
    revision = "0023_manual_governance"
    tables = ("p_manual_code_registration", "p_manual_code_table_standard")

    def inspect(self, ctx):
        baseline = baseline_schema("dws", ctx.root)
        missing = []
        for name in self.tables:
            observed = ctx.table(name)
            expected = baseline.tables[name]
            if observed is None:
                missing.append(name)
            elif (observed.columns != expected.columns or observed.primary_key != expected.primary_key
                  or observed.unique_constraints != expected.unique_constraints):
                return RevisionInspection(self.revision, RevisionState.CONFLICT, f"Incompatible {name}")
            else:
                for key, index in expected.indexes.items():
                    # The table install defers ordered lookups to their own revisions.
                    if (name, key) in LOOKUP_INDEXES:
                        continue
                    if key not in observed.indexes:
                        missing.append(key)
                    elif not _non_unique_index(observed, key, index.columns):
                        return RevisionInspection(self.revision, RevisionState.CONFLICT, f"Incompatible {key}")
        state = RevisionState.NOT_APPLIED if missing else RevisionState.APPLIED
        return RevisionInspection(self.revision, state, "Governance schema", details=tuple(missing))

    def apply(self, ctx):
        inspection = self.inspect(ctx)
        if inspection.state == RevisionState.CONFLICT:
            raise DwsMigrationError(self.revision, observed=inspection.summary, reason="conflicting schema")
        for name in self.tables:
            for statement in _baseline_statements(ctx, (name,)):
                if not ctx.has_table(name) or any(re.search(rf"\b{key}\b", statement, re.I)
                                                  for key in inspection.details if key.startswith("idx_")):
                    ctx.execute(statement)


class ReferenceCandidates(ManualGovernance):
    revision = "0024_reference_candidates"
    tables = (
        "p_ref_candidate_scope", "p_ref_candidate_release", "p_ref_candidate_binding",
        "p_ref_candidate_decision", "p_ref_candidate_evidence",
    )


class MappingReference(ManualGovernance):
    revision = "0025_mapping_reference"
    tables = ("p_mapping_reference",)


class AssetFieldLookup(OrderedLookupIndex):
    revision = "0026_asset_field_lookup"
    table = "p_asset_field"
    index = "idx_p_asset_field_active"
    columns = ("asset_id", "is_deleted")


class GovernanceTodos(ManualGovernance):
    revision = "0027_governance_todos"
    tables = ("p_governance_todo", "p_governance_todo_asset", "p_governance_todo_event")


class IndicatorSourceFieldLookup(OrderedLookupIndex):
    revision = "0028_indicator_source_field"
    table = "p_indicator_source"
    index = "idx_p_indicator_source_field"
    columns = ("source_asset_id", "source_field_id")


class PushAuditCapacity(DwsRevisionAdapter):
    revision = "0029_push_audit_capacity"

    def inspect(self, ctx: DwsRevisionContext) -> RevisionInspection:
        for name, columns in (("p_push_change_log", ("before_json", "after_json")),
                              ("p_operation_log", ("request_params",))):
            table = ctx.table(name)
            for column in columns:
                spec = table.columns.get(column) if table else None
                if not spec or _canonical_column_type(spec.type_name) != "TEXT" or not spec.nullable:
                    return RevisionInspection(
                        self.revision, RevisionState.CONFLICT, f"incompatible audit column {name}.{column}",
                    )
        return RevisionInspection(self.revision, RevisionState.APPLIED, "audit columns already use nullable TEXT")

    def apply(self, ctx: DwsRevisionContext) -> None:
        # Only MySQL needs a physical alteration.
        result = self.inspect(ctx)
        if result.state is RevisionState.CONFLICT:
            raise DwsMigrationError(self.revision, observed=result.summary, reason="manual audit column repair required")


class CatalogWriteCapacity(DwsRevisionAdapter):
    revision = "0030_catalog_write_capacity"

    def inspect(self, ctx: DwsRevisionContext) -> RevisionInspection:
        for name, columns, nullable, default in (
            ("p_report_asset", ("related_tables_json", "related_indicators_json"), False, "[]"),
            ("p_indicator_item", ("caliber_sql",), True, None),
            ("p_indicator_change_log", ("before_json", "after_json"), True, None),
        ):
            table = ctx.table(name)
            for column in columns:
                spec = table.columns.get(column) if table else None
                if (
                    not spec or _canonical_column_type(spec.type_name) != "TEXT"
                    or spec.nullable != nullable or spec.default != default
                ):
                    return RevisionInspection(
                        self.revision, RevisionState.CONFLICT, f"incompatible catalog column {name}.{column}",
                    )
        return RevisionInspection(self.revision, RevisionState.APPLIED, "catalog columns already use TEXT")

    def apply(self, ctx: DwsRevisionContext) -> None:
        result = self.inspect(ctx)
        if result.state is RevisionState.CONFLICT:
            raise DwsMigrationError(self.revision, observed=result.summary, reason="manual catalog column repair required")


class HealthReports(ManualGovernance):
    revision = "0031_health_reports"
    tables = (
        "p_health_binding", "p_health_report", "p_health_finding",
        "p_health_tracking", "p_health_receipt",
    )


class AccountActivity(DwsRevisionAdapter):
    revision = "0032_account_activity"
    table = "p_account_activity"

    def inspect(self, ctx: DwsRevisionContext) -> RevisionInspection:
        baseline = baseline_schema("dws", ctx.root)
        activity = ctx.table(self.table)
        expected = baseline.tables[self.table]
        if activity is not None and (
            activity.columns != expected.columns or activity.primary_key != expected.primary_key
            or activity.unique_constraints != expected.unique_constraints
        ):
            return RevisionInspection(self.revision, RevisionState.CONFLICT, "incompatible account activity table")
        account = ctx.table("p_admin_user")
        if account is None:
            return RevisionInspection(self.revision, RevisionState.CONFLICT, "missing account table")
        version = account.columns.get("session_version")
        if version is not None and version != baseline.tables["p_admin_user"].columns["session_version"]:
            return RevisionInspection(self.revision, RevisionState.CONFLICT, "incompatible p_admin_user.session_version")
        state = RevisionState.APPLIED if activity is not None and version is not None else RevisionState.NOT_APPLIED
        return RevisionInspection(self.revision, state, "account activity and session version")

    def apply(self, ctx: DwsRevisionContext) -> None:
        result = self.inspect(ctx)
        if result.state == RevisionState.CONFLICT:
            raise DwsMigrationError(self.revision, observed=result.summary, reason="conflicting account schema")
        if not ctx.has_table(self.table):
            for statement in _baseline_statements(ctx, (self.table,)):
                ctx.execute(statement)
        if "session_version" not in ctx.columns("p_admin_user"):
            ctx.execute(
                f"ALTER TABLE {ctx.qualified('p_admin_user')} "
                "ADD COLUMN session_version INTEGER NOT NULL DEFAULT 0"
            )


class AiCredentials(ManualGovernance):
    revision = "0033_ai_credentials"
    tables = ("p_ai_credential",)


class UpstreamInterval(DwsRevisionAdapter):
    revision = "0034_upstream_interval"
    table = "p_upstream_system"
    columns = ("unload_interval_minutes", "unload_start_time", "unload_end_time")

    def inspect(self, ctx: DwsRevisionContext) -> RevisionInspection:
        table = ctx.table(self.table)
        if table is None:
            return RevisionInspection(self.revision, RevisionState.CONFLICT, "missing upstream system table")
        expected = baseline_schema("dws", ctx.root).tables[self.table].columns
        for name in self.columns:
            if name in table.columns and table.columns[name] != expected[name]:
                return RevisionInspection(self.revision, RevisionState.CONFLICT, f"incompatible {self.table}.{name}")
        complete = all(name in table.columns for name in self.columns)
        state = RevisionState.APPLIED if complete else RevisionState.NOT_APPLIED
        return RevisionInspection(self.revision, state, "optional upstream unload interval")

    def apply(self, ctx: DwsRevisionContext) -> None:
        result = self.inspect(ctx)
        if result.state is RevisionState.CONFLICT:
            raise DwsMigrationError(self.revision, observed=result.summary, reason="conflicting upstream schema")
        expected = baseline_schema("dws", ctx.root).tables[self.table].columns
        for name in self.columns:
            if name not in ctx.columns(self.table):
                ctx.execute(f"ALTER TABLE {ctx.qualified(self.table)} ADD COLUMN {name} {expected[name].type_name}")


class PortalExamples(SearchHotKeywords):
    revision = "0022_portal_examples"
    seed_plan = staticmethod(plan_example_upgrade)

    def inspect(self, ctx: DwsRevisionContext) -> RevisionInspection:
        if not ctx.has_table(self.table):
            return RevisionInspection(self.revision, RevisionState.CONFLICT, "recommendation table is missing")
        return super().inspect(ctx)


class OperationLogLookups(DwsRevisionAdapter):
    revision = "0035_log_filters"
    table = "p_operation_log"
    indexes = {
        "idx_p_operation_log_time": ("created_at", "id"),
        "idx_p_operation_log_user_time": ("user_id", "created_at", "id"),
        "idx_p_operation_log_object": ("operation_object",),
        "idx_p_operation_log_remark": ("remark",),
    }

    def _missing(self, ctx: DwsRevisionContext) -> list[str]:
        table = ctx.table(self.table)
        if table is None:
            raise DwsMigrationError(
                self.revision, observed=f"{self.table} is absent", reason="missing lookup table"
            )
        missing = []
        for name, columns in self.indexes.items():
            actual, conflict = resolve_index(ctx.model, table, IndexSpec(name, columns))
            if conflict:
                raise DwsMigrationError(
                    self.revision, observed=f"{name}: {actual!r}", reason=conflict
                )
            if actual is None:
                missing.append(name)
        return missing

    def inspect(self, ctx: DwsRevisionContext) -> RevisionInspection:
        try:
            missing = self._missing(ctx)
        except DwsMigrationError as exc:
            return RevisionInspection(self.revision, RevisionState.CONFLICT, exc.observed, (exc.reason,))
        if missing:
            return RevisionInspection(
                self.revision, RevisionState.NOT_APPLIED, "missing operation log indexes", tuple(missing)
            )
        return RevisionInspection(self.revision, RevisionState.APPLIED, "operation log lookups are present")

    def apply(self, ctx: DwsRevisionContext) -> None:
        # Preflight every name, including conflicts after a partially completed run.
        for name in self._missing(ctx):
            ctx.execute(
                f"CREATE INDEX {name} ON {ctx.qualified(self.table)} "
                f"({', '.join(self.indexes[name])})"
            )


class LineageClock(DwsRevisionAdapter):
    revision = "0036_lineage_clock"

    def inspect(self, ctx: DwsRevisionContext) -> RevisionInspection:
        try:
            tables, add_index = lineage_clock.missing_objects(ctx.model, "dws")
        except ValueError as exc:
            return RevisionInspection(self.revision, RevisionState.CONFLICT, str(exc))
        missing = [f"{name}.{lineage_clock.CLOCK}" for name in tables]
        if add_index:
            missing.append(lineage_clock.LOOKUP.name)
        state = RevisionState.NOT_APPLIED if missing else RevisionState.APPLIED
        return RevisionInspection(self.revision, state, "lineage UTC timestamps and status lookup", tuple(missing))

    def apply(self, ctx: DwsRevisionContext) -> None:
        try:
            tables, add_index = lineage_clock.missing_objects(ctx.model, "dws")
        except ValueError as exc:
            raise DwsMigrationError(self.revision, observed=str(exc), reason="incompatible lineage schema") from exc
        for name in tables:
            ctx.execute(f"ALTER TABLE {ctx.qualified(name)} ADD COLUMN {lineage_clock.CLOCK} TIMESTAMP")
        if add_index:
            ctx.execute(
                f"CREATE INDEX {lineage_clock.LOOKUP.name} ON {ctx.qualified(lineage_clock.SNAPSHOT)} (status_code)"
            )


class LineagePair(OrderedLookupIndex):
    revision = "0037_lineage_pair"
    table = "p_lineage_edge"
    index = "idx_p_lineage_edge_pair"
    columns = ("snapshot_id", "source_node_id", "target_node_id")


class ReferenceDirectory(ManualGovernance):
    revision = "0038_ref_directory"
    tables = ("p_ref_directory", "p_ref_source", "p_ref_pair")


class ReferenceSourcePage(OrderedLookupIndex):
    revision = "0039_ref_source_page"
    table = "p_ref_source"
    index = "idx_ref_source_page"
    columns = ("scope_key", "position_no")


# Registry
# ---------------------------------------------------------------------------

ADAPTERS: tuple[DwsRevisionAdapter, ...] = (
    PortableAssetFilter(),
    OpenRepositoryModules(),
    MetadataIngestionIdentity(),
    RbacPersistence(),
    FieldMappingUpstreamId(),
    BinaryStatusContract(),
    IndicatorSemanticContract(),
    UpstreamOptionContract(),
    FieldMappingIdentity(),
    PushJobFreqDescCapacity(),
    SearchHotKeywords(),
    FieldMappingFieldFilterIndex(),
    RagSearchConfigSeed(),
    AILlmDailyQuota(),
    RootExampleColumn(),
    IndicatorSourceLineage(),
    LineageImpactSourceIndex(),
    ReconciliationTables(),
    LineageAuditTables(),
    LineageCoverageTables(),
    PortalExamples(),
    ManualGovernance(),
    ReferenceCandidates(),
    MappingReference(),
    AssetFieldLookup(),
    GovernanceTodos(),
    IndicatorSourceFieldLookup(),
    PushAuditCapacity(),
    CatalogWriteCapacity(),
    HealthReports(),
    AccountActivity(),
    AiCredentials(),
    UpstreamInterval(),
    OperationLogLookups(),
    LineageClock(),
    LineagePair(),
    ReferenceDirectory(),
    ReferenceSourcePage(),
)

_ADAPTERS_BY_REVISION: dict[str, DwsRevisionAdapter] = {
    adapter.revision: adapter for adapter in ADAPTERS
}


def get_adapter(revision: str) -> DwsRevisionAdapter | None:
    return _ADAPTERS_BY_REVISION.get(revision)


def registered_revisions() -> tuple[str, ...]:
    return tuple(adapter.revision for adapter in ADAPTERS)
