"""Add post approval workflow fields."""
from alembic import op
import sqlalchemy as sa

revision = "0007_post_approvals"
down_revision = "0006_notifications"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("posts", sa.Column("approval_status", sa.String(length=30), server_default="not_required", nullable=False))
    op.add_column("posts", sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("posts", sa.Column("reviewed_by", sa.Uuid(), nullable=True))
    op.add_column("posts", sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("posts", sa.Column("review_comment", sa.String(length=500), nullable=True))
    op.create_foreign_key("fk_posts_reviewed_by_users", "posts", "users", ["reviewed_by"], ["id"], ondelete="SET NULL")
    op.create_index("ix_posts_workspace_approval_status", "posts", ["workspace_id", "approval_status"])


def downgrade() -> None:
    op.drop_index("ix_posts_workspace_approval_status", table_name="posts")
    op.drop_constraint("fk_posts_reviewed_by_users", "posts", type_="foreignkey")
    op.drop_column("posts", "review_comment")
    op.drop_column("posts", "reviewed_at")
    op.drop_column("posts", "reviewed_by")
    op.drop_column("posts", "submitted_at")
    op.drop_column("posts", "approval_status")
