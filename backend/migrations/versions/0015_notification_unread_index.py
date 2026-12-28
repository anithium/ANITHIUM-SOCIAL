"""Optimize workspace-scoped unread notification queries."""

from alembic import op


revision = "0015_notification_unread_index"
down_revision = "0014_instagram_token_type"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_index("ix_notifications_user_unread", table_name="notifications")
    op.create_index(
        "ix_notifications_user_workspace_unread",
        "notifications",
        ["user_id", "workspace_id", "read_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_notifications_user_workspace_unread", table_name="notifications")
    op.create_index(
        "ix_notifications_user_unread",
        "notifications",
        ["user_id", "read_at"],
    )
