"""Add scoped static-source review records alongside the immutable facts."""

from app.db.reference_candidates import TABLES
from app.migrations.governance_tables import install_governance_tables

revision = "0024_reference_candidates"
down_revision = "0023_manual_governance"
branch_labels = None
depends_on = None


def upgrade():
    install_governance_tables(TABLES)


def downgrade():
    raise NotImplementedError("Roll the application back with reference reviews retained")
