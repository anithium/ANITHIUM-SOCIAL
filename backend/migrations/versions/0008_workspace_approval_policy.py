"""Add workspace-level mandatory post approval setting."""
from alembic import op
import sqlalchemy as sa

revision = "0008_workspace_approval_policy"
down_revision = "0007_post_approvals"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "workspaces",
        sa.Column("require_post_approval", sa.Boolean(), server_default=sa.false(), nullable=False),
    )


def downgrade() -> None:
    op.drop_column("workspaces", "require_post_approval")
