"""Independent immutable reconciliation publications."""

from app.migrations.governance_tables import install_governance_tables

from app.db import reconciliation_v1 as model

revision = "0019_reconciliation"
down_revision = "0018_lineage_impact_index"
branch_labels = None
depends_on = None


def upgrade():
    install_governance_tables((model.batch, model.target, model.row))


def downgrade():
    raise NotImplementedError("Database downgrades are intentionally unsupported")
