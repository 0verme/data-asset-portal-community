"""Add a single optional daily interval to each upstream system."""

import re

from alembic import op
import sqlalchemy as sa

from app.migrations.schema import normalize_default

revision = "0034_upstream_interval"
down_revision = "0033_ai_credentials"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    schema = op.get_context().opts.get("version_table_schema")
    table = "p_upstream_system"
    columns = {c["name"]: c for c in sa.inspect(bind).get_columns(table, schema=schema)}
    sqlite = bind.dialect.name == "sqlite"
    additions = {
        "unload_interval_minutes": sa.Integer() if sqlite else sa.BigInteger(),
        "unload_start_time": sa.Text() if sqlite else sa.String(5),
        "unload_end_time": sa.Text() if sqlite else sa.String(5),
    }
    # MySQL DDL may have committed only some additions. Check all existing
    # columns before completing the migration. Never infer rules from times.
    for name, expected in additions.items():
        if name in columns:
            column = columns[name]
            observed = column["type"].compile(dialect=bind.dialect)
            if bind.dialect.name == "mysql":
                observed = re.sub(r"^BIGINT\(\d+\)$", "BIGINT", observed)
            if (
                observed != expected.compile(dialect=bind.dialect)
                or not column["nullable"]
                or normalize_default(column["default"]) is not None
                or column.get("computed")
            ):
                raise RuntimeError(f"Incompatible {table}.{name}")
    for name, expected in additions.items():
        if name not in columns:
            op.add_column(table, sa.Column(name, expected, nullable=True), schema=schema)


def downgrade() -> None:
    raise NotImplementedError("Retain upstream rules when rolling back the application")
