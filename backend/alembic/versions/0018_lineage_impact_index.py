"""Bound outgoing impact reads by snapshot, relationship type and source."""

from alembic import op
from sqlalchemy import inspect

revision = "0018_lineage_impact_index"
down_revision = "0017_indicator_source_lineage"
branch_labels = None
depends_on = None

TABLE = "p_lineage_edge"
INDEX = "idx_p_lineage_impact_source"
COLUMNS = ("snapshot_id", "kind_code", "source_node_id", "edge_id")


def upgrade() -> None:
    schema = op.get_context().opts.get("version_table_schema")
    for index in inspect(op.get_bind()).get_indexes(TABLE, schema=schema):
        if index["name"] == INDEX:
            if tuple(index["column_names"]) != COLUMNS or index["unique"]:
                raise RuntimeError(f"Conflicting definition for {INDEX}")
            return
    op.create_index(INDEX, TABLE, list(COLUMNS), schema=schema)


def downgrade() -> None:
    raise NotImplementedError("Database downgrades are intentionally unsupported")
