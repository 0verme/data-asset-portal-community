"""Read contiguous ranges of source ranks inside a configured scope."""

from app.migrations.lookup_indexes import install_lookup_indexes

revision = "0039_ref_source_page"
down_revision = "0038_ref_directory"
branch_labels = None
depends_on = None


def upgrade() -> None:
    install_lookup_indexes("p_ref_source", {
        "idx_ref_source_page": ("scope_key", "position_no"),
    })


def downgrade() -> None:
    raise NotImplementedError("Roll back the application with the additive lookup retained")
