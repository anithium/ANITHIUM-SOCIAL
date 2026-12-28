"""Track Instagram insight sync progress for fair worker batches."""

from alembic import op
import sqlalchemy as sa


revision = "0016_instagram_insight_sync_cursor"
down_revision = "0015_notification_unread_index"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "social_accounts",
        sa.Column("last_insights_synced_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        "ix_social_accounts_insights_sync_cursor",
        "social_accounts",
        ["platform", "status", "last_insights_synced_at", "id"],
    )


def downgrade() -> None:
    op.drop_index("ix_social_accounts_insights_sync_cursor", table_name="social_accounts")
    op.drop_column("social_accounts", "last_insights_synced_at")
