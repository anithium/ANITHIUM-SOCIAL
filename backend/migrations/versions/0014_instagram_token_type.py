"""Persist the verified Meta access-token type."""

from alembic import op
import sqlalchemy as sa

revision = "0014_instagram_token_type"
down_revision = "0013_instagram_token_health"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("social_accounts", sa.Column("token_type", sa.String(length=40), nullable=True))


def downgrade() -> None:
    op.drop_column("social_accounts", "token_type")
