"""Add optional one-to-one governance metadata and immutable standard editions."""

from app.db.manual_governance import registration, standard
from app.migrations.governance_tables import install_governance_tables

revision = "0023_manual_governance"
down_revision = "0022_portal_examples"
branch_labels = None
depends_on = None


def upgrade():
    install_governance_tables((registration, standard))


def downgrade():
    raise NotImplementedError("Roll the application back with governance data retained")
