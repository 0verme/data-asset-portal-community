"""Persist independently versioned scoped lineage coverage publications."""

from app.db.lineage_coverage_v1 import publication
from app.migrations.governance_tables import install_governance_tables

revision = "0021_lineage_coverage"
down_revision = "0020_lineage_audit"
branch_labels = None
depends_on = None


def upgrade():
    install_governance_tables((publication,))


def downgrade():
    raise NotImplementedError("Database downgrades are intentionally unsupported")
