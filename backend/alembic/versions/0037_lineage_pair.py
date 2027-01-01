"""Look up static source facts by snapshot and both endpoint identities."""

from app.migrations.lookup_indexes import install_lookup_indexes

revision = "0037_lineage_pair"
down_revision = "0036_lineage_clock"
branch_labels = None
depends_on = None


def upgrade() -> None:
    install_lookup_indexes("p_lineage_edge", {
        "idx_p_lineage_edge_pair": ("snapshot_id", "source_node_id", "target_node_id"),
    })


def downgrade() -> None:
    raise NotImplementedError("Roll back the application with the additive lookup retained")
