"""Add secure workspace invitations."""
from alembic import op
import sqlalchemy as sa

revision = "0010_workspace_invitations"
down_revision = "0009_activity_logs"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "workspace_invitations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("invited_by", sa.Uuid(), nullable=False),
        sa.Column("email", sa.String(length=320), nullable=False),
        sa.Column("role", sa.String(length=30), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("accepted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["invited_by"], ["users.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("token_hash", name="uq_workspace_invitation_token_hash"),
    )
    op.create_index("ix_workspace_invitations_workspace_created", "workspace_invitations", ["workspace_id", "created_at"])
    op.create_index("ix_workspace_invitations_email_status", "workspace_invitations", ["workspace_id", "email", "accepted_at", "revoked_at"])


def downgrade() -> None:
    op.drop_index("ix_workspace_invitations_email_status", table_name="workspace_invitations")
    op.drop_index("ix_workspace_invitations_workspace_created", table_name="workspace_invitations")
    op.drop_table("workspace_invitations")
