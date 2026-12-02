"""Independent immutable audit publications."""

from app.migrations.governance_tables import install_governance_tables

from app.db import lineage_audit_v1 as model

revision = "0020_lineage_audit"
down_revision = "0019_reconciliation"
branch_labels = None
depends_on = None


def upgrade():
    install_governance_tables((model.batch, model.fact))


def downgrade():
    raise NotImplementedError("Database downgrades are intentionally unsupported")
