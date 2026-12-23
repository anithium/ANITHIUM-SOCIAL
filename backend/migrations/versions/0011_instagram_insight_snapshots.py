"""Persist daily Instagram account insight snapshots."""
from alembic import op
import sqlalchemy as sa

revision = "0011_instagram_insight_snapshots"
down_revision = "0010_workspace_invitations"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "instagram_insight_snapshots",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("account_id", sa.Uuid(), nullable=False),
        sa.Column("metric_name", sa.String(length=80), nullable=False),
        sa.Column("period", sa.String(length=20), nullable=False),
        sa.Column("snapshot_date", sa.Date(), nullable=False),
        sa.Column("value", sa.JSON(), nullable=False),
        sa.Column("captured_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["account_id"], ["social_accounts.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "account_id", "metric_name", "period", "snapshot_date",
            name="uq_instagram_insight_snapshot",
        ),
    )
    op.create_index(
        "ix_instagram_insights_account_date",
        "instagram_insight_snapshots",
        ["account_id", "snapshot_date"],
    )


def downgrade() -> None:
    op.drop_index("ix_instagram_insights_account_date", table_name="instagram_insight_snapshots")
    op.drop_table("instagram_insight_snapshots")
