"""Add non-unique B-tree lookups using the same reflection as online verify."""

from alembic import op

from .schema import IndexSpec, lookup_index, matches_index, reflect_schema


def install_lookup_indexes(table_name: str, definitions: dict[str, tuple[str, ...]]) -> None:
    bind = op.get_bind()
    schema = op.get_context().opts.get("version_table_schema")
    config = {"type": bind.dialect.name, "schema": schema}
    table = reflect_schema(bind.connection, config).tables.get(table_name)
    if table is None:
        raise RuntimeError(f"Missing lookup table {table_name}")

    # MySQL commits DDL independently. Check all definitions before writing
    # and allow a retry after an interruption between two CREATEs.
    missing = []
    for name, columns in definitions.items():
        expected = IndexSpec(name, columns)
        current = lookup_index(table, expected)
        if current is None:
            missing.append((name, columns))
        elif not matches_index(table, expected, current):
            raise RuntimeError(f"Conflicting definition for {name}: {current!r}")
    for name, columns in missing:
        op.create_index(name, table_name, list(columns), schema=schema)
