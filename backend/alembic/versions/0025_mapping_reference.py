"""Attach manual auxiliary references to field mappings."""

from app.db.mapping_reference import reference
from app.migrations.governance_tables import install_governance_tables

revision = "0025_mapping_reference"
down_revision = "0024_reference_candidates"
branch_labels = None
depends_on = None


def upgrade():
    install_governance_tables((reference,))


def downgrade():
    raise NotImplementedError("Roll back the application with mapping references retained")
