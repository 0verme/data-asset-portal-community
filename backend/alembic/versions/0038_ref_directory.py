"""Install rebuildable static-source order and relationship pointers."""

from sqlalchemy import MetaData

from app.db.reference_directory import directory, pair, source
from app.migrations.governance_tables import install_governance_tables

revision = "0038_ref_directory"
down_revision = "0037_lineage_pair"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Leave the ordered lookup to its own conflict and adoption checks.
    source_without_lookup = source.to_metadata(MetaData())
    source_without_lookup.indexes.clear()
    install_governance_tables((directory, source_without_lookup, pair), strict=True)


def downgrade() -> None:
    raise NotImplementedError("Roll back the application with the additive directory retained")
