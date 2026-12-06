"""Strict, retryable additive migration for immutable governance tables."""

from alembic import op
import sqlalchemy as sa


def _missing_indexes(inspector, table):
    columns = {c["name"]: c for c in inspector.get_columns(table.name, schema=table.schema)}
    pk = inspector.get_pk_constraint(table.name, schema=table.schema)["constrained_columns"]
    if set(columns) != set(table.columns.keys()) or pk != list(table.primary_key.columns.keys()):
        raise RuntimeError(f"Incompatible governance table {table.name}")
    for col in table.columns:
        actual = columns[col.name]
        if (
            actual["type"]._type_affinity != col.type._type_affinity
            or getattr(actual["type"], "length", None) != getattr(col.type, "length", None)
            or bool(actual["nullable"]) != col.nullable
        ):
            raise RuntimeError(f"Incompatible governance column {table.name}.{col.name}")
    unique = {tuple(c["column_names"]) for c in inspector.get_unique_constraints(table.name, schema=table.schema)}
    expected = {tuple(c.columns.keys()) for c in table.constraints if isinstance(c, sa.UniqueConstraint)}
    if expected and unique != expected:
        raise RuntimeError(f"Incompatible governance unique constraints {table.name}")
    indexes = {i["name"]: i for i in inspector.get_indexes(table.name, schema=table.schema)}
    missing = []
    for index in table.indexes:
        current = indexes.get(index.name)
        if current is None:
            missing.append(index)
        elif current["column_names"] != list(index.columns.keys()) or current["unique"]:
            raise RuntimeError(f"Incompatible governance index {index.name}")
    return missing


def install_governance_tables(definitions):
    bind = op.get_bind()
    schema = op.get_context().opts.get("version_table_schema")
    metadata = sa.MetaData()
    inspector = sa.inspect(bind)
    additions = []
    # MySQL commits DDL independently. Inspect every existing table before
    # creating anything, and resume a compatible interrupted install on retry.
    for definition in definitions:
        table = definition.to_metadata(metadata, schema=schema)
        if inspector.has_table(table.name, schema=schema):
            additions.extend(_missing_indexes(inspector, table))
        else:
            additions.append(table)
    for addition in additions:
        addition.create(bind)
