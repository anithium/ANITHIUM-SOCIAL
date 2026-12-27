"""Add indexes for publishing and analytics joins."""

from alembic import op

revision = "0012_publishing_query_indexes"
down_revision = "0011_instagram_insight_snapshots"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index(
        "ix_publishing_jobs_post_variant_id",
        "publishing_jobs",
        ["post_variant_id"],
    )
    op.create_index(
        "ix_post_variants_social_account_id",
        "post_variants",
        ["social_account_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_post_variants_social_account_id",
        table_name="post_variants",
    )
    op.drop_index(
        "ix_publishing_jobs_post_variant_id",
        table_name="publishing_jobs",
    )
