"""Track Instagram token inspection metadata."""

from alembic import op
import sqlalchemy as sa

revision = "0014_instagram_token_type"
down_revision = "0013_instagram_token_health"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("social_accounts", sa.Column("token_data_access_expires_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("social_accounts", sa.Column("last_token_checked_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("social_accounts", sa.Column("token_type", sa.String(length=40), nullable=True))
    op.create_index("ix_social_accounts_status_token_check", "social_accounts", ["status", "last_token_checked_at"])


def downgrade() -> None:
    op.drop_index("ix_social_accounts_status_token_check", table_name="social_accounts")
    op.drop_column("social_accounts", "token_type")
    op.drop_column("social_accounts", "last_token_checked_at")
    op.drop_column("social_accounts", "token_data_access_expires_at")
