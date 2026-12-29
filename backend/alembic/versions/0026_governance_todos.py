"""Store manually maintained governance tasks, asset references and events."""

from app.db.governance_todos_v1 import asset, event, todo
from app.migrations.governance_tables import install_governance_tables

revision = "0026_governance_todos"
down_revision = "0025_mapping_reference"
branch_labels = None
depends_on = None


def upgrade():
    install_governance_tables((todo, asset, event), strict=True)


def downgrade():
    raise NotImplementedError("Roll back the application with governance tasks retained")
