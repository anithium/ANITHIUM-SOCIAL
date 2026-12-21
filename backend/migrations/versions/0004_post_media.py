"""Attach media assets to draft posts."""
from alembic import op
import sqlalchemy as sa

revision = "0004_post_media"
down_revision = "0003_refresh_tokens"
branch_labels = None
depends_on = None

def upgrade() -> None:
    bind = op.get_bind()
    if sa.inspect(bind).has_table("post_media"):
        return
    op.create_table(
        "post_media",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("post_id", sa.Uuid(), nullable=False),
        sa.Column("media_asset_id", sa.Uuid(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["post_id"], ["posts.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["media_asset_id"], ["media_assets.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("post_id", "media_asset_id", name="uq_post_media_asset"),
    )
    op.create_index("ix_post_media_post_position", "post_media", ["post_id", "position"], unique=False)

def downgrade() -> None:
    op.drop_index("ix_post_media_post_position", table_name="post_media")
    op.drop_table("post_media")
