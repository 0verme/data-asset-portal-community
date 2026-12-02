"""Independent immutable reconciliation publications."""

from alembic import op
import sqlalchemy as sa

from app.db import reconciliation_v1 as model

revision = "0019_reconciliation"
down_revision = "0018_lineage_impact_index"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    schema = op.get_context().opts.get("version_table_schema")
    metadata = sa.MetaData()
    for definition in (model.batch, model.target, model.row):
        table = definition.to_metadata(metadata, schema=schema)
        table.create(bind, checkfirst=True)
        inspector = sa.inspect(bind)
        columns = {c["name"]: c for c in inspector.get_columns(table.name, schema=schema)}
        pk = inspector.get_pk_constraint(table.name, schema=schema)["constrained_columns"]
        if set(columns) != set(table.columns.keys()) or pk != list(table.primary_key.columns.keys()):
            raise RuntimeError(f"Incompatible reconciliation table {table.name}")
        for col in table.columns:
            actual = columns[col.name]
            if (
                actual["type"]._type_affinity != col.type._type_affinity
                or getattr(actual["type"], "length", None) != getattr(col.type, "length", None)
                or bool(actual["nullable"]) != col.nullable
            ):
                raise RuntimeError(f"Incompatible reconciliation column {table.name}.{col.name}")
        indexes = {i["name"]: i for i in inspector.get_indexes(table.name, schema=schema)}
        for index in table.indexes:
            current = indexes.get(index.name)
            if current is None:
                index.create(bind)
            elif current["column_names"] != list(index.columns.keys()) or current["unique"]:
                raise RuntimeError(f"Incompatible reconciliation index {index.name}")


def downgrade():
    raise NotImplementedError("Database downgrades are intentionally unsupported")
