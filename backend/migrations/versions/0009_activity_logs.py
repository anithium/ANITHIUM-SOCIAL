"""Add workspace activity audit log."""
from alembic import op
import sqlalchemy as sa

revision = "0009_activity_logs"
down_revision = "0008_workspace_approval_policy"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "activity_logs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("actor_id", sa.Uuid(), nullable=True),
        sa.Column("action", sa.String(length=80), nullable=False),
        sa.Column("entity_type", sa.String(length=40), nullable=False),
        sa.Column("entity_id", sa.String(length=80), nullable=True),
        sa.Column("summary", sa.String(length=240), nullable=False),
        sa.Column("details", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["actor_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_activity_logs_workspace_created", "activity_logs", ["workspace_id", "created_at"])
    op.create_index("ix_activity_logs_workspace_action_created", "activity_logs", ["workspace_id", "action", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_activity_logs_workspace_action_created", table_name="activity_logs")
    op.drop_index("ix_activity_logs_workspace_created", table_name="activity_logs")
    op.drop_table("activity_logs")
