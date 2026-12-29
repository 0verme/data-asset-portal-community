"""Index active fields by their owning asset."""

from app.migrations.lookup_indexes import install_lookup_indexes

revision = "0026_asset_field_lookup"
down_revision = "0025_mapping_reference"
branch_labels = None
depends_on = None


def upgrade() -> None:
    install_lookup_indexes("p_asset_field", {
        "idx_p_asset_field_active": ("asset_id", "is_deleted"),
    })


def downgrade() -> None:
    raise NotImplementedError("Roll back the application with lookup indexes retained")
