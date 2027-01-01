"""Shared preflight for native Alembic upgrades and the DWS runner."""

from .schema import ColumnSpec, IndexSpec, SchemaModel, resolve_index

SNAPSHOT = "p_lineage_snapshot"
CLOCK = "generated_at_utc"
LOOKUP = IndexSpec("idx_p_lineage_status", ("status_code",))


def missing_objects(model: SchemaModel, dialect: str) -> tuple[list[str], bool]:
    kind = "DATETIME(6)" if dialect == "mysql" else "TIMESTAMP"
    expected = ColumnSpec(CLOCK, kind, True, None)
    missing = []
    for name in (SNAPSHOT, "p_lineage_edge"):
        table = model.tables.get(name)
        if table is None or "generated_at" not in table.columns:
            raise ValueError(f"Missing lineage table or timestamp: {name}")
        current = table.columns.get(CLOCK)
        if current is None:
            missing.append(name)
        elif current != expected:
            raise ValueError(f"Conflicting definition for {name}.{CLOCK}: {current!r}")
    snapshot = model.tables[SNAPSHOT]
    if "status_code" not in snapshot.columns:
        raise ValueError(f"Missing lookup key: {SNAPSHOT}.status_code")
    found, conflict = resolve_index(model, snapshot, LOOKUP)
    if conflict:
        raise ValueError(f"Conflicting definition for {LOOKUP.name}: {conflict} ({found!r})")
    return missing, found is None
