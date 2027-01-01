"""Locate the active publication and retain precise UTC instants for new imports."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

from app.migrations.lineage_clock import CLOCK, LOOKUP, SNAPSHOT, missing_objects
from app.migrations.schema import reflect_schema

revision = "0036_lineage_clock"
down_revision = "0035_log_filters"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    dialect = bind.dialect.name
    schema = op.get_context().opts.get("version_table_schema")
    model = reflect_schema(bind.connection, {"type": dialect, "schema": schema})
    # MySQL commits individual DDL statements. Inspect both columns and the
    # complete index namespace before the first write, including on a retry.
    missing, add_index = missing_objects(model, dialect)
    for table in missing:
        kind = mysql.DATETIME(fsp=6) if dialect == "mysql" else sa.TIMESTAMP()
        op.add_column(table, sa.Column(CLOCK, kind, nullable=True), schema=schema)
    if add_index:
        op.create_index(LOOKUP.name, SNAPSHOT, list(LOOKUP.columns), schema=schema)


def downgrade() -> None:
    raise NotImplementedError("Roll back the application with UTC columns and lookup retained")
