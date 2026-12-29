"""Strict, retryable additive migration for immutable governance tables."""

from alembic import op
import sqlalchemy as sa


def _check_references(inspector, table):
    expected = {
        (tuple(fk.column_keys), fk.referred_table.schema, fk.referred_table.name,
         tuple(edge.column.name for edge in fk.elements), fk.ondelete)
        for fk in table.foreign_key_constraints
    }
    # MySQL omits RESTRICT (its default) from SHOW CREATE TABLE.
    default_delete = "RESTRICT" if inspector.bind.dialect.name == "mysql" else None
    actual = {
        (tuple(fk["constrained_columns"]), fk["referred_schema"], fk["referred_table"],
         tuple(fk["referred_columns"]), fk["options"].get("ondelete", default_delete))
        for fk in inspector.get_foreign_keys(table.name, schema=table.schema)
    }
    if actual != expected:
        raise RuntimeError(f"Incompatible governance references {table.name}")


def _missing_indexes(inspector, table, *, strict):
    columns = {c["name"]: c for c in inspector.get_columns(table.name, schema=table.schema)}
    pk = inspector.get_pk_constraint(table.name, schema=table.schema)["constrained_columns"]
    if set(columns) != set(table.columns.keys()) or pk != list(table.primary_key.columns.keys()):
        raise RuntimeError(f"Incompatible governance table {table.name}")
    for col in table.columns:
        actual = columns[col.name]
        # Affinity alone cannot distinguish TEXT from MEDIUMTEXT or a
        # truncated INTEGER identity from the referenced catalog BIGINT.
        if strict:
            dialect = inspector.bind.dialect
            observed_type = actual["type"].compile(dialect=dialect).split("(")[0]
            required_type = col.type.compile(dialect=dialect).split("(")[0]
            if observed_type != required_type:
                raise RuntimeError(f"Incompatible governance column {table.name}.{col.name}")
        if (
            actual["type"]._type_affinity != col.type._type_affinity
            or getattr(actual["type"], "length", None) != getattr(col.type, "length", None)
            or bool(actual["nullable"]) != col.nullable
        ):
            raise RuntimeError(f"Incompatible governance column {table.name}.{col.name}")
    unique = {tuple(c["column_names"]) for c in inspector.get_unique_constraints(table.name, schema=table.schema)}
    expected = {tuple(c.columns.keys()) for c in table.constraints if isinstance(c, sa.UniqueConstraint)}
    if strict:
        _check_references(inspector, table)
    if (strict or expected) and unique != expected:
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


def install_governance_tables(definitions, *, strict=False, parents=()):
    bind = op.get_bind()
    schema = op.get_context().opts.get("version_table_schema")
    metadata = sa.MetaData()
    inspector = sa.inspect(bind)
    additions = []
    # MySQL commits DDL independently. Inspect every existing table before
    # creating anything, and resume a compatible interrupted install on retry.
    for definition in (*parents, *definitions):
        # MySQL selects the database at connection time. Removing the logical
        # schema from the table must also remove it from its FK targets.
        table = definition.to_metadata(
            metadata,
            schema=schema,
            referred_schema_fn=None if schema else lambda *_: sa.schema.BLANK_SCHEMA,
        )
        if definition in parents:
            # Resolve FKs against earlier revisions without recreating or
            # changing the owning tables if the deployed schema has drifted.
            if not inspector.has_table(table.name, schema=schema):
                raise RuntimeError(f"Missing governance parent {table.name}")
            continue
        if inspector.has_table(table.name, schema=schema):
            additions.extend(_missing_indexes(inspector, table, strict=strict))
        else:
            additions.append(table)
    for addition in additions:
        addition.create(bind)
