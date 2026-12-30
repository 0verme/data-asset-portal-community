"""Record scoped health reports, stable identities and idempotent todo links."""

from app.db.governance_todos_v1 import todo
from app.db.health_reports_v1 import binding, finding, receipt, report, tracking
from app.migrations.governance_tables import install_governance_tables

revision = "0031_health_reports"
down_revision = "0030_catalog_write_capacity"
branch_labels = None
depends_on = None


def upgrade():
    install_governance_tables(
        (binding, report, finding, tracking, receipt), strict=True, parents=(todo,)
    )


def downgrade():
    raise NotImplementedError("Disable machine writes and restore the pre-upgrade backup")
