"""Track Instagram token health check attempts for fair batches."""

from alembic import op
import sqlalchemy as sa


revision = "0017_ig_token_attempt_cursor"
down_revision = "0016_ig_insight_sync_cursor"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "social_accounts",
        sa.Column("last_token_check_attempted_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        "ix_social_accounts_token_attempt_cursor",
        "social_accounts",
        ["platform", "status", "last_token_check_attempted_at", "id"],
    )


def downgrade() -> None:
    op.drop_index("ix_social_accounts_token_attempt_cursor", table_name="social_accounts")
    op.drop_column("social_accounts", "last_token_check_attempted_at")
