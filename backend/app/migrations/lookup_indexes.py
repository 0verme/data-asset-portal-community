"""Add non-unique B-tree lookups using the same reflection as online verify."""

from alembic import op

from .schema import IndexSpec, reflect_schema, resolve_index


def install_lookup_indexes(table_name: str, definitions: dict[str, tuple[str, ...]]) -> None:
    bind = op.get_bind()
    schema = op.get_context().opts.get("version_table_schema")
    config = {"type": bind.dialect.name, "schema": schema}
    model = reflect_schema(bind.connection, config)
    table = model.tables.get(table_name)
    if table is None:
        raise RuntimeError(f"Missing lookup table {table_name}")

    # MySQL commits DDL independently. Check all definitions before writing
    # and allow a retry after an interruption between two CREATEs.
    missing = []
    for name, columns in definitions.items():
        expected = IndexSpec(name, columns)
        current, conflict = resolve_index(model, table, expected)
        if conflict:
            raise RuntimeError(f"Conflicting definition for {name}: {conflict} ({current!r})")
        if current is None:
            missing.append((name, columns))
    for name, columns in missing:
        op.create_index(name, table_name, list(columns), schema=schema)
