"""Add an empty, private store for encrypted AI and RAG credentials."""

from app.db.ai_credentials_v1 import ai_credential
from app.migrations.governance_tables import install_governance_tables

revision = "0033_ai_credentials"
down_revision = "0032_account_activity"
branch_labels = None
depends_on = None


def upgrade() -> None:
    install_governance_tables((ai_credential,), strict=True)


def downgrade() -> None:
    raise NotImplementedError("Keep encrypted credentials when rolling back the application")
