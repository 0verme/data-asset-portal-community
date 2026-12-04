"""Install default Ask AI and Metric Development groups without altering the table."""

from alembic import op
import sqlalchemy as sa

from app.migrations.search_hot_keyword_seed import plan_example_upgrade

revision = "0022_portal_examples"
down_revision = "0021_lineage_coverage"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    table = sa.Table("p_search_hot_keyword", sa.MetaData(), autoload_with=bind,
                     schema=op.get_context().opts.get("version_table_schema"))
    rows = bind.execute(sa.select(table.c.id, table.c.keyword, table.c.category)).mappings().all()
    missing = plan_example_upgrade(rows)
    if missing:
        bind.execute(sa.insert(table), missing)


def downgrade():
    raise NotImplementedError("Database downgrades are intentionally unsupported")
