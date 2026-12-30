"""Store per-account activity and invalidate sessions after a password change."""

from alembic import op
import sqlalchemy as sa

from app.db.account_activity_v1 import account_activity
from app.migrations.governance_tables import install_governance_tables
from app.migrations.schema import normalize_default

revision = "0032_account_activity"
down_revision = "0031_health_reports"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    schema = op.get_context().opts.get("version_table_schema")
    columns = sa.inspect(bind).get_columns("p_admin_user", schema=schema)
    version = next((c for c in columns if c["name"] == "session_version"), None)
    # A previous MySQL run may have committed just one of the DDL statements.
    # Validate both additions before extending the existing account table.
    if version is not None and (
        version["type"].compile(dialect=bind.dialect).split("(")[0] != "INTEGER"
        or version["nullable"]
        or normalize_default(version["default"], "INTEGER") != "0"
    ):
        raise RuntimeError("Incompatible p_admin_user.session_version")
    install_governance_tables((account_activity,), strict=True)
    if version is None:
        op.add_column(
            "p_admin_user",
            sa.Column("session_version", sa.Integer(), nullable=False, server_default=sa.text("0")),
            schema=schema,
        )


def downgrade() -> None:
    raise NotImplementedError("Keep account activity and session versions when rolling back the application")
