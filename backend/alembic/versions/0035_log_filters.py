"""Page operation logs in time order and locate audit objects and replay keys."""

from app.migrations.lookup_indexes import install_lookup_indexes

revision = "0035_log_filters"
down_revision = "0034_upstream_interval"
branch_labels = None
depends_on = None


def upgrade() -> None:
    install_lookup_indexes("p_operation_log", {
        "idx_p_operation_log_time": ("created_at", "id"),
        "idx_p_operation_log_user_time": ("user_id", "created_at", "id"),
        "idx_p_operation_log_object": ("operation_object",),
        "idx_p_operation_log_remark": ("remark",),
    })


def downgrade() -> None:
    raise NotImplementedError("Roll back the application with lookup indexes retained")
