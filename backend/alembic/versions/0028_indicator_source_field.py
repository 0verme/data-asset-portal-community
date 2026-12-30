"""Look up live indicator references by source asset and field."""

from app.migrations.lookup_indexes import install_lookup_indexes

revision = "0028_indicator_source_field"
down_revision = "0027_governance_todos"
branch_labels = None
depends_on = None


def upgrade() -> None:
    install_lookup_indexes("p_indicator_source", {
        "idx_p_indicator_source_field": ("source_asset_id", "source_field_id"),
    })


def downgrade() -> None:
    raise NotImplementedError("Roll back the application with lookup indexes retained")
